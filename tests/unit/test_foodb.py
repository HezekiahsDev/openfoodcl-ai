import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from openfoodcl_ai.ingestion.foodb import (
    FooDBError,
    fetch_food_results,
    run_ingestion,
    run_json_file_ingestion,
)

FIXTURE_PATH = Path(__file__).parents[1] / "fixtures" / "foodb_food.json"


class FetchFooDBTests(unittest.TestCase):
    def setUp(self) -> None:
        self.payload = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))

    def test_sends_documented_food_query_without_key_in_url(self) -> None:
        response = MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps(
            self.payload
        ).encode("utf-8")
        with patch(
            "openfoodcl_ai.ingestion.foodb.urlopen",
            return_value=response,
        ) as urlopen_mock:
            result = fetch_food_results("Synthetic test herb", "test-api-key")

        request = urlopen_mock.call_args.args[0]
        self.assertEqual(request.method, "GET")
        self.assertEqual(request.full_url, "https://foodb.ca/api/v1/foodreport/food")
        self.assertEqual(
            json.loads(request.data),
            {
                "food_name": "Synthetic test herb",
                "api_key": "test-api-key",
                "page": 1,
            },
        )
        self.assertEqual(result["value"][0]["food_id"], 900001)

    def test_requires_api_key_and_valid_food_response(self) -> None:
        with self.assertRaisesRegex(ValueError, "API key is required"):
            fetch_food_results("Synthetic test herb", "")

        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'{"value":[{}],"status":200}'
        with (
            patch(
                "openfoodcl_ai.ingestion.foodb.urlopen",
                return_value=response,
            ),
            self.assertRaisesRegex(FooDBError, "valid ID and name"),
        ):
            fetch_food_results("Synthetic test herb", "test-api-key")


class FooDBPipelineTests(unittest.TestCase):
    def test_ingestion_stages_food_records_without_persisting_api_key(self) -> None:
        payload = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))

        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            with patch(
                "openfoodcl_ai.ingestion.foodb.fetch_food_results",
                return_value=payload,
            ):
                manifest = run_ingestion(
                    ("Synthetic test herb",),
                    "test-api-key",
                    raw_root=root / "raw",
                    staged_root=root / "staged",
                )

            staged_root = root / "staged" / "foodb" / manifest["run_id"]
            staged_path = staged_root / "food_01.json"
            staged = json.loads(staged_path.read_text(encoding="utf-8"))
            manifest_path = root / "raw" / f"foodb_{manifest['run_id']}.manifest.json"
            manifest_text = manifest_path.read_text(encoding="utf-8")
            staged_text = staged_path.read_text(encoding="utf-8")

            self.assertEqual(manifest["record_count"], 1)
            self.assertEqual(manifest["validation_status"], "passed")
            self.assertEqual(manifest["staged_files"][0]["source_count"], 1)
            self.assertFalse(manifest["staged_files"][0]["results_truncated"])
            self.assertEqual(staged["foods"][0]["public_id"], "FOOD900001")
            self.assertNotIn("test-api-key", manifest_text)
            self.assertNotIn("test-api-key", staged_text)


class FooDBJsonFilePipelineTests(unittest.TestCase):
    def test_stages_downloaded_api_json_without_network_or_credentials(self) -> None:
        source_bytes = FIXTURE_PATH.read_bytes()
        payload = json.loads(source_bytes)

        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            input_path = root / "downloaded_response.json"
            input_path.write_bytes(source_bytes)
            with patch(
                "openfoodcl_ai.ingestion.foodb.urlopen",
                side_effect=AssertionError("Offline JSON import must not use the network"),
            ):
                manifest = run_json_file_ingestion(
                    (input_path,),
                    raw_root=root / "raw",
                    staged_root=root / "staged",
                )

            raw_path = (
                root
                / "raw"
                / "foodb"
                / manifest["run_id"]
                / "response_01.json"
            )
            staged_path = (
                root
                / "staged"
                / "foodb"
                / manifest["run_id"]
                / "foods_01.json"
            )
            staged = json.loads(staged_path.read_text(encoding="utf-8"))
            manifest_path = (
                root / "raw" / f"foodb_json_{manifest['run_id']}.manifest.json"
            )

            self.assertEqual(raw_path.read_bytes(), source_bytes)
            self.assertEqual(staged["foods"], payload["value"])
            self.assertEqual(
                staged["license_review_status"],
                "unverified_do_not_redistribute",
            )
            self.assertEqual(manifest["record_count"], 1)
            self.assertEqual(manifest["fetch_status"], "not_applicable")
            self.assertEqual(manifest["validation_status"], "passed")
            self.assertEqual(
                json.loads(manifest_path.read_text(encoding="utf-8"))[
                    "license_review_status"
                ],
                "unverified_do_not_redistribute",
            )

    def test_flags_responses_with_more_matches_than_page_one(self) -> None:
        payload = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        payload["count"] = 37

        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            input_path = root / "response.json"
            input_path.write_text(json.dumps(payload), encoding="utf-8")
            manifest = run_json_file_ingestion(
                (input_path,),
                raw_root=root / "raw",
                staged_root=root / "staged",
            )

        self.assertEqual(manifest["staged_files"][0]["source_count"], 37)
        self.assertTrue(manifest["staged_files"][0]["results_truncated"])

    def test_rejects_json_without_documented_api_response_shape(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            input_path = root / "unknown_export.json"
            input_path.write_text('[{"food_id": 1}]', encoding="utf-8")

            with self.assertRaisesRegex(FooDBError, "value list"):
                run_json_file_ingestion(
                    (input_path,),
                    raw_root=root / "raw",
                    staged_root=root / "staged",
                )


if __name__ == "__main__":
    unittest.main()
