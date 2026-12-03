import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from openfoodcl_ai.ingestion.food_data_central import (
    DATA_TYPES,
    FoodDataCentralError,
    fetch_search_results,
    run_ingestion,
)

FIXTURE_PATH = Path(__file__).parents[1] / "fixtures" / "fdc_search.json"


class FetchFoodDataCentralTests(unittest.TestCase):
    def setUp(self) -> None:
        self.payload = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))

    def test_posts_bounded_search_with_reference_data_types(self) -> None:
        response = MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps(
            self.payload
        ).encode("utf-8")
        with patch(
            "openfoodcl_ai.ingestion.food_data_central.urlopen",
            return_value=response,
        ) as urlopen_mock:
            result = fetch_search_results(
                "chickpeas",
                "test-api-key",
                page_size=5,
            )

        request = urlopen_mock.call_args.args[0]
        self.assertEqual(result["foods"][0]["fdcId"], 999999999)
        self.assertEqual(request.method, "POST")
        self.assertEqual(request.full_url, "https://api.nal.usda.gov/fdc/v1/foods/search")
        self.assertEqual(request.get_header("X-api-key"), "test-api-key")
        self.assertNotIn("test-api-key", request.full_url)
        request_body = json.loads(request.data)
        self.assertEqual(request_body["query"], "chickpeas")
        self.assertEqual(request_body["dataType"], list(DATA_TYPES))
        self.assertEqual(request_body["pageSize"], 5)

    def test_requires_api_key_and_valid_page_size(self) -> None:
        with self.assertRaisesRegex(ValueError, "API key is required"):
            fetch_search_results("chickpeas", "")
        with self.assertRaisesRegex(ValueError, "Page size"):
            fetch_search_results("chickpeas", "test-api-key", page_size=101)

    def test_rejects_invalid_food_schema(self) -> None:
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'{"foods":[{}]}'
        with (
            patch(
                "openfoodcl_ai.ingestion.food_data_central.urlopen",
                return_value=response,
            ),
            self.assertRaisesRegex(FoodDataCentralError, "valid ID and description"),
        ):
            fetch_search_results("chickpeas", "test-api-key")


class FoodDataCentralPipelineTests(unittest.TestCase):
    def test_ingestion_writes_raw_and_staged_data_without_api_key(self) -> None:
        payload = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))

        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            with patch(
                "openfoodcl_ai.ingestion.food_data_central.fetch_search_results",
                return_value=payload,
            ):
                manifest = run_ingestion(
                    ("chickpeas",),
                    "test-api-key",
                    page_size=5,
                    raw_root=root / "raw",
                    staged_root=root / "staged",
                )

            staged_path = root / "staged" / "food_data_central" / manifest["run_id"] / "query_01.json"
            staged = json.loads(staged_path.read_text(encoding="utf-8"))
            raw_manifest_path = root / "raw" / f"food_data_central_{manifest['run_id']}.manifest.json"
            raw_manifest = raw_manifest_path.read_text(encoding="utf-8")

            self.assertEqual(manifest["record_count"], 1)
            self.assertEqual(staged["foods"][0]["fdcId"], 999999999)
            self.assertEqual(staged["foods"][0]["foodNutrients"][0]["amount"], 1.23)
            self.assertNotIn("test-api-key", raw_manifest)
            self.assertNotIn("test-api-key", staged_path.read_text(encoding="utf-8"))
            self.assertEqual(manifest["staged_files"][0]["total_hits"], 1)
            self.assertFalse(manifest["staged_files"][0]["results_truncated"])
            self.assertEqual(manifest["fetch_status"], "passed")
            self.assertEqual(manifest["validation_status"], "passed")

    def test_flags_searches_with_more_hits_than_returned(self) -> None:
        payload = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        payload["totalHits"] = 250

        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            with patch(
                "openfoodcl_ai.ingestion.food_data_central.fetch_search_results",
                return_value=payload,
            ):
                manifest = run_ingestion(
                    ("chickpeas",),
                    "test-api-key",
                    raw_root=root / "raw",
                    staged_root=root / "staged",
                )

        self.assertEqual(manifest["staged_files"][0]["total_hits"], 250)
        self.assertTrue(manifest["staged_files"][0]["results_truncated"])


if __name__ == "__main__":
    unittest.main()
