import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from openfoodcl_ai.ingestion.foodb import (
    FooDBError,
    fetch_food_results,
    run_ingestion,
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


if __name__ == "__main__":
    unittest.main()
