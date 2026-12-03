import json
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

from openfoodcl_ai.ingestion.open_food_facts import (
    OpenFoodFactsError,
    fetch_category_results,
)
from openfoodcl_ai.normalization.products import normalize_openfoodfacts_products

FIXTURE_PATH = Path(__file__).parents[1] / "fixtures" / "openfoodfacts_search.json"


class NormalizeOpenFoodFactsProductsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.payload = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))

    def test_normalizes_product_fields_and_sodium_units(self) -> None:
        products, issues = normalize_openfoodfacts_products(self.payload)

        self.assertEqual(len(products), 3)
        self.assertEqual(len(issues), 1)
        self.assertEqual(products[0].product_name, "Example Savory Seasoning Cube")
        self.assertEqual(products[0].sodium_mg_per_100g, 12500)
        self.assertEqual(products[0].sodium_status, "available")
        self.assertEqual(products[0].additives_tags, ("en:e621",))
        self.assertEqual(products[0].nova_group, 4)
        self.assertEqual(products[0].source_url, "https://world.openfoodfacts.org/product/0000000000001")

    def test_missing_sodium_is_not_interpreted_as_zero(self) -> None:
        products, _ = normalize_openfoodfacts_products(self.payload)

        self.assertIsNone(products[1].sodium_mg_per_100g)
        self.assertEqual(products[1].sodium_status, "missing")

    def test_zero_and_invalid_sodium_remain_distinguishable(self) -> None:
        products, _ = normalize_openfoodfacts_products(
            {
                "products": [
                    {
                        "code": "zero",
                        "product_name": "Zero sodium sample",
                        "nutriments": {"sodium_100g": 0},
                    },
                    {
                        "code": "invalid",
                        "product_name": "Invalid sodium sample",
                        "nutriments": {"sodium_100g": -1},
                    },
                ]
            }
        )

        self.assertEqual(products[0].sodium_mg_per_100g, 0)
        self.assertEqual(products[0].sodium_status, "available")
        self.assertIsNone(products[1].sodium_mg_per_100g)
        self.assertEqual(products[1].sodium_status, "invalid")

    def test_invalid_search_shape_is_rejected(self) -> None:
        with self.assertRaisesRegex(TypeError, "products list"):
            normalize_openfoodfacts_products({"products": None})


class FetchSearchResultsTests(unittest.TestCase):
    def test_validates_category_and_bounded_limit(self) -> None:
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            fetch_category_results("unknown-category")
        with self.assertRaisesRegex(ValueError, "between 1 and 100"):
            fetch_category_results("seasonings", limit=101)

    def test_reports_invalid_json_response(self) -> None:
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b"not-json"
        with patch(
            "openfoodcl_ai.ingestion.open_food_facts.urlopen",
            return_value=response,
        ), self.assertRaisesRegex(OpenFoodFactsError, "invalid JSON"):
            fetch_category_results("seasonings")

    def test_requests_only_selected_fields_with_bounded_page_size(self) -> None:
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'{"products": []}'
        with patch(
            "openfoodcl_ai.ingestion.open_food_facts.urlopen",
            return_value=response,
        ) as urlopen_mock:
            result = fetch_category_results("seasonings", limit=7)

        self.assertEqual(result["products"], [])
        request = urlopen_mock.call_args.args[0]
        query = parse_qs(urlparse(request.full_url).query)
        self.assertEqual(
            query["page_size"],
            ["7"],
        )
        self.assertEqual(query["categories_tags_en"], ["seasonings"])
        self.assertNotIn("search_terms", query)
        self.assertEqual(request.get_header("User-agent"), "OpenFoodCL-AI/0.1.0")


if __name__ == "__main__":
    unittest.main()
