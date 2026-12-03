"""Fetch and stage bounded FooDB food records."""

import argparse
import json
import os
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from dotenv import load_dotenv

from openfoodcl_ai.ingestion._io import (
    sha256_file,
    write_bytes_atomically,
    write_json_atomically,
)

API_URL = "https://foodb.ca/api/v1/foodreport/food"
MAX_FOOD_NAMES_PER_RUN = 5
USER_AGENT = "OpenFoodCL-AI/0.1.0"


class FooDBError(RuntimeError):
    """Raised when a FooDB request or response is unusable."""


def fetch_food_results(
    food_name: str,
    api_key: str,
    page: int = 1,
    timeout_seconds: float = 20,
) -> dict[str, Any]:
    """Fetch one FooDB food page using the API's documented JSON request body."""
    normalized_name = _validate_food_name(food_name)
    if not isinstance(api_key, str) or not api_key.strip():
        raise ValueError("A FooDB API key is required.")
    if not isinstance(page, int) or isinstance(page, bool) or page < 1:
        raise ValueError("Page must be a positive integer.")

    request_body = json.dumps(
        {
            "food_name": normalized_name,
            "api_key": api_key.strip(),
            "page": page,
        }
    ).encode("utf-8")
    request = Request(
        API_URL,
        data=request_body,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
        method="GET",
    )

    try:
        with urlopen(request, timeout=timeout_seconds) as response:
            payload = json.loads(response.read())
    except HTTPError as error:
        raise FooDBError(f"FooDB returned HTTP {error.code}.") from error
    except (URLError, TimeoutError) as error:
        reason = error.reason if isinstance(error, URLError) else error
        raise FooDBError(f"Could not reach FooDB: {reason}") from error
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise FooDBError("FooDB returned invalid JSON.") from error

    _extract_foods(payload)
    return payload


def run_ingestion(
    food_names: Iterable[str],
    api_key: str,
    raw_root: Path = Path("data/raw"),
    staged_root: Path = Path("data/staged"),
) -> dict[str, Any]:
    """Save raw FooDB responses and validated source-shaped food records."""
    selected_names = _validate_food_names(food_names)
    if not isinstance(api_key, str) or not api_key.strip():
        raise ValueError("A FooDB API key is required.")

    fetched_at = datetime.now(timezone.utc)
    run_id = fetched_at.strftime("%Y%m%dT%H%M%S%fZ")
    raw_root.mkdir(parents=True, exist_ok=True)
    staged_run_root = staged_root / "foodb" / run_id
    staged_run_root.mkdir(parents=True, exist_ok=False)
    manifest_path = raw_root / f"foodb_{run_id}.manifest.json"
    manifest: dict[str, Any] = {
        "source": "FooDB",
        "source_registry_id": "foodb",
        "schema_version": 1,
        "api_url": API_URL,
        "food_names": list(selected_names),
        "requested_pages": [1],
        "fetched_at": fetched_at.isoformat(),
        "run_id": run_id,
        "fetch_status": "in_progress",
        "validation_status": "pending",
        "record_count": 0,
        "raw_files": [],
        "staged_files": [],
    }
    write_json_atomically(manifest_path, manifest)

    total_records = 0
    for query_index, food_name in enumerate(selected_names, start=1):
        try:
            payload = fetch_food_results(food_name, api_key, page=1)
            foods = _extract_foods(payload)
        except (FooDBError, TypeError, ValueError) as error:
            write_json_atomically(
                manifest_path,
                {
                    **manifest,
                    "fetch_status": "failed",
                    "failed_food_name": food_name,
                    "error": str(error),
                },
            )
            raise

        raw_path = raw_root / f"foodb_{run_id}_{query_index:02d}.json"
        staged_path = staged_run_root / f"food_{query_index:02d}.json"
        write_json_atomically(raw_path, payload)
        write_json_atomically(
            staged_path,
            {
                "source": "FooDB",
                "food_name_query": food_name,
                "foods": foods,
            },
        )
        total_records += len(foods)
        manifest["raw_files"].append(
            {"path": raw_path.name, "sha256": sha256_file(raw_path)}
        )
        manifest["staged_files"].append(
            {
                "path": str(staged_path.relative_to(staged_root)),
                "sha256": sha256_file(staged_path),
                "record_count": len(foods),
                **_page_coverage(payload, foods),
            }
        )
        manifest["record_count"] = total_records
        write_json_atomically(manifest_path, manifest)

    manifest["fetch_status"] = "passed"
    manifest["validation_status"] = "passed"
    write_json_atomically(manifest_path, manifest)
    write_json_atomically(staged_run_root / "manifest.json", manifest)
    return manifest


def run_json_file_ingestion(
    input_paths: Iterable[str | Path],
    raw_root: Path = Path("data/raw"),
    staged_root: Path = Path("data/staged"),
) -> dict[str, Any]:
    """Validate and stage downloaded FooDB API response JSON files offline."""
    selected_paths = _validate_json_paths(input_paths)
    responses: list[tuple[Path, bytes, dict[str, Any], list[dict[str, Any]]]] = []
    for path in selected_paths:
        raw_bytes = _read_json_bytes(path)
        try:
            payload = json.loads(raw_bytes)
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise FooDBError(f"Invalid JSON in FooDB input file {path.name}.") from error
        foods = _extract_foods(payload)
        responses.append((path, raw_bytes, payload, foods))

    ingested_at = datetime.now(timezone.utc)
    run_id = ingested_at.strftime("%Y%m%dT%H%M%S%fZ")
    raw_run_root = raw_root / "foodb" / run_id
    staged_run_root = staged_root / "foodb" / run_id
    raw_run_root.mkdir(parents=True, exist_ok=False)
    staged_run_root.mkdir(parents=True, exist_ok=False)
    manifest_path = raw_root / f"foodb_json_{run_id}.manifest.json"
    manifest: dict[str, Any] = {
        "source": "FooDB",
        "source_registry_id": "foodb",
        "schema_version": 1,
        "ingestion_method": "manual_api_response_json",
        "source_format": "FooDB API JSON response with status and value fields",
        "ingested_at": ingested_at.isoformat(),
        "run_id": run_id,
        "license_review_status": "unverified_do_not_redistribute",
        "input_file_count": len(responses),
        "record_count": sum(len(foods) for _, _, _, foods in responses),
        "fetch_status": "not_applicable",
        "validation_status": "passed",
        "raw_files": [],
        "staged_files": [],
    }

    for index, (input_path, raw_bytes, payload, foods) in enumerate(
        responses,
        start=1,
    ):
        raw_path = raw_run_root / f"response_{index:02d}.json"
        staged_path = staged_run_root / f"foods_{index:02d}.json"
        write_bytes_atomically(raw_path, raw_bytes)
        write_json_atomically(
            staged_path,
            {
                "source": "FooDB",
                "ingestion_method": "manual_api_response_json",
                "input_file_name": input_path.name,
                "license_review_status": "unverified_do_not_redistribute",
                "use_restriction": (
                    "Review FooDB license and retention terms before use; "
                    "do not redistribute."
                ),
                "foods": foods,
            },
        )
        manifest["raw_files"].append(
            {
                "path": str(raw_path.relative_to(raw_root)),
                "sha256": sha256_file(raw_path),
            }
        )
        manifest["staged_files"].append(
            {
                "path": str(staged_path.relative_to(staged_root)),
                "sha256": sha256_file(staged_path),
                "record_count": len(foods),
                **_page_coverage(payload, foods),
                "response_status": payload["status"],
            }
        )

    write_json_atomically(manifest_path, manifest)
    write_json_atomically(staged_run_root / "manifest.json", manifest)
    return manifest


def _validate_json_paths(input_paths: Iterable[str | Path]) -> tuple[Path, ...]:
    if isinstance(input_paths, (str, bytes, Path)):
        raise TypeError("Input paths must be a sequence of FooDB JSON files.")

    selected: list[Path] = []
    for input_path in input_paths:
        path = Path(input_path).expanduser()
        if path.suffix.casefold() != ".json":
            raise ValueError(f"FooDB input must be a .json file: {path.name}")
        try:
            resolved_path = path.resolve(strict=True)
        except OSError as error:
            raise FooDBError(
                f"Could not resolve FooDB input file {path}: {error}"
            ) from error
        if not resolved_path.is_file():
            raise FooDBError(f"FooDB input is not a file: {path}")
        selected.append(resolved_path)

    if not selected:
        raise ValueError("Provide at least one downloaded FooDB JSON file.")
    if len(set(selected)) != len(selected):
        raise FooDBError("The same FooDB input file was provided more than once.")
    return tuple(selected)


def _read_json_bytes(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError as error:
        raise FooDBError(f"Could not read FooDB input file {path}: {error}") from error


def _page_coverage(payload: dict[str, Any], foods: list[dict[str, Any]]) -> dict[str, Any]:
    """Report the response's total match count and whether page 1 left results out."""
    count = payload.get("count")
    if not isinstance(count, int) or isinstance(count, bool) or count < 0:
        return {"source_count": None, "results_truncated": None}
    return {"source_count": count, "results_truncated": count > len(foods)}


def _validate_food_names(food_names: Iterable[str]) -> tuple[str, ...]:
    if isinstance(food_names, str):
        raise TypeError("Food names must be a sequence, not a string.")
    selected: list[str] = []
    seen: set[str] = set()
    for food_name in food_names:
        normalized = _validate_food_name(food_name)
        if normalized.casefold() not in seen:
            selected.append(normalized)
            seen.add(normalized.casefold())
    if not selected:
        raise ValueError("Provide at least one FooDB food name.")
    if len(selected) > MAX_FOOD_NAMES_PER_RUN:
        raise ValueError(
            f"A run can contain at most {MAX_FOOD_NAMES_PER_RUN} food names."
        )
    return tuple(selected)


def _validate_food_name(food_name: str) -> str:
    if not isinstance(food_name, str):
        raise TypeError("FooDB food names must be strings.")
    normalized = food_name.strip()
    if not normalized:
        raise ValueError("FooDB food names cannot be empty.")
    if len(normalized) > 200:
        raise ValueError("FooDB food names cannot exceed 200 characters.")
    return normalized


def _extract_foods(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict) or not isinstance(payload.get("value"), list):
        raise FooDBError("FooDB response did not contain a value list.")
    if payload.get("status") != 200:
        raise FooDBError("FooDB reported an unsuccessful response status.")

    foods: list[dict[str, Any]] = []
    for food in payload["value"]:
        if (
            not isinstance(food, dict)
            or not isinstance(food.get("food_id"), int)
            or isinstance(food.get("food_id"), bool)
            or food["food_id"] < 1
            or not isinstance(food.get("public_id"), str)
            or not food["public_id"].strip()
            or not isinstance(food.get("food_name"), str)
            or not food["food_name"].strip()
        ):
            raise FooDBError(
                "FooDB returned a food without a valid ID and name."
            )
        foods.append(food)
    return foods


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    ingestion_mode = parser.add_mutually_exclusive_group(required=True)
    ingestion_mode.add_argument(
        "--food-name",
        nargs="+",
        help=f"FooDB food name(s), up to {MAX_FOOD_NAMES_PER_RUN} per run",
    )
    ingestion_mode.add_argument(
        "--input-json",
        nargs="+",
        type=Path,
        help="Downloaded FooDB API response JSON file(s); no API key or network access",
    )
    args = parser.parse_args()
    if args.input_json:
        manifest = run_json_file_ingestion(args.input_json)
        print(
            f"Staged {manifest['record_count']} FooDB food records from "
            f"{manifest['input_file_count']} JSON file(s) as run {manifest['run_id']}."
        )
        return

    load_dotenv()
    api_key = os.environ.get("FOODB_API_KEY")
    if not api_key:
        parser.error("Set the FOODB_API_KEY environment variable before importing.")

    manifest = run_ingestion(args.food_name, api_key)
    print(
        f"Staged {manifest['record_count']} FooDB food records from "
        f"{len(manifest['food_names'])} search query(s) as run {manifest['run_id']}."
    )


if __name__ == "__main__":
    main()
