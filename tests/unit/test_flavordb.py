import json
import tempfile
import unittest
from pathlib import Path

from openfoodcl_ai.ingestion.flavordb import (
    ATTRIBUTION,
    LICENSE,
    FlavorDBError,
    run_ingestion,
)

FIXTURE_PATH = Path(__file__).parents[1] / "fixtures" / "flavordb_entity.json"


class FlavorDBPipelineTests(unittest.TestCase):
    def test_imports_individual_entity_json_and_records_license_metadata(self) -> None:
        source_bytes = FIXTURE_PATH.read_bytes()
        entity = json.loads(source_bytes)

        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            manifest = run_ingestion(
                (FIXTURE_PATH,),
                raw_root=root / "raw",
                staged_root=root / "staged",
            )

            raw_path = (
                root
                / "raw"
                / "flavordb"
                / manifest["run_id"]
                / "entity_900001.json"
            )
            staged_path = (
                root
                / "staged"
                / "flavordb"
                / manifest["run_id"]
                / "entity_900001.json"
            )
            staged = json.loads(staged_path.read_text(encoding="utf-8"))

            self.assertEqual(raw_path.read_bytes(), source_bytes)
            self.assertEqual(staged["entity"], entity)
            self.assertEqual(staged["license"], LICENSE)
            self.assertEqual(staged["attribution"], ATTRIBUTION)
            self.assertEqual(
                staged["upstream_source_references"],
                [
                    {
                        "source": "FooDB",
                        "source_record_id": "FDB900001",
                        "source_record_url": "http://foodb.ca/compounds/FDB900001",
                        "pubchem_id": 900000001,
                    }
                ],
            )
            self.assertEqual(staged["source_url_status"], "unverified_pattern")
            self.assertEqual(manifest["source_url_status"], "unverified_pattern")
            self.assertEqual(manifest["entity_count"], 1)
            self.assertEqual(manifest["molecule_count"], 1)
            self.assertEqual(manifest["validation_status"], "passed")

    def test_rejects_malformed_entity_and_duplicate_entity_ids(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            malformed_path = root / "malformed.json"
            malformed_path.write_text(
                '{"entity_id": 1, "molecules": [{}]}',
                encoding="utf-8",
            )
            with self.assertRaisesRegex(FlavorDBError, "invalid entity schema"):
                run_ingestion(
                    (malformed_path,),
                    raw_root=root / "raw",
                    staged_root=root / "staged",
                )

            duplicate_path = root / "duplicate.json"
            duplicate_path.write_bytes(FIXTURE_PATH.read_bytes())
            with self.assertRaisesRegex(FlavorDBError, "appears in more than one"):
                run_ingestion(
                    (FIXTURE_PATH, duplicate_path),
                    raw_root=root / "raw",
                    staged_root=root / "staged",
                )

    def test_rejects_molecules_without_a_valid_id_and_name(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            invalid_entity = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
            invalid_entity["molecules"] = [{"pubchem_id": True, "common_name": ""}]
            invalid_path = root / "invalid_molecule.json"
            invalid_path.write_text(json.dumps(invalid_entity), encoding="utf-8")

            with self.assertRaisesRegex(FlavorDBError, "valid PubChem ID and name"):
                run_ingestion(
                    (invalid_path,),
                    raw_root=root / "raw",
                    staged_root=root / "staged",
                )


if __name__ == "__main__":
    unittest.main()
