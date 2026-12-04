import json
import tempfile
import unittest
from pathlib import Path

import duckdb

from openfoodcl_ai.ingestion import culinarydb, flavordb, foodb, foodb_csv
from openfoodcl_ai.storage.warehouse import (
    POINTER_FILE,
    TABLES,
    WarehouseError,
    build_warehouse,
    open_warehouse,
)

FIXTURES = Path(__file__).parents[1] / "fixtures"


class WarehouseTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary_directory.name)
        self.raw = self.root / "raw"
        self.staged = self.root / "staged"
        self.curated = self.root / "curated"

    def tearDown(self) -> None:
        self._temporary_directory.cleanup()

    def _stage_all_sources(self) -> None:
        roots = {"raw_root": self.raw, "staged_root": self.staged}
        flavordb.run_ingestion(
            (FIXTURES / "flavordb_entity.json", FIXTURES / "flavordb_molecule.json"), **roots
        )
        culinarydb.run_ingestion(FIXTURES / "culinarydb", **roots)
        foodb_csv.run_csv_ingestion(FIXTURES / "foodb_csv", ["FDB900001", "FDB900002"], **roots)
        foodb.run_json_file_ingestion((FIXTURES / "foodb_food.json",), **roots)
        self._write_run(
            "food_data_central",
            "20260101T000000000000Z",
            {"query_01.json": json.loads((FIXTURES / "fdc_search.json").read_text())},
        )
        self._write_run(
            "pubchem",
            "20260101T000000000000Z",
            {
                "compounds.json": {
                    "compounds": [
                        {"cid": 900000001, "found": True, "properties": {"Title": "Synthetic"}},
                        {"cid": 900000002, "found": False, "properties": {}},
                    ]
                }
            },
        )
        self._write_off_snapshot([{"product_code": "0001", "product_name": "Synthetic soda"}])

    def _write_run(
        self, directory: str, run_id: str, files: dict, status: str = "passed"
    ) -> Path:
        run_path = self.staged / directory / run_id
        run_path.mkdir(parents=True)
        for name, payload in files.items():
            (run_path / name).write_text(json.dumps(payload), encoding="utf-8")
        (run_path / "manifest.json").write_text(
            json.dumps({"validation_status": status, "source_registry_id": directory}),
            encoding="utf-8",
        )
        return run_path

    def _write_off_snapshot(self, products: list[dict]) -> None:
        snapshot = self.curated / "openfoodfacts" / "20260101T000000000000Z"
        snapshot.mkdir(parents=True)
        (snapshot / "products.json").write_text(json.dumps({"products": products}))
        (snapshot / "manifest.json").write_text(json.dumps({"validation_status": "passed"}))
        (self.curated / "openfoodfacts_latest.json").write_text(
            json.dumps(
                {
                    "run_id": "20260101T000000000000Z",
                    "products_path": "openfoodfacts/20260101T000000000000Z/products.json",
                }
            )
        )

    def _build(self) -> dict:
        registry = Path(__file__).parents[2] / "config" / "data_sources.toml"
        return build_warehouse(
            self.staged, self.curated, registry, self.root / "match_decisions.csv"
        )

    def test_loads_every_source_and_publishes_a_version(self) -> None:
        self._stage_all_sources()
        manifest = self._build()

        counts = manifest["table_record_counts"]
        self.assertEqual(counts["stg_culinarydb_recipes"], 3)
        self.assertEqual(counts["stg_culinarydb_recipe_ingredients"], 5)
        self.assertEqual(counts["stg_flavordb_entities"], 1)
        self.assertEqual(counts["stg_flavordb_molecules"], 2)
        self.assertEqual(counts["stg_foodb_release_compounds"], 2)
        self.assertEqual(counts["stg_foodb_api_foods"], 1)
        self.assertEqual(counts["stg_fdc_foods"], 1)
        self.assertEqual(counts["stg_pubchem_compounds"], 2)
        self.assertEqual(counts["stg_off_products"], 1)
        self.assertEqual(counts["source_runs"], 7)
        self.assertEqual(manifest["sources_without_runs"], [])

        with open_warehouse(self.curated) as connection:
            # FlavorDB's fooddb_id and the FooDB release share compound IDs.
            shared = connection.execute(
                "SELECT m.fooddb_id FROM stg_flavordb_molecules m "
                "JOIN stg_foodb_release_compounds c ON c.public_id = m.fooddb_id "
                "ORDER BY 1"
            ).fetchall()
            self.assertEqual(shared, [("FDB900001",), ("FDB900002",)])
            record = connection.execute(
                "SELECT record->>'$.name_scientific' FROM stg_foodb_release_foods "
                "WHERE public_id = 'FOOD907001'"
            ).fetchone()
            self.assertEqual(record, ("Testus baccata",))
            licenses = dict(connection.execute("SELECT source, license FROM source_runs").fetchall())
            self.assertEqual(licenses["culinarydb"], culinarydb.LICENSE)
            # No license in the manifest: taken from the source register.
            self.assertEqual(licenses["pubchem"][:4], "NCBI")
            with self.assertRaises(duckdb.Error):
                connection.execute("CREATE TABLE should_fail (x INTEGER)")

        pointer = json.loads((self.curated / POINTER_FILE).read_text())
        self.assertEqual(pointer["version"], manifest["version"])
        self.assertTrue((self.curated / "warehouse" / f"{manifest['version']}.manifest.json").is_file())

    def test_builds_empty_tables_when_no_source_has_run(self) -> None:
        manifest = self._build()

        self.assertEqual(manifest["source_runs"], [])
        self.assertIn("culinarydb", manifest["sources_without_runs"])
        with open_warehouse(self.curated) as connection:
            for table in TABLES:
                self.assertEqual(connection.execute(f"SELECT count(*) FROM {table}").fetchone(), (0,))

    def test_uses_latest_passed_run_and_skips_failed_or_unfinished_runs(self) -> None:
        pubchem = lambda cid: {"compounds.json": {"compounds": [{"cid": cid, "found": True}]}}
        self._write_run("pubchem", "20260101T000000000000Z", pubchem(1))
        self._write_run("pubchem", "20260301T000000000000Z", pubchem(3), status="failed")
        unfinished = self.staged / "pubchem" / "20260401T000000000000Z"
        unfinished.mkdir()
        self._write_run("pubchem", "20260201T000000000000Z", pubchem(2))

        manifest = self._build()

        self.assertEqual(manifest["source_runs"][0]["run_id"], "20260201T000000000000Z")
        with open_warehouse(self.curated) as connection:
            self.assertEqual(connection.execute("SELECT cid FROM stg_pubchem_compounds").fetchall(), [(2,)])

    def test_failed_build_keeps_the_active_version(self) -> None:
        first = self._build()
        self._write_run(
            "pubchem",
            "20260101T000000000000Z",
            {"compounds.json": {"compounds": [{"cid": 7, "found": True}, {"cid": 7, "found": True}]}},
        )

        with self.assertRaisesRegex(WarehouseError, "repeats cid: 7"):
            self._build()

        pointer = json.loads((self.curated / POINTER_FILE).read_text())
        self.assertEqual(pointer["version"], first["version"])
        leftovers = [path.name for path in (self.curated / "warehouse").iterdir()]
        self.assertFalse(any(name.endswith(".tmp") for name in leftovers))

    def test_open_without_a_published_version_fails_clearly(self) -> None:
        with self.assertRaisesRegex(WarehouseError, "No usable warehouse pointer"):
            open_warehouse(self.curated)


if __name__ == "__main__":
    unittest.main()
