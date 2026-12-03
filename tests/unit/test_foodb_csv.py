import json
import shutil
import tempfile
import unittest
from pathlib import Path

from openfoodcl_ai.ingestion.foodb_csv import (
    FooDBCSVError,
    read_compound_list,
    run_csv_ingestion,
    run_json_ingestion,
)

FIXTURE_DIR = Path(__file__).parents[1] / "fixtures" / "foodb_csv"
JSON_FIXTURE_DIR = Path(__file__).parents[1] / "fixtures" / "foodb_json"


class FooDBCSVIngestionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary_directory.name)

    def tearDown(self) -> None:
        self._temporary_directory.cleanup()

    def _run(self, compound_ids, csv_dir: Path = FIXTURE_DIR) -> dict:
        return run_csv_ingestion(
            csv_dir,
            compound_ids,
            raw_root=self.root / "raw",
            staged_root=self.root / "staged",
        )

    def _staged(self, manifest: dict, file_name: str) -> dict:
        path = self.root / "staged" / "foodb_csv" / manifest["run_id"] / file_name
        return json.loads(path.read_text(encoding="utf-8"))

    def test_stages_only_selected_compounds_and_their_compound_content(self) -> None:
        manifest = self._run(["fdb900001", "FDB900002"])

        compounds = self._staged(manifest, "compounds.json")["compounds"]
        contents = self._staged(manifest, "contents.json")["contents"]
        foods = self._staged(manifest, "foods.json")["foods"]

        self.assertEqual(
            sorted(record["public_id"] for record in compounds),
            ["FDB900001", "FDB900002"],
        )
        self.assertEqual(sorted(record["id"] for record in contents), ["1", "2", "3", "4"])
        self.assertTrue(all(record["source_type"] == "Compound" for record in contents))
        self.assertEqual(
            sorted(record["public_id"] for record in foods),
            ["FOOD907001", "FOOD907002"],
        )
        self.assertEqual(manifest["record_count"], 8)
        self.assertEqual(manifest["validation_status"], "passed")

    def test_keeps_original_text_and_blank_values_as_null(self) -> None:
        manifest = self._run(["FDB900001", "FDB900002"])
        contents = {
            record["id"]: record
            for record in self._staged(manifest, "contents.json")["contents"]
        }
        compounds = self._staged(manifest, "compounds.json")["compounds"]

        self.assertEqual(contents["1"]["orig_content"], "12.5")
        self.assertEqual(contents["2"]["orig_unit"], "mg/100 g")
        self.assertIsNone(contents["3"]["orig_content"])
        self.assertEqual(contents["4"]["orig_content"], "0.0")
        pigment = next(record for record in compounds if record["public_id"] == "FDB900001")
        self.assertIn("\n", pigment["description"])

    def test_manifest_reports_quality_and_input_checksums(self) -> None:
        manifest = self._run(["FDB900001", "FDB900002", "FDB999999"])
        quality = manifest["quality"]

        self.assertEqual(quality["missing_compound_ids"], ["FDB999999"])
        self.assertEqual(
            quality["content_rows_per_compound"],
            {"FDB900001": 3, "FDB900002": 1},
        )
        self.assertEqual(quality["content_rows_blank_orig_content"], 1)
        self.assertEqual(quality["content_rows_blank_orig_unit"], 1)
        self.assertEqual(quality["content_rows_unknown_food"], 0)
        self.assertEqual(quality["duplicate_food_compound_pairs"], 1)
        self.assertEqual(
            quality["orig_unit_values"],
            {"(blank)": 1, "mg/100 g": 1, "mg/100g": 1, "mg/kg": 1},
        )
        self.assertEqual(
            quality["citation_type_values"],
            {"EXPERIMENTAL": 3, "PREDICTED": 1},
        )
        self.assertEqual(
            [entry["file_name"] for entry in manifest["input_files"]],
            ["Compound.csv", "Content.csv", "Food.csv"],
        )
        self.assertTrue(all(len(entry["sha256"]) == 64 for entry in manifest["input_files"]))
        self.assertEqual(manifest["license_review_status"], "unverified_do_not_redistribute")
        self.assertTrue(
            (self.root / "raw" / f"foodb_csv_{manifest['run_id']}.manifest.json").is_file()
        )

    def test_rejects_invalid_compound_ids(self) -> None:
        with self.assertRaisesRegex(ValueError, "FDB plus six digits"):
            self._run(["FOOD00001"])
        with self.assertRaisesRegex(ValueError, "at least one"):
            self._run([])
        with self.assertRaises(TypeError):
            self._run("FDB900001")

    def test_fails_visibly_on_missing_file_or_column(self) -> None:
        csv_dir = self.root / "release"
        shutil.copytree(FIXTURE_DIR, csv_dir)
        (csv_dir / "Food.csv").unlink()
        with self.assertRaisesRegex(FooDBCSVError, "no Food.csv"):
            self._run(["FDB900001"], csv_dir)

        shutil.copy(FIXTURE_DIR / "Food.csv", csv_dir / "Food.csv")
        (csv_dir / "Content.csv").write_text(
            "id,source_id,source_type,food_id\n1,901,Compound,7001\n",
            encoding="utf-8",
        )
        with self.assertRaisesRegex(FooDBCSVError, "orig_content, orig_unit"):
            self._run(["FDB900001"], csv_dir)
        self.assertFalse((self.root / "staged").exists())

    def test_reads_compound_list_with_comments(self) -> None:
        list_path = self.root / "compounds.txt"
        list_path.write_text(
            "# colorants\nFDB900001  # pigment\n\nFDB900002\n",
            encoding="utf-8",
        )
        self.assertEqual(read_compound_list(list_path), ["FDB900001", "FDB900002"])


class FooDBJSONIngestionTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary_directory.name)

    def tearDown(self) -> None:
        self._temporary_directory.cleanup()

    def _run(self, compound_ids, json_dir: Path = JSON_FIXTURE_DIR) -> dict:
        return run_json_ingestion(
            json_dir,
            compound_ids,
            raw_root=self.root / "raw",
            staged_root=self.root / "staged",
        )

    def _staged(self, manifest: dict, file_name: str) -> dict:
        path = self.root / "staged" / "foodb_json" / manifest["run_id"] / file_name
        return json.loads(path.read_text(encoding="utf-8"))

    def test_stages_selected_records_from_json_lines_and_arrays(self) -> None:
        manifest = self._run(["FDB900001", "FDB900002"])

        compounds = self._staged(manifest, "compounds.json")
        contents = self._staged(manifest, "contents.json")["contents"]
        foods = self._staged(manifest, "foods.json")["foods"]

        self.assertEqual(compounds["ingestion_method"], "local_json_release")
        self.assertEqual(
            sorted(record["public_id"] for record in compounds["compounds"]),
            ["FDB900001", "FDB900002"],
        )
        self.assertEqual(sorted(record["id"] for record in contents), [1, 2, 3, 4])
        self.assertEqual(
            sorted(record["public_id"] for record in foods),
            ["FOOD907001", "FOOD907002"],
        )
        self.assertEqual(manifest["record_count"], 8)
        self.assertEqual(
            [entry["file_name"] for entry in manifest["input_files"]],
            ["Compound.json", "Content.json", "Food.json"],
        )
        self.assertTrue(
            (self.root / "raw" / f"foodb_json_{manifest['run_id']}.manifest.json").is_file()
        )

    def test_keeps_json_values_unchanged(self) -> None:
        manifest = self._run(["FDB900001", "FDB900002"])
        contents = {
            record["id"]: record
            for record in self._staged(manifest, "contents.json")["contents"]
        }

        self.assertEqual(contents[1]["orig_content"], 12.5)
        self.assertIsNone(contents[3]["orig_content"])
        self.assertEqual(contents[4]["orig_content"], 0.0)

    def test_quality_report_matches_csv_release(self) -> None:
        compound_ids = ["FDB900001", "FDB900002", "FDB999999"]
        json_quality = self._run(compound_ids)["quality"]
        csv_quality = run_csv_ingestion(
            FIXTURE_DIR,
            compound_ids,
            raw_root=self.root / "raw",
            staged_root=self.root / "staged",
        )["quality"]

        self.assertEqual(json_quality, csv_quality)

    def test_fails_visibly_on_missing_file_key_or_bad_json(self) -> None:
        json_dir = self.root / "release"
        shutil.copytree(JSON_FIXTURE_DIR, json_dir)
        (json_dir / "Food.json").unlink()
        with self.assertRaisesRegex(FooDBCSVError, "no Food.json"):
            self._run(["FDB900001"], json_dir)

        shutil.copy(JSON_FIXTURE_DIR / "Food.json", json_dir / "Food.json")
        (json_dir / "Content.json").write_text(
            '{"id": 1, "source_id": 901, "source_type": "Compound", "food_id": 7001}\n',
            encoding="utf-8",
        )
        with self.assertRaisesRegex(FooDBCSVError, "missing expected key"):
            self._run(["FDB900001"], json_dir)

        (json_dir / "Content.json").write_text("{not json", encoding="utf-8")
        with self.assertRaisesRegex(FooDBCSVError, "not readable JSON"):
            self._run(["FDB900001"], json_dir)
        self.assertFalse((self.root / "staged").exists())


if __name__ == "__main__":
    unittest.main()
