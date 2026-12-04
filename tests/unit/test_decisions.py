import tempfile
import unittest
from datetime import date
from pathlib import Path

from openfoodcl_ai.normalization.decisions import (
    COLUMNS,
    MatchDecisionError,
    merge_decisions,
    read_decisions,
)

HEADER = "target_source,target_record_id,ingredient_id,decision,note\n"


class DecisionFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary_directory.name)
        self.decisions = self.root / "match_decisions.csv"
        self.queue = self.root / "queue.csv"

    def tearDown(self) -> None:
        self._temporary_directory.cleanup()

    def test_missing_file_means_no_decisions(self) -> None:
        self.assertEqual(read_decisions(self.decisions), [])

    def test_rejects_bad_rows(self) -> None:
        cases = {
            "decision": HEADER + "foodb,FOOD1,culinarydb:1,maybe,\n",
            "target_source": HEADER + "openfoodfacts,1,culinarydb:1,accept,\n",
            "required": HEADER + "foodb,,culinarydb:1,accept,\n",
            "more than once": (
                HEADER + "foodb,F,culinarydb:1,accept,\n" + "foodb,F,culinarydb:1,reject,\n"
            ),
            "missing columns": "target_source,decision\nfoodb,accept\n",
        }
        for message, text in cases.items():
            with self.subTest(message):
                self.decisions.write_text(text)
                with self.assertRaisesRegex(MatchDecisionError, message):
                    read_decisions(self.decisions)

    def test_merge_skips_blank_rows_and_replaces_older_decisions(self) -> None:
        self.decisions.write_text(
            "target_source,target_record_id,ingredient_id,decision,target_name,"
            "ingredient_name,decided_on,note\n"
            "foodb,FOOD2,culinarydb:2,accept,,,2026-01-01,kept\n"
            "foodb,FOOD1,culinarydb:1,accept,,,2026-01-01,\n"
        )
        self.queue.write_text(
            HEADER
            + "foodb,FOOD1,culinarydb:1, Reject ,wrong species\n"
            + "food_data_central,9,culinarydb:3,accept,\n"
            + "food_data_central,8,culinarydb:3,,\n"
        )

        counts = merge_decisions(self.queue, self.decisions, decided_on=date(2026, 12, 4))

        self.assertEqual(counts, {"added": 1, "replaced": 1, "skipped": 1, "total": 3})
        self.assertEqual(
            self.decisions.read_text().splitlines(),
            [
                ",".join(COLUMNS),
                "food_data_central,9,culinarydb:3,accept,,,2026-12-04,",
                "foodb,FOOD1,culinarydb:1,reject,,,2026-12-04,wrong species",
                "foodb,FOOD2,culinarydb:2,accept,,,2026-01-01,kept",
            ],
        )

    def test_merge_leaves_the_file_unchanged_on_a_bad_queue(self) -> None:
        self.decisions.write_text(HEADER + "foodb,FOOD1,culinarydb:1,accept,\n")
        before = self.decisions.read_text()
        self.queue.write_text(HEADER + "foodb,FOOD2,culinarydb:2,yes,\n")

        with self.assertRaisesRegex(MatchDecisionError, "accept or reject"):
            merge_decisions(self.queue, self.decisions)

        self.assertEqual(self.decisions.read_text(), before)


if __name__ == "__main__":
    unittest.main()
