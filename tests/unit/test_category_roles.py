import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from openfoodcl_ai.analytics import category_roles
from openfoodcl_ai.analytics.category_roles import (
    ALL_CATEGORIES,
    analyze,
    evidence_level,
    format_report,
    format_share,
    wilson_interval,
)
from openfoodcl_ai.models import FoodProduct
from openfoodcl_ai.normalization.additives import classify_additive_tags
from openfoodcl_ai.ui.analysis import (
    category_label,
    evidence_rows,
    role_share_rows,
    top_tag_rows,
)


def product(
    code: str,
    categories: tuple[str, ...],
    tags: tuple[str, ...] = (),
    ingredients: str | None = "Water, salt",
) -> FoodProduct:
    return FoodProduct(
        product_code=code,
        product_name=f"Synthetic product {code}",
        brands=None,
        categories_tags=(),
        ingredients_text=ingredients,
        sodium_mg_per_100g=None,
        sodium_status="missing",
        additives_tags=tags,
        nova_group=4,
        quantity=None,
        source_url=f"https://world.openfoodfacts.org/product/{code}",
        target_categories=categories,
        functional_role_counts=classify_additive_tags(tags),
    )


PRODUCTS = [
    product("1", ("seasonings",), ("en:e621", "en:e330")),
    # Matched two category queries: counted in both, once in "all".
    product("2", ("seasonings", "sauces"), ("en:e211",)),
    # Ingredient list but no tags: known to have none of the tagged additives.
    product("3", ("sauces",)),
    # Neither tags nor ingredients: additive content unknown.
    product("4", ("snacks",), ingredients=None),
    # Tags only outside the six role ranges.
    product("5", ("snacks",), ("en:e500", "en:e1422"), ingredients=None),
]


class StatisticsTests(unittest.TestCase):
    def test_wilson_interval(self) -> None:
        self.assertIsNone(wilson_interval(0, 0))
        low, high = wilson_interval(5, 10)
        self.assertAlmostEqual(low, 0.2366, places=4)
        self.assertAlmostEqual(high, 0.7634, places=4)
        low, high = wilson_interval(0, 10)
        self.assertEqual(low, 0.0)
        self.assertAlmostEqual(high, 0.2775, places=4)

    def test_evidence_levels(self) -> None:
        self.assertEqual(evidence_level(29, 29), "limited")
        self.assertEqual(evidence_level(30, 30), "complete")
        self.assertEqual(evidence_level(40, 35), "partial")
        self.assertEqual(evidence_level(50, 35), "limited")


class AnalyzeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.report = analyze(PRODUCTS, categories=("seasonings", "sauces"))

    def test_category_rows_and_coverage(self) -> None:
        rows = [
            (summary.category, summary.products, summary.with_additive_data, summary.no_tags_found)
            for summary in self.report.categories
        ]
        self.assertEqual(
            rows,
            [
                (ALL_CATEGORIES, 5, 4, 1),
                ("seasonings", 2, 2, 0),
                ("sauces", 2, 2, 1),
                # Not listed, so it follows alphabetically.
                ("snacks", 2, 1, 0),
            ],
        )
        self.assertEqual(self.report.categories[0].coverage, 0.8)
        self.assertTrue(all(summary.evidence == "limited" for summary in self.report.categories))

    def test_role_shares_leave_out_unknown_products(self) -> None:
        preservatives = self.report.share("sauces", "preservatives")
        self.assertEqual(
            (preservatives.products_with_role, preservatives.products_with_additive_data),
            (1, 2),
        )
        self.assertEqual(preservatives.share, 0.5)
        overall = self.report.share(ALL_CATEGORIES, "flavor_enhancers")
        self.assertEqual((overall.products_with_role, overall.products_with_additive_data), (1, 4))
        self.assertEqual((overall.interval_low, overall.interval_high), (0.0456, 0.6994))
        snacks = self.report.share("snacks", "colorants")
        self.assertEqual((snacks.share, snacks.products_with_additive_data), (0.0, 1))

    def test_tags_and_roles_per_product(self) -> None:
        self.assertEqual(
            [(tag.tag, tag.products, tag.share) for tag in self.report.top_tags_by_role["preservatives"]],
            [("en:e211", 1, 0.25)],
        )
        self.assertEqual(
            [tag.tag for tag in self.report.top_tags_outside_roles], ["en:e1422", "en:e500"]
        )
        self.assertEqual(self.report.top_tags_by_role["colorants"], [])
        self.assertEqual(
            self.report.roles_per_product, {0: 2, 1: 1, 2: 1, 3: 0, 4: 0, 5: 0, 6: 0}
        )

    def test_empty_group_has_no_share(self) -> None:
        report = analyze([product("9", ("snacks",), ingredients=None)])
        share = report.share("snacks", "colorants")
        self.assertIsNone(share.share)
        self.assertIsNone(share.interval_low)
        self.assertEqual(format_share(share), "no data")

    def test_text_report(self) -> None:
        text = format_report(self.report)

        self.assertIn("Descriptive only", text)
        self.assertIn("50% (9%-91%), 1 of 2", text)
        self.assertIn("Outside the six roles: en:e1422 (1), en:e500 (1)", text)
        self.assertIn("Products by number of roles present: 0: 2, 1: 1, 2: 1", text)
        json.dumps(self.report.to_dict())


class DisplayRowsTests(unittest.TestCase):
    def test_rows_for_the_app_tables(self) -> None:
        report = analyze(PRODUCTS, categories=("plant-based-foods-and-beverages", "sauces"))

        evidence = evidence_rows(report)
        shares = role_share_rows(report)
        tags = top_tag_rows(report)

        self.assertEqual(evidence[0]["Category"], "All categories (each product once)")
        self.assertEqual(evidence[1]["Category"], "Plant based foods and beverages")
        self.assertEqual(evidence[1]["Products"], 0)
        self.assertTrue(evidence[0]["Evidence"].startswith("Limited"))
        self.assertEqual(shares[1]["Preservatives (E200-E299)"], "no data")
        self.assertEqual(shares[2]["Preservatives (E200-E299)"], "50% (9%-91%), 1 of 2")
        self.assertIn({"Role": "Outside the six roles", "Tag": "en:e500", "Products": 1}, tags)
        self.assertEqual(category_label("snacks"), "Snacks")


class CommandLineTests(unittest.TestCase):
    def test_writes_json_from_the_latest_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "report.json"
            with (
                mock.patch(
                    "openfoodcl_ai.storage.products.load_latest_products",
                    return_value=(PRODUCTS, {"run_id": "20260101T000000000000Z"}),
                ),
                mock.patch(
                    "sys.argv",
                    ["category_roles", "--curated-root", str(root), "--output", str(output)],
                ),
                mock.patch("builtins.print"),
            ):
                category_roles.main()

            payload = json.loads(output.read_text())
        self.assertEqual(payload["snapshot"], "20260101T000000000000Z")
        self.assertEqual(payload["categories"][0]["products"], 5)

    def test_explains_a_missing_snapshot(self) -> None:
        with (
            tempfile.TemporaryDirectory() as directory,
            mock.patch("sys.argv", ["category_roles", "--curated-root", directory]),
            self.assertRaisesRegex(SystemExit, "Import one first"),
        ):
            category_roles.main()


if __name__ == "__main__":
    unittest.main()
