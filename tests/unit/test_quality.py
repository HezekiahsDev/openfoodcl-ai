import json
import tempfile
import unittest
from pathlib import Path

from openfoodcl_ai.ingestion import culinarydb
from openfoodcl_ai.storage.warehouse import (
    WarehouseError,
    build_warehouse,
    format_quality_report,
    read_quality_report,
)

FIXTURES = Path(__file__).parents[1] / "fixtures"
REGISTRY = Path(__file__).parents[2] / "config" / "data_sources.toml"
RUN_ID = "20260101T000000000000Z"


class QualityReportTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary_directory.name)
        self.staged = self.root / "staged"
        self.curated = self.root / "curated"

    def tearDown(self) -> None:
        self._temporary_directory.cleanup()

    def _write_run(self, directory: str, files: dict) -> None:
        run = self.staged / directory / RUN_ID
        run.mkdir(parents=True)
        for name, payload in files.items():
            (run / name).write_text(json.dumps(payload))
        (run / "manifest.json").write_text(
            json.dumps({"validation_status": "passed", "source_registry_id": directory})
        )

    def _build(self) -> dict:
        return build_warehouse(
            self.staged, self.curated, REGISTRY, self.root / "match_decisions.csv"
        )

    def _stage_sources_with_known_problems(self) -> None:
        # The fixture has recipe 3 with no ingredients, an unknown entity (999)
        # and the pepper twice in recipe 1.
        culinarydb.run_ingestion(
            FIXTURES / "culinarydb", raw_root=self.root / "raw", staged_root=self.staged
        )
        self._write_run(
            "food_data_central",
            {
                "query_01.json": {
                    "query": "corn",
                    "foods": [
                        {"fdcId": 1, "description": "Corn", "dataType": "Foundation"},
                        {"fdcId": 2, "description": "???", "foodNutrients": [{"amount": -3}]},
                    ],
                },
                # The same food found by a second search.
                "query_02.json": {
                    "query": "maize",
                    "foods": [{"fdcId": 1, "description": "Corn", "dataType": "Foundation"}],
                },
            },
        )
        self._write_run(
            "pubchem",
            {
                "compounds.json": {
                    "compounds": [
                        {"cid": 5, "found": True, "properties": {"MolecularWeight": "12.0"}},
                        {
                            "cid": 6,
                            "found": True,
                            "properties": {"Title": "Six", "MolecularWeight": "heavy"},
                        },
                    ]
                }
            },
        )
        self._write_run(
            "foodb_csv",
            {
                "compounds.json": {"compounds": []},
                "foods.json": {"foods": [{"id": 7001, "public_id": "FOOD7001", "name": "Berry"}]},
                "contents.json": {
                    "contents": [
                        {"id": 1, "food_id": 7001, "orig_content": "12.5"},
                        {"id": 2, "food_id": 7001, "orig_content": "trace"},
                        {"id": 3, "food_id": 7999, "orig_content": "-1", "orig_min": "4",
                         "orig_max": "2"},
                    ]
                },
            },
        )

    def test_reports_unmatched_missing_invalid_and_repeated(self) -> None:
        self._stage_sources_with_known_problems()

        manifest = self._build()
        report = read_quality_report(self.curated)

        invalid = {check["check"]: (check["count"], check["examples"]) for check in report["invalid_values"]}
        self.assertEqual(invalid["negative_nutrient_amount"], (1, ["2"]))
        self.assertEqual(invalid["name_empty_after_cleaning"], (1, ["food_data_central:2"]))
        self.assertEqual(invalid["found_without_title"], (1, ["5"]))
        self.assertEqual(invalid["molecular_weight_invalid"], (1, ["6"]))
        self.assertEqual(invalid["content_not_numeric"], (1, ["2"]))
        self.assertEqual(invalid["content_negative"], (1, ["3"]))
        self.assertEqual(invalid["content_min_above_max"], (1, ["3"]))
        self.assertEqual(invalid["content_unknown_food"], (1, ["3"]))
        self.assertEqual(invalid["recipe_without_ingredients"], (1, ["culinarydb:3"]))
        self.assertEqual(
            invalid["recipe_ingredient_unknown_ingredient"], (1, ["culinarydb:999"])
        )
        self.assertEqual(invalid["nova_group_out_of_range"], (0, []))

        repeated = {entry["table"]: entry for entry in report["repeated_keys"]}
        self.assertEqual(
            (repeated["stg_fdc_foods"]["keys_repeated"], repeated["stg_fdc_foods"]["examples"]),
            (1, ["1"]),
        )
        self.assertEqual(
            repeated["stg_culinarydb_recipe_ingredients"]["examples"], ["1 / 362"]
        )

        fdc = report["unmatched"]["ingredient_link_targets"]["food_data_central"]
        # "Corn" matches CulinaryDB's Corn; "???" matches nothing.
        self.assertEqual((fdc["records"], fdc["unmatched"], fdc["examples"]), (2, 1, ["2 ???"]))
        self.assertEqual(report["unmatched"]["ingredients_without_confirmed_link"], 3)

        missing = report["missing_values"]["stg_fdc_foods"]
        self.assertEqual(missing["rows"], 3)
        self.assertEqual(missing["columns"]["data_type"], {"missing": 1, "rate": 0.3333})
        self.assertNotIn("record", missing["columns"])
        self.assertNotIn("stg_off_products", report["missing_values"])

        summary = manifest["quality_report"]["summary"]
        self.assertEqual(summary, report["summary"])
        self.assertEqual(summary["invalid_values"], 10)
        # USDA "???" and FooDB "Berry".
        self.assertEqual(summary["unmatched_records"], 2)
        self.assertEqual(report["version"], manifest["version"])

        text = format_quality_report(report)
        self.assertIn("USDA nutrient amount below zero: 1 (e.g. 2)", text)
        self.assertIn("food_data_central: 1 of 2", text)
        self.assertIn("stg_fdc_foods.data_type: 1 of 3 (33.3%)", text)

    def test_empty_build_has_a_clean_report(self) -> None:
        self._build()

        report = read_quality_report(self.curated)

        self.assertEqual(
            report["summary"],
            {
                "unmatched_records": 0,
                "invalid_value_checks_failing": 0,
                "invalid_values": 0,
                "repeated_keys": 0,
                "columns_with_missing_values": 0,
            },
        )
        self.assertIn("no records from FlavorDB, FooDB or USDA", format_quality_report(report))

    def test_reading_without_a_build_fails_clearly(self) -> None:
        with self.assertRaisesRegex(WarehouseError, "No quality report"):
            read_quality_report(self.curated)


if __name__ == "__main__":
    unittest.main()
