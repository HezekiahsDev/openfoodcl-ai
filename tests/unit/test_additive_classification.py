import unittest

from openfoodcl_ai.normalization.additives import (
    FUNCTIONAL_ROLE_LABELS,
    classify_additive_tags,
)


class AdditiveClassificationTests(unittest.TestCase):
    def test_classifies_known_e_number_ranges_and_deduplicates_tags(self) -> None:
        counts = classify_additive_tags(
            [
                "en:e129",
                "en:e211",
                "en:e320",
                "en:e415",
                "en:e621",
                "en:e950",
                "en:e621",
                "en:unknown-additive",
            ]
        )

        self.assertEqual(counts["colorants"], 1)
        self.assertEqual(counts["preservatives"], 1)
        self.assertEqual(counts["antioxidants_acidity_regulators"], 1)
        self.assertEqual(counts["emulsifiers_thickeners"], 1)
        self.assertEqual(counts["flavor_enhancers"], 1)
        self.assertEqual(counts["intense_sweeteners"], 1)
        self.assertEqual(set(counts), set(FUNCTIONAL_ROLE_LABELS))

    def test_does_not_classify_unrecognized_tags(self) -> None:
        counts = classify_additive_tags(["en:unknown-additive", "no-e-code"])

        self.assertEqual(sum(counts.values()), 0)


if __name__ == "__main__":
    unittest.main()
