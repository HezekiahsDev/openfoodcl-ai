import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError
from urllib.parse import parse_qs

from openfoodcl_ai.ingestion import flavordb
from openfoodcl_ai.ingestion.pubchem import (
    API_URL,
    BATCH_SIZE,
    BUSY_BACKOFF_SECONDS,
    MAX_CIDS_PER_RUN,
    PubChemError,
    collect_flavordb_cids,
    run_ingestion,
)

FIXTURES = Path(__file__).parents[1] / "fixtures"
GREEN = "Request Count status: Green (1%), Request Time status: Green (0%), Service status: Green (10%)"


def _response(payload: dict, throttle: str | None = GREEN) -> MagicMock:
    response = MagicMock()
    response.__enter__.return_value.read.return_value = json.dumps(payload).encode()
    response.__enter__.return_value.headers.get.return_value = throttle
    return response


def _table(*records: dict) -> dict:
    return {"PropertyTable": {"Properties": list(records)}}


def _requested_cids(urlopen_mock: MagicMock, call: int = 0) -> list[int]:
    request = urlopen_mock.call_args_list[call].args[0]
    return [int(cid) for cid in parse_qs(request.data.decode())["cid"][0].split(",")]


class PubChemTests(unittest.TestCase):
    def setUp(self) -> None:
        self._temporary_directory = tempfile.TemporaryDirectory()
        self.root = Path(self._temporary_directory.name)
        sleep_patch = patch("openfoodcl_ai.ingestion.pubchem.time.sleep")
        self.sleep = sleep_patch.start()
        self.addCleanup(sleep_patch.stop)

    def tearDown(self) -> None:
        self._temporary_directory.cleanup()

    def _flavordb_run(self) -> Path:
        manifest = flavordb.run_ingestion(
            (FIXTURES / "flavordb_entity.json", FIXTURES / "flavordb_molecule.json"),
            raw_root=self.root / "raw",
            staged_root=self.root / "staged",
        )
        return self.root / "staged" / "flavordb" / manifest["run_id"]

    def _run(self, urlopen_side_effect, **kwargs) -> tuple[dict, MagicMock]:
        with patch(
            "openfoodcl_ai.ingestion.pubchem.urlopen", side_effect=urlopen_side_effect
        ) as urlopen_mock:
            manifest = run_ingestion(
                raw_root=self.root / "raw", staged_root=self.root / "staged", **kwargs
            )
        return manifest, urlopen_mock

    def test_collects_cids_from_staged_entity_and_molecule_records(self) -> None:
        cids = collect_flavordb_cids([self._flavordb_run()])

        self.assertEqual(
            cids,
            {
                900000001: {
                    "flavordb_entity_ids": [900001],
                    "flavordb_common_names": ["Synthetic Flavor Molecule"],
                },
                900000002: {
                    "flavordb_entity_ids": [],
                    "flavordb_common_names": ["Synthetic Aroma Molecule"],
                },
            },
        )

    def test_stages_properties_and_reports_missing_cids(self) -> None:
        payload = _table(
            {"CID": 900000001, "Title": "Synthetic flavor molecule", "MolecularWeight": "46.07"},
            {"CID": 900000002},
        )
        manifest, urlopen_mock = self._run(
            [_response(payload)], flavordb_runs=[self._flavordb_run()]
        )

        request = urlopen_mock.call_args.args[0]
        self.assertEqual(request.full_url, API_URL)
        self.assertEqual(request.method, "POST")
        self.assertEqual(_requested_cids(urlopen_mock), [900000001, 900000002])

        staged = json.loads(
            (
                self.root / "staged" / "pubchem" / manifest["run_id"] / "compounds.json"
            ).read_text(encoding="utf-8")
        )
        found, missing = staged["compounds"]
        self.assertTrue(found["found"])
        self.assertEqual(found["properties"]["MolecularWeight"], "46.07")
        self.assertEqual(found["flavordb_entity_ids"], [900001])
        self.assertTrue(found["title_matches_flavordb_name"])
        self.assertEqual(found["pubchem_record_url"], "https://pubchem.ncbi.nlm.nih.gov/compound/900000001")
        self.assertFalse(missing["found"])
        self.assertIsNone(missing["title_matches_flavordb_name"])

        self.assertEqual(manifest["fetch_status"], "complete")
        self.assertEqual(manifest["quality"]["missing_cids"], [900000002])
        self.assertEqual(manifest["raw_files"][0]["throttling_control"], GREEN)
        self.sleep.assert_not_called()

    def test_batches_requests_and_spaces_them(self) -> None:
        cids = list(range(1, BATCH_SIZE + 51))
        responses = [
            _response(_table(*({"CID": cid, "Title": "x"} for cid in cids[:BATCH_SIZE]))),
            _response(_table(*({"CID": cid, "Title": "x"} for cid in cids[BATCH_SIZE:]))),
        ]
        manifest, urlopen_mock = self._run(responses, cids=cids)

        self.assertEqual(urlopen_mock.call_count, 2)
        self.assertEqual(_requested_cids(urlopen_mock, 0), cids[:BATCH_SIZE])
        self.assertEqual(_requested_cids(urlopen_mock, 1), cids[BATCH_SIZE:])
        self.assertEqual(self.sleep.call_count, 1)
        self.assertEqual(manifest["quality"]["found_cids"], len(cids))

    def test_retries_busy_server_and_backs_off_under_heavy_load(self) -> None:
        busy = HTTPError(API_URL, 503, "busy", {}, None)
        overloaded = "Request Count status: Green (2%), Request Time status: Green (0%), Service status: Black (140%)"
        cids = list(range(1, BATCH_SIZE + 2))
        manifest, urlopen_mock = self._run(
            [
                busy,
                _response(_table(*({"CID": cid} for cid in cids[:BATCH_SIZE])), overloaded),
                _response(_table({"CID": cids[-1]}), overloaded),
            ],
            cids=cids,
        )

        self.assertEqual(urlopen_mock.call_count, 3)
        sleeps = [call.args[0] for call in self.sleep.call_args_list]
        # Retry delay, then one load back-off between batches; none after the last batch.
        self.assertEqual(sleeps[:2], [10.0, BUSY_BACKOFF_SECONDS])
        self.assertEqual(len(sleeps), 3)
        self.assertLessEqual(sleeps[2], 1.0)
        self.assertEqual(manifest["fetch_status"], "complete")

    def test_stops_when_pubchem_reports_client_over_limit(self) -> None:
        blocked = "Request Count status: Black (101%), Request Time status: Green (0%), Service status: Green (5%)"
        with self.assertRaisesRegex(PubChemError, "over its request limit"):
            self._run([_response(_table({"CID": 702}), blocked)], cids=[702])

        manifest_path = next((self.root / "raw").glob("pubchem_*.manifest.json"))
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(manifest["fetch_status"], "failed")

    def test_rejects_bad_input_and_unexpected_responses(self) -> None:
        with self.assertRaisesRegex(ValueError, "positive integers"):
            run_ingestion(cids=[0], raw_root=self.root / "raw", staged_root=self.root / "staged")
        with self.assertRaisesRegex(ValueError, "at most"):
            run_ingestion(
                cids=range(1, MAX_CIDS_PER_RUN + 2),
                raw_root=self.root / "raw",
                staged_root=self.root / "staged",
            )
        with self.assertRaisesRegex(PubChemError, "unexpected CID: 999"):
            self._run([_response(_table({"CID": 999}))], cids=[702])
        with self.assertRaisesRegex(PubChemError, "HTTP 400"):
            self._run([HTTPError(API_URL, 400, "bad", {}, None)], cids=[702])
        with self.assertRaisesRegex(PubChemError, "not found"):
            collect_flavordb_cids([self.root / "missing"])


if __name__ == "__main__":
    unittest.main()
