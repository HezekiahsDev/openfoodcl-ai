import json
import tempfile
import unittest
from pathlib import Path

from openfoodcl_ai.ingestion.open_food_facts import _reserve_search_slot


class SearchRateLimitTests(unittest.TestCase):
    def test_paces_requests_and_caps_a_rolling_minute(self) -> None:
        with tempfile.TemporaryDirectory() as temporary_directory:
            state_path = Path(temporary_directory) / "rate_limit.json"
            current_time = [1000.0]
            waits: list[float] = []

            def clock() -> float:
                return current_time[0]

            def sleeper(seconds: float) -> None:
                waits.append(seconds)
                current_time[0] += seconds

            for _ in range(10):
                _reserve_search_slot(state_path, clock=clock, sleeper=sleeper)

            state = json.loads(state_path.read_text(encoding="utf-8"))
            recent_timestamps = [
                timestamp
                for timestamp in state["request_timestamps"]
                if current_time[0] - timestamp < 60
            ]
            self.assertEqual(len(recent_timestamps), 9)
            self.assertAlmostEqual(waits[-1], 11.3)


if __name__ == "__main__":
    unittest.main()
