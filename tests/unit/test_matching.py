import json
import tempfile
import unittest
from pathlib import Path

from openfoodcl_ai.ingestion import culinarydb, flavordb, foodb_csv
from openfoodcl_ai.normalization.matching import (
    MIN_ENTITY_OVERLAP,
    summarize_entity_check,
)
from openfoodcl_ai.normalization.names import normalize_name, split_synonyms
from openfoodcl_ai.storage.warehouse import build_warehouse, open_warehouse

FIXTURES = Path(__file__).parents[1] / "fixtures"
REGISTRY = Path(__file__).parents[2] / "config" / "data_sources.toml"


class NameTests(unittest.TestCase):
    def test_normalizes_case_accents_separators_and_spaces(self) -> None:
        self.assertEqual(normalize_name("Pepper=Bell "), "pepper bell")
        self.assertEqual(normalize_name("pepper-bell"), "pepper bell")
        self.assertEqual(normalize_name("  Crème  Fraîche! "), "creme fraiche")
        self.assertEqual(normalize_name("5'-Ribonucleotides"), "5 ribonucleotides")
        self.assertIsNone(normalize_name("  ;  "))
        self.assertIsNone(normalize_name(None))

    def test_splits_synonyms_without_repeats(self) -> None:
        self.assertEqual(
            split_synonyms("corn; corn=flour, Corn ;"), ["corn", "corn flour"]
        )
        self.assertEqual(split_synonyms(None), [])


class EntityCheckVerdictTests(unittest.TestCase):
    def test_verdicts(self) -> None:
        enough = MIN_ENTITY_OVERLAP + 5
        self.assertEqual(
            summarize_entity_check([], 0)["verdict"], "unconfirmed_no_flavordb_entities"
        )
        self.assertEqual(
            summarize_entity_check([True] * (MIN_ENTITY_OVERLAP - 1), 50)["verdict"],
            "unconfirmed_insufficient_overlap",
        )
        self.assertEqual(summarize_entity_check([True] * enough, 50)["verdict"], "consistent")
        mostly = [True] * (enough - 5) + [False] * 5
        summary = summarize_entity_check(mostly, 50)
        self.assertEqual(summary["verdict"], "inconsistent")
        self.assertEqual(summary["agreement_rate"], 0.8)


class LinkingInWarehouseTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary_directory.name)
        self.roots = {"raw_root": self.root / "raw", "staged_root": self.root / "staged"}

    def tearDown(self) -> None:
        self._temporary_directory.cleanup()

    def _build(self) -> dict:
        return build_warehouse(self.root / "staged", self.root / "curated", REGISTRY)

    def _stage_pubchem(self, compounds: list[dict]) -> None:
        run = self.root / "staged" / "pubchem" / "20260101T000000000000Z"
        run.mkdir(parents=True)
        (run / "compounds.json").write_text(json.dumps({"compounds": compounds}))
        (run / "manifest.json").write_text(
            json.dumps({"validation_status": "passed", "source_registry_id": "pubchem"})
        )

    def test_links_flavordb_molecules_to_pubchem_and_foodb_by_shared_id(self) -> None:
        flavordb.run_ingestion(
            (FIXTURES / "flavordb_entity.json", FIXTURES / "flavordb_molecule.json"), **self.roots
        )
        foodb_csv.run_csv_ingestion(FIXTURES / "foodb_csv", ["FDB900001"], **self.roots)
        self._stage_pubchem(
            [
                {
                    "cid": 900000001,
                    "found": True,
                    "properties": {
                        "Title": "Synthetic flavor molecule",
                        "MolecularWeight": "46.07",
                        "MolecularFormula": "C2H6O",
                    },
                },
                {"cid": 900000002, "found": False, "properties": {}},
            ]
        )

        manifest = self._build()

        with open_warehouse(self.root / "curated") as connection:
            links = connection.execute(
                "SELECT cid, target_source, target_record_id, status, names_agree "
                "FROM molecule_links ORDER BY ALL"
            ).fetchall()
            molecules = connection.execute(
                "SELECT cid, name, pubchem_found, molecular_weight, flavordb_entity_ids "
                "FROM molecules ORDER BY cid"
            ).fetchall()

        self.assertEqual(
            links,
            [
                # Same ID, but FooDB names the compound differently: held for review.
                (900000001, "foodb", "FDB900001", "needs_review", False),
                # Same ID, and the names agree once case is ignored.
                (900000001, "pubchem", "900000001", "confirmed", True),
                # FDB900002 exists in FooDB but wasn't selected when staging.
                (900000002, "foodb", "FDB900002", "not_staged", None),
                (900000002, "pubchem", "900000002", "not_found_in_target", None),
            ],
        )
        self.assertEqual(
            molecules,
            [
                (900000001, "Synthetic flavor molecule", True, 46.07, [900001]),
                (900000002, "Synthetic Aroma Molecule", False, None, []),
            ],
        )
        self.assertEqual(
            manifest["linking"]["molecule_link_status_counts"],
            {
                "foodb": {"needs_review": 1, "not_staged": 1},
                "pubchem": {"confirmed": 1, "not_found_in_target": 1},
            },
        )

    def test_flavordb_molecules_not_looked_up_in_pubchem(self) -> None:
        flavordb.run_ingestion((FIXTURES / "flavordb_molecule.json",), **self.roots)

        manifest = self._build()

        self.assertEqual(
            manifest["linking"]["molecule_link_status_counts"]["pubchem"],
            {"not_looked_up": 1},
        )

    def test_checks_culinarydb_and_flavordb_entity_ids(self) -> None:
        culinarydb.run_ingestion(FIXTURES / "culinarydb", **self.roots)
        entities = {
            # Same ID and name as CulinaryDB's "Egg".
            0: {"entity_alias_readable": "Egg"},
            # Matches CulinaryDB's synonym "capsicum".
            362: {"entity_alias_readable": "Capsicum", "entity_alias_synonyms": "sweet pepper"},
            # Same ID, different ingredient.
            56: {"entity_alias_readable": "Walnut"},
        }
        paths = []
        for entity_id, fields in entities.items():
            path = self.root / f"entity_{entity_id}.json"
            path.write_text(
                json.dumps(
                    {"entity_id": entity_id, "category_readable": "Test", "molecules": [], **fields}
                )
            )
            paths.append(path)
        # FlavorDB IDs start at 1 in the importer's validation, so stage ID 0 by hand.
        flavordb.run_ingestion(paths[1:], **self.roots)
        run = next((self.root / "staged" / "flavordb").iterdir())
        (run / "entity_0.json").write_text(
            json.dumps({"source": "FlavorDB", "entity": {"entity_id": 0, **entities[0]}})
        )

        manifest = self._build()

        with open_warehouse(self.root / "curated") as connection:
            checks = connection.execute(
                "SELECT entity_id, names_agree, matched_on FROM entity_id_checks ORDER BY entity_id"
            ).fetchall()
        self.assertEqual(checks, [(0, True, "name"), (56, False, None), (362, True, "synonym")])
        check = manifest["linking"]["entity_id_check"]
        self.assertEqual(check["verdict"], "unconfirmed_insufficient_overlap")
        self.assertEqual((check["shared_ids"], check["names_agree"]), (3, 2))

    def test_reports_unconfirmed_without_flavordb_entities(self) -> None:
        culinarydb.run_ingestion(FIXTURES / "culinarydb", **self.roots)

        check = self._build()["linking"]["entity_id_check"]

        self.assertEqual(check["verdict"], "unconfirmed_no_flavordb_entities")
        self.assertIsNone(check["agreement_rate"])


if __name__ == "__main__":
    unittest.main()
