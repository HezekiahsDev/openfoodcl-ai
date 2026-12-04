import json
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

from openfoodcl_ai.ingestion.open_food_facts import (
    OpenFoodFactsError,
    category_query,
    fetch_category_results,
    search_hits_to_products,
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

    def test_requests_nova_4_products_in_a_category_with_selected_fields(self) -> None:
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'{"hits": []}'
        with patch(
            "openfoodcl_ai.ingestion.open_food_facts.urlopen",
            return_value=response,
        ) as urlopen_mock:
            result = fetch_category_results("seasonings", limit=7)

        self.assertEqual(result["hits"], [])
        request = urlopen_mock.call_args.args[0]
        url = urlparse(request.full_url)
        query = parse_qs(url.query)
        self.assertEqual((url.netloc, url.path), ("search.openfoodfacts.org", "/search"))
        self.assertEqual(query["page_size"], ["7"])
        self.assertEqual(
            query["q"],
            ['categories:"en:condiments" AND NOT categories:"en:sauces" AND nova_group:4'],
        )
        self.assertEqual(query["sort_by"], ["-unique_scans_n"])
        self.assertIn("additives", query["fields"][0].split(","))
        self.assertEqual(request.get_header("User-agent"), "OpenFoodCL-AI/0.1.0")

    def test_other_categories_use_their_own_tag(self) -> None:
        self.assertEqual(
            category_query("snacks"), 'categories:"en:snacks" AND nova_group:4'
        )

    def test_rejects_a_response_without_hits(self) -> None:
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b'{"products": []}'
        with patch(
            "openfoodcl_ai.ingestion.open_food_facts.urlopen",
            return_value=response,
        ), self.assertRaisesRegex(OpenFoodFactsError, "hits list"):
            fetch_category_results("seasonings")


class SearchHitsTests(unittest.TestCase):
    def test_renames_fields_and_brand_tags(self) -> None:
        payload = {
            "hits": [
                {
                    "code": "0000000000001",
                    "product_name": "Synthetic ketchup",
                    "brands": ["xx:Synthetic Brand", "en:Other"],
                    "additives": ["en:e955"],
                    "categories": ["en:sauces"],
                    "nova_group": 4,
                    "_score": 1.5,
                },
                {"code": "2", "product_name": "No brand", "brands": []},
            ]
        }

        converted = search_hits_to_products(payload)["products"]
        products, issues = normalize_openfoodfacts_products({"products": converted})

        self.assertEqual(issues, [])
        self.assertNotIn("_score", converted[0])
        self.assertEqual(products[0].brands, "Synthetic Brand, Other")
        self.assertEqual(products[0].additives_tags, ("en:e955",))
        self.assertEqual(products[0].categories_tags, ("en:sauces",))
        self.assertEqual(products[0].functional_role_counts["intense_sweeteners"], 1)
        self.assertIsNone(products[1].brands)


if __name__ == "__main__":
    unittest.main()
