import json
import os
import tempfile
import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest

from openfoodcl_ai.models import FoodProduct
from openfoodcl_ai.normalization.additives import classify_additive_tags

APP = Path(__file__).parents[2] / "app.py"


def _record(code: str, categories: tuple[str, ...], tags: tuple[str, ...]) -> dict:
    return FoodProduct(
        product_code=code,
        product_name=f"Synthetic product {code}",
        brands=None,
        categories_tags=(),
        ingredients_text="Synthetic ingredients",
        sodium_mg_per_100g=None,
        sodium_status="missing",
        additives_tags=tags,
        nova_group=4,
        quantity=None,
        source_url=f"https://world.openfoodfacts.org/product/{code}",
        target_categories=categories,
        functional_role_counts=classify_additive_tags(tags),
    ).to_record()


class AppTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        root = Path(self._temporary_directory.name)
        snapshot = root / "data" / "curated" / "openfoodfacts" / "R1"
        snapshot.mkdir(parents=True)
        products = [
            _record("1", ("snacks",), ("en:e211",)),
            _record("2", ("sauces",), ("en:e211", "en:e621")),
            _record("3", ("snacks",), ("en:e621",)),
        ]
        (snapshot / "products.json").write_text(json.dumps({"products": products}))
        (snapshot / "manifest.json").write_text(json.dumps({"run_id": "R1"}))
        (root / "data" / "curated" / "openfoodfacts_latest.json").write_text(
            json.dumps({"products_path": "openfoodfacts/R1/products.json"})
        )
        # The app reads data/curated relative to the working directory.
        self._previous_directory = Path.cwd()
        os.chdir(root)

    def tearDown(self) -> None:
        os.chdir(self._previous_directory)
        self._temporary_directory.cleanup()

    def _product_codes(self, app: AppTest) -> list[str]:
        return [url.rsplit("/", 1)[1] for url in app.dataframe[-1].value["Product data"]]

    def test_shows_analysis_and_filters_by_category_and_role(self) -> None:
        app = AppTest.from_file(str(APP), default_timeout=60).run()
        self.assertFalse(app.exception)
        self.assertIn("Additive roles by category", [header.value for header in app.subheader])
        self.assertEqual(self._product_codes(app), ["1", "2", "3"])

        app.selectbox[1].select("Preservatives (E200-E299)").run()
        self.assertEqual(self._product_codes(app), ["1", "2"])

        app.selectbox[0].select("Snacks").run()
        self.assertEqual(self._product_codes(app), ["1"])


if __name__ == "__main__":
    unittest.main()
