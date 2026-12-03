"""Look up PubChem properties for the molecules in staged FlavorDB runs.

FlavorDB uses PubChem compound IDs (CIDs) as its molecule key. This module
collects the CIDs from one or more staged FlavorDB runs (or takes CIDs
directly), asks PubChem's PUG-REST service for a fixed set of computed
properties in batches, and stages the results with provenance.

PubChem asks for no more than 5 requests per second and throttles or blocks
clients that exceed its limits (https://pubchem.ncbi.nlm.nih.gov/docs/programmatic-access,
checked 2026-12-03). This module sends at most one request per second, reads
PubChem's ``X-Throttling-Control`` header after every request, slows down
when PubChem reports heavy load, stops if PubChem reports this client over its
limit, and caps each run at 1,000 CIDs (10 requests).
"""

import argparse
import json
import re
import time
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from openfoodcl_ai.ingestion._io import sha256_file, write_json_atomically

SOURCE_NAME = "PubChem"
PROPERTIES = (
    "Title",
    "IUPACName",
    "MolecularFormula",
    "MolecularWeight",
    "ExactMass",
    "SMILES",
    "ConnectivitySMILES",
    "InChI",
    "InChIKey",
    "XLogP",
    "TPSA",
    "HBondDonorCount",
    "HBondAcceptorCount",
)
API_URL = (
    "https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/property/"
    + ",".join(PROPERTIES)
    + "/JSON"
)
COMPOUND_URL = "https://pubchem.ncbi.nlm.nih.gov/compound/{cid}"
USAGE_POLICY_URL = "https://pubchem.ncbi.nlm.nih.gov/docs/programmatic-access"
DATA_POLICY_URL = "https://www.ncbi.nlm.nih.gov/home/about/policies/"
REPORTED_TERMS = (
    "NCBI places no restrictions on the use or distribution of the molecular "
    "data it holds; some deposited material carries its submitter's terms."
)
USER_AGENT = "OpenFoodCL-AI/0.1.0"

BATCH_SIZE = 100
MAX_CIDS_PER_RUN = 1000
MIN_REQUEST_INTERVAL_SECONDS = 1.0
BUSY_BACKOFF_SECONDS = 10.0
RETRY_DELAYS_SECONDS = (10.0, 30.0)
_THROTTLE_PATTERN = re.compile(
    r"(Request Count|Request Time|Service) status:\s*(Green|Yellow|Red|Black)",
    re.IGNORECASE,
)


class PubChemError(RuntimeError):
    """Raised when a PubChem request, response or input is unusable."""


def collect_flavordb_cids(staged_runs: Iterable[str | Path]) -> dict[int, dict[str, list]]:
    """Return each PubChem CID in staged FlavorDB runs with the FlavorDB context."""
    found: dict[int, dict[str, list]] = {}
    for staged_run in staged_runs:
        run_dir = _resolve_flavordb_run(staged_run)
        record_paths = sorted(
            path
            for path in run_dir.glob("*.json")
            if path.name.startswith(("entity_", "molecule_"))
        )
        if not record_paths:
            raise PubChemError(f"No staged FlavorDB records in {run_dir}.")
        for path in record_paths:
            record = _read_json(path)
            if record.get("source") != "FlavorDB":
                raise PubChemError(f"{path.name} is not a staged FlavorDB record.")
            if "entity" in record:
                entity_id = record["entity"].get("entity_id")
                molecules = record["entity"].get("molecules", [])
            else:
                entity_id = None
                molecules = [record.get("molecule", {})]
            for molecule in molecules:
                cid = molecule.get("pubchem_id")
                if not _is_cid(cid):
                    raise PubChemError(f"{path.name} has an invalid PubChem ID: {cid!r}")
                context = found.setdefault(
                    cid, {"flavordb_entity_ids": [], "flavordb_common_names": []}
                )
                if entity_id is not None and entity_id not in context["flavordb_entity_ids"]:
                    context["flavordb_entity_ids"].append(entity_id)
                name = molecule.get("common_name")
                if isinstance(name, str) and name not in context["flavordb_common_names"]:
                    context["flavordb_common_names"].append(name)
    return found


def fetch_properties(
    cids: list[int],
    timeout_seconds: float = 30,
) -> tuple[dict[str, Any], str | None]:
    """Fetch one batch of CIDs, retrying when PubChem is busy (HTTP 503)."""
    if not cids or len(cids) > BATCH_SIZE or not all(_is_cid(cid) for cid in cids):
        raise ValueError(f"A batch must hold 1 to {BATCH_SIZE} positive integer CIDs.")
    # A POST body keeps long CID lists out of the URL, as PUG-REST recommends.
    request = Request(
        API_URL,
        data=urlencode({"cid": ",".join(map(str, cids))}).encode("ascii"),
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method="POST",
    )

    for attempt in range(len(RETRY_DELAYS_SECONDS) + 1):
        try:
            with urlopen(request, timeout=timeout_seconds) as response:
                throttle = response.headers.get("X-Throttling-Control")
                payload = json.loads(response.read())
            break
        except HTTPError as error:
            if error.code == 503 and attempt < len(RETRY_DELAYS_SECONDS):
                time.sleep(RETRY_DELAYS_SECONDS[attempt])
                continue
            message = (
                "PubChem is busy or throttling requests (HTTP 503); try again later."
                if error.code == 503
                else f"PubChem returned HTTP {error.code}."
            )
            raise PubChemError(message) from error
        except (URLError, TimeoutError) as error:
            reason = error.reason if isinstance(error, URLError) else error
            raise PubChemError(f"Could not reach PubChem: {reason}") from error
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise PubChemError("PubChem returned invalid JSON.") from error

    _extract_properties(payload, cids)
    return payload, throttle


def run_ingestion(
    cids: Iterable[int] = (),
    flavordb_runs: Iterable[str | Path] = (),
    raw_root: Path = Path("data/raw"),
    staged_root: Path = Path("data/staged"),
) -> dict[str, Any]:
    """Fetch PubChem properties for the requested CIDs and stage them."""
    cids = list(cids)
    flavordb_runs = list(flavordb_runs)
    context = collect_flavordb_cids(flavordb_runs)
    for cid in cids:
        if not _is_cid(cid):
            raise ValueError(f"PubChem CIDs must be positive integers: {cid!r}")
        context.setdefault(cid, {"flavordb_entity_ids": [], "flavordb_common_names": []})
    selected = sorted(context)
    if not selected:
        raise ValueError("Provide at least one CID or staged FlavorDB run.")
    if len(selected) > MAX_CIDS_PER_RUN:
        raise ValueError(
            f"A run can look up at most {MAX_CIDS_PER_RUN} CIDs; got {len(selected)}."
        )

    fetched_at = datetime.now(timezone.utc)
    run_id = fetched_at.strftime("%Y%m%dT%H%M%S%fZ")
    raw_run_root = raw_root / "pubchem" / run_id
    staged_run_root = staged_root / "pubchem" / run_id
    raw_run_root.mkdir(parents=True, exist_ok=False)
    manifest_path = raw_root / f"pubchem_{run_id}.manifest.json"
    manifest: dict[str, Any] = {
        "source": SOURCE_NAME,
        "source_registry_id": "pubchem",
        "schema_version": 1,
        "api_url": API_URL,
        "properties": list(PROPERTIES),
        "usage_policy_url": USAGE_POLICY_URL,
        "data_policy_url": DATA_POLICY_URL,
        "reported_terms": REPORTED_TERMS,
        "flavordb_runs": [str(_resolve_flavordb_run(run)) for run in flavordb_runs],
        "requested_cid_count": len(selected),
        "fetched_at": fetched_at.isoformat(),
        "run_id": run_id,
        "fetch_status": "in_progress",
        "validation_status": "pending",
        "raw_files": [],
        "staged_files": [],
    }
    write_json_atomically(manifest_path, manifest)

    properties_by_cid: dict[int, dict[str, Any]] = {}
    last_request_at: float | None = None
    for batch_number, start in enumerate(range(0, len(selected), BATCH_SIZE), start=1):
        batch = selected[start : start + BATCH_SIZE]
        if last_request_at is not None:
            time.sleep(
                max(0.0, last_request_at + MIN_REQUEST_INTERVAL_SECONDS - time.monotonic())
            )
        try:
            payload, throttle = fetch_properties(batch)
        except (PubChemError, ValueError) as error:
            _fail(manifest_path, manifest, batch_number, error)
            raise
        last_request_at = time.monotonic()

        raw_path = raw_run_root / f"batch_{batch_number:03d}.json"
        write_json_atomically(raw_path, payload)
        manifest["raw_files"].append(
            {
                "path": str(raw_path.relative_to(raw_root)),
                "sha256": sha256_file(raw_path),
                "cid_count": len(batch),
                "throttling_control": throttle,
            }
        )
        for record in _extract_properties(payload, batch):
            properties_by_cid[record["CID"]] = record

        statuses = _throttle_statuses(throttle)
        if "black" in (statuses.get("request count"), statuses.get("request time")):
            error = PubChemError(
                "PubChem reports this client is over its request limit; stopping."
            )
            _fail(manifest_path, manifest, batch_number + 1, error)
            raise error
        more_batches = start + BATCH_SIZE < len(selected)
        if more_batches and {"red", "black"} & set(statuses.values()):
            time.sleep(BUSY_BACKOFF_SECONDS)

    compounds = []
    missing = []
    for cid in selected:
        record = properties_by_cid.get(cid, {"CID": cid})
        found = len(record) > 1
        if not found:
            missing.append(cid)
        title = record.get("Title")
        names = context[cid]["flavordb_common_names"]
        compounds.append(
            {
                "cid": cid,
                "found": found,
                "pubchem_record_url": COMPOUND_URL.format(cid=cid),
                "properties": {key: value for key, value in record.items() if key != "CID"},
                "flavordb_entity_ids": context[cid]["flavordb_entity_ids"],
                "flavordb_common_names": names,
                "title_matches_flavordb_name": (
                    _names_match(title, names) if found and names and title else None
                ),
            }
        )

    staged_path = staged_run_root / "compounds.json"
    write_json_atomically(
        staged_path,
        {
            "source": SOURCE_NAME,
            "retrieved_at": fetched_at.isoformat(),
            "api_url": API_URL,
            "data_policy_url": DATA_POLICY_URL,
            "reported_terms": REPORTED_TERMS,
            "compounds": compounds,
        },
    )
    manifest.update(
        {
            "fetch_status": "complete",
            "validation_status": "passed",
            "record_count": len(compounds) - len(missing),
            "staged_files": [
                {
                    "path": str(staged_path.relative_to(staged_root)),
                    "sha256": sha256_file(staged_path),
                    "record_count": len(compounds),
                }
            ],
            "quality": {
                "requested_cids": len(selected),
                "found_cids": len(selected) - len(missing),
                "missing_cids": missing,
                "title_differs_from_flavordb_name": sum(
                    compound["title_matches_flavordb_name"] is False for compound in compounds
                ),
                "missing_property_counts": {
                    prop: sum(
                        compound["found"] and prop not in compound["properties"]
                        for compound in compounds
                    )
                    for prop in PROPERTIES
                },
            },
        }
    )
    write_json_atomically(manifest_path, manifest)
    write_json_atomically(staged_run_root / "manifest.json", manifest)
    return manifest


def latest_flavordb_run(staged_root: Path = Path("data/staged")) -> Path:
    """Return the newest staged FlavorDB run folder."""
    runs = sorted(path for path in (staged_root / "flavordb").glob("*") if path.is_dir())
    if not runs:
        raise PubChemError(f"No staged FlavorDB runs under {staged_root / 'flavordb'}.")
    return runs[-1]


def _fail(manifest_path: Path, manifest: dict[str, Any], batch: int, error: Exception) -> None:
    write_json_atomically(
        manifest_path,
        {
            **manifest,
            "fetch_status": "failed",
            "validation_status": "failed",
            "failed_batch": batch,
            "error": str(error),
        },
    )


def _extract_properties(payload: Any, requested: list[int]) -> list[dict[str, Any]]:
    table = payload.get("PropertyTable") if isinstance(payload, dict) else None
    records = table.get("Properties") if isinstance(table, dict) else None
    if not isinstance(records, list):
        raise PubChemError("PubChem response has no PropertyTable.Properties list.")
    seen: set[int] = set()
    for record in records:
        cid = record.get("CID") if isinstance(record, dict) else None
        if not _is_cid(cid) or cid not in requested or cid in seen:
            raise PubChemError(f"PubChem response has an unexpected CID: {cid!r}")
        seen.add(cid)
    return records


def _throttle_statuses(header: str | None) -> dict[str, str]:
    return {
        name.lower(): status.lower()
        for name, status in _THROTTLE_PATTERN.findall(header or "")
    }


def _names_match(title: str, names: list[str]) -> bool:
    return any(title.casefold().strip() == name.casefold().strip() for name in names)


def _is_cid(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _resolve_flavordb_run(staged_run: str | Path) -> Path:
    path = Path(staged_run).expanduser()
    if not path.is_dir():
        raise PubChemError(f"Staged FlavorDB run folder not found: {path}")
    return path.resolve()


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as error:
        raise PubChemError(f"Could not read {path.name}: {error}") from error
    if not isinstance(payload, dict):
        raise PubChemError(f"{path.name} does not hold a JSON object.")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument(
        "--flavordb-run",
        action="append",
        default=[],
        help="Staged FlavorDB run folder, or 'latest'; may be repeated",
    )
    parser.add_argument("--cid", nargs="+", type=int, default=[], help="PubChem CIDs")
    args = parser.parse_args()
    runs = [
        latest_flavordb_run() if run == "latest" else Path(run) for run in args.flavordb_run
    ]
    if not runs and not args.cid:
        parser.error("Give --flavordb-run and/or --cid.")

    manifest = run_ingestion(cids=args.cid, flavordb_runs=runs)
    quality = manifest["quality"]
    print(
        f"Staged PubChem properties for {quality['found_cids']} of "
        f"{quality['requested_cids']} CIDs as run {manifest['run_id']}."
    )
    if quality["missing_cids"]:
        print(f"Not found in PubChem: {', '.join(map(str, quality['missing_cids']))}")


if __name__ == "__main__":
    main()
