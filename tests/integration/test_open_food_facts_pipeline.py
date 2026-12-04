import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from openfoodcl_ai.ingestion.open_food_facts import OpenFoodFactsError, run_ingestion
from openfoodcl_ai.storage.products import load_latest_products

FIXTURE_PATH = Path(__file__).parents[1] / "fixtures" / "openfoodfacts_search.json"
# Search-a-licious names these fields differently from the product API.
SEARCH_NAMES = {"additives_tags": "additives", "categories_tags": "categories"}


def as_search_response(payload: dict) -> dict:
    """Turn a product-API-shaped fixture into a Search-a-licious response."""
    return {
        "hits": [
            {SEARCH_NAMES.get(key, key): value for key, value in product.items()}
            for product in payload["products"]
        ]
    }


class OpenFoodFactsPipelineTests(unittest.TestCase):
    def test_ingestion_publishes_loadable_versioned_data(self) -> None:
        payload = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        payload["products"].append(
            {"code": "0000000000004", "product_name": "Synthetic product without NOVA"}
        )

        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            with patch(
                "openfoodcl_ai.ingestion.open_food_facts.fetch_category_results",
                return_value=as_search_response(payload),
            ):
                manifest = run_ingestion(
                    categories=("seasonings",),
                    limit_per_category=10,
                    raw_root=root / "raw",
                    curated_root=root / "curated",
                )

            products, loaded_manifest = load_latest_products(root / "curated")

            self.assertEqual(manifest["curated_product_count"], 2)
            self.assertEqual(manifest["skipped_product_count"], 1)
            self.assertEqual(manifest["nova_excluded_record_count"], 1)
            self.assertEqual(manifest["nova_missing_record_count"], 1)
            self.assertEqual(manifest["sodium_available_count"], 1)
            self.assertEqual(manifest["sodium_missing_count"], 1)
            self.assertEqual(manifest["functional_role_counts"]["flavor_enhancers"], 1)
            self.assertEqual(loaded_manifest["run_id"], manifest["run_id"])
            self.assertEqual(len(products), 2)
            self.assertTrue(list((root / "raw").glob("openfoodfacts_*.json")))

    def test_empty_refresh_does_not_replace_active_dataset(self) -> None:
        payload = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))

        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            curated_root = root / "curated"
            with patch(
                "openfoodcl_ai.ingestion.open_food_facts.fetch_category_results",
                return_value=as_search_response(payload),
            ):
                first_manifest = run_ingestion(
                    categories=("seasonings",),
                    raw_root=root / "raw",
                    curated_root=curated_root,
                )

            empty_payload = {"products": []}
            with patch(
                "openfoodcl_ai.ingestion.open_food_facts.fetch_category_results",
                return_value=as_search_response(empty_payload),
            ), self.assertRaisesRegex(OpenFoodFactsError, "active dataset"):
                run_ingestion(
                    categories=("seasonings",),
                    raw_root=root / "raw",
                    curated_root=curated_root,
                )

            _, active_manifest = load_latest_products(curated_root)
            self.assertEqual(active_manifest["run_id"], first_manifest["run_id"])

    def test_duplicates_from_multiple_categories_are_merged(self) -> None:
        payload = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))

        with tempfile.TemporaryDirectory() as temporary_directory:
            root = Path(temporary_directory)
            with (
                patch(
                    "openfoodcl_ai.ingestion.open_food_facts.fetch_category_results",
                    side_effect=[as_search_response(payload), as_search_response(payload)],
                ),
                patch("openfoodcl_ai.ingestion.open_food_facts._reserve_search_slot"),
            ):
                manifest = run_ingestion(
                    categories=("seasonings", "sauces"),
                    raw_root=root / "raw",
                    curated_root=root / "curated",
                )

            products, _ = load_latest_products(root / "curated")
            first_product = next(
                product for product in products if product.product_code == "0000000000001"
            )

            self.assertEqual(manifest["curated_product_count"], 2)
            self.assertEqual(first_product.target_categories, ("sauces", "seasonings"))

    def test_missing_active_dataset_is_reported(self) -> None:
        with (
            tempfile.TemporaryDirectory() as temporary_directory,
            self.assertRaises(FileNotFoundError),
        ):
            load_latest_products(Path(temporary_directory) / "curated")


if __name__ == "__main__":
    unittest.main()
