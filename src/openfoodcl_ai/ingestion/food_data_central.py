"""Fetch and stage bounded USDA FoodData Central ingredient searches."""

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

from openfoodcl_ai.ingestion._io import sha256_file, write_json_atomically

API_URL = "https://api.nal.usda.gov/fdc/v1/foods/search"
DATA_TYPES = ("Foundation", "SR Legacy")
MAX_PAGE_SIZE = 100
MAX_QUERIES_PER_RUN = 5
USER_AGENT = "OpenFoodCL-AI/0.1.0"


class FoodDataCentralError(RuntimeError):
    """Raised when a FoodData Central request or response is unusable."""


def fetch_search_results(
    query: str,
    api_key: str,
    page_size: int = 20,
    timeout_seconds: float = 20,
) -> dict[str, Any] | list[Any]:
    """Fetch one bounded search page, filtering to ingredient reference datasets."""
    normalized_query = _validate_query(query)
    if not isinstance(api_key, str) or not api_key.strip():
        raise ValueError("A USDA FoodData Central API key is required.")
    if (
        not isinstance(page_size, int)
        or isinstance(page_size, bool)
        or not 1 <= page_size <= MAX_PAGE_SIZE
    ):
        raise ValueError(f"Page size must be between 1 and {MAX_PAGE_SIZE}.")
    request_body = json.dumps(
        {
            "query": normalized_query,
            "dataType": list(DATA_TYPES),
            "pageSize": page_size,
        }
    ).encode("utf-8")
    # The documented X-Api-Key header keeps the key out of URLs, proxy logs and tracebacks.
    request = Request(
        API_URL,
        data=request_body,
        headers={
            "X-Api-Key": api_key.strip(),
            "User-Agent": USER_AGENT,
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with urlopen(request, timeout=timeout_seconds) as response:
            payload = json.loads(response.read())
    except HTTPError as error:
        message = (
            "USDA FoodData Central rate limit exceeded."
            if error.code == 429
            else f"USDA FoodData Central returned HTTP {error.code}."
        )
        raise FoodDataCentralError(message) from error
    except (URLError, TimeoutError) as error:
        raise FoodDataCentralError(
            f"Could not reach USDA FoodData Central: {error.reason if isinstance(error, URLError) else error}"
        ) from error
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise FoodDataCentralError(
            "USDA FoodData Central returned invalid JSON."
        ) from error

    _extract_foods(payload)
    return payload


def run_ingestion(
    queries: Iterable[str],
    api_key: str,
    page_size: int = 20,
    raw_root: Path = Path("data/raw"),
    staged_root: Path = Path("data/staged"),
) -> dict[str, Any]:
    """Save raw search responses and validated source-shaped food records."""
    selected_queries = _validate_queries(queries)
    if not isinstance(api_key, str) or not api_key.strip():
        raise ValueError("A USDA FoodData Central API key is required.")
    if (
        not isinstance(page_size, int)
        or isinstance(page_size, bool)
        or not 1 <= page_size <= MAX_PAGE_SIZE
    ):
        raise ValueError(f"Page size must be between 1 and {MAX_PAGE_SIZE}.")

    fetched_at = datetime.now(timezone.utc)
    run_id = fetched_at.strftime("%Y%m%dT%H%M%S%fZ")
    raw_root.mkdir(parents=True, exist_ok=True)
    staged_run_root = staged_root / "food_data_central" / run_id
    staged_run_root.mkdir(parents=True, exist_ok=False)
    manifest_path = raw_root / f"food_data_central_{run_id}.manifest.json"
    manifest: dict[str, Any] = {
        "source": "USDA FoodData Central",
        "source_registry_id": "usda_food_data_central",
        "schema_version": 1,
        "api_url": API_URL,
        "data_types": list(DATA_TYPES),
        "queries": list(selected_queries),
        "requested_page_size": page_size,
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
    for query_index, query in enumerate(selected_queries, start=1):
        try:
            payload = fetch_search_results(query, api_key, page_size=page_size)
            foods = _extract_foods(payload)
        except (FoodDataCentralError, TypeError, ValueError) as error:
            write_json_atomically(
                manifest_path,
                {
                    **manifest,
                    "fetch_status": "failed",
                    "failed_query": query,
                    "error": str(error),
                },
            )
            raise

        raw_path = raw_root / f"food_data_central_{run_id}_{query_index:02d}.json"
        staged_path = staged_run_root / f"query_{query_index:02d}.json"
        write_json_atomically(raw_path, payload)
        write_json_atomically(
            staged_path,
            {
                "source": "USDA FoodData Central",
                "query": query,
                "data_types": list(DATA_TYPES),
                "foods": foods,
            },
        )
        total_records += len(foods)
        total_hits = _total_hits(payload)
        manifest["raw_files"].append(
            {"path": raw_path.name, "sha256": sha256_file(raw_path)}
        )
        manifest["staged_files"].append(
            {
                "path": str(staged_path.relative_to(staged_root)),
                "sha256": sha256_file(staged_path),
                "record_count": len(foods),
                "total_hits": total_hits,
                "results_truncated": (
                    None if total_hits is None else total_hits > len(foods)
                ),
            }
        )
        manifest["record_count"] = total_records
        write_json_atomically(manifest_path, manifest)

    manifest["fetch_status"] = "passed"
    manifest["validation_status"] = "passed"
    write_json_atomically(manifest_path, manifest)
    write_json_atomically(staged_run_root / "manifest.json", manifest)
    return manifest


def _validate_queries(queries: Iterable[str]) -> tuple[str, ...]:
    if isinstance(queries, str):
        raise TypeError("Queries must be a sequence of search terms, not a string.")
    selected: list[str] = []
    seen: set[str] = set()
    for query in queries:
        normalized = _validate_query(query)
        if normalized.casefold() not in seen:
            selected.append(normalized)
            seen.add(normalized.casefold())
    if not selected:
        raise ValueError("Provide at least one search query.")
    if len(selected) > MAX_QUERIES_PER_RUN:
        raise ValueError(f"A run can contain at most {MAX_QUERIES_PER_RUN} queries.")
    return tuple(selected)


def _validate_query(query: str) -> str:
    if not isinstance(query, str):
        raise TypeError("Search queries must be strings.")
    normalized = query.strip()
    if not normalized:
        raise ValueError("Search queries cannot be empty.")
    if len(normalized) > 200:
        raise ValueError("Search queries cannot exceed 200 characters.")
    return normalized


def _total_hits(payload: Any) -> int | None:
    """Return the source's reported match count, or None when it is not reported."""
    results = payload if isinstance(payload, list) else [payload]
    hits = [result.get("totalHits") for result in results if isinstance(result, dict)]
    if not hits or any(
        not isinstance(hit, int) or isinstance(hit, bool) or hit < 0 for hit in hits
    ):
        return None
    return sum(hits)


def _extract_foods(payload: Any) -> list[dict[str, Any]]:
    if payload == []:
        return []
    search_results = payload if isinstance(payload, list) else [payload]
    if not search_results or any(
        not isinstance(result, dict) or not isinstance(result.get("foods"), list)
        for result in search_results
    ):
        raise FoodDataCentralError(
            "USDA FoodData Central response did not contain a foods list."
        )

    foods: list[dict[str, Any]] = []
    for result in search_results:
        for food in result["foods"]:
            if (
                not isinstance(food, dict)
                or not isinstance(food.get("fdcId"), int)
                or isinstance(food.get("fdcId"), bool)
                or food["fdcId"] < 1
                or not isinstance(food.get("description"), str)
                or not food["description"].strip()
            ):
                raise FoodDataCentralError(
                    "USDA FoodData Central returned a food without a valid ID and description."
                )
            nutrients = food.get("foodNutrients", [])
            if not isinstance(nutrients, list) or any(
                not isinstance(nutrient, dict) for nutrient in nutrients
            ):
                raise FoodDataCentralError(
                    "USDA FoodData Central returned an invalid foodNutrients field."
                )
            foods.append(food)
    return foods


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--query",
        nargs="+",
        required=True,
        help=f"Ingredient search term(s), up to {MAX_QUERIES_PER_RUN} per run",
    )
    parser.add_argument(
        "--page-size",
        type=int,
        default=20,
        help=f"Maximum foods per query (1-{MAX_PAGE_SIZE}; default: 20)",
    )
    args = parser.parse_args()
    load_dotenv()
    api_key = os.environ.get("FDC_API_KEY")
    if not api_key:
        parser.error("Set the FDC_API_KEY environment variable before importing.")

    manifest = run_ingestion(args.query, api_key, page_size=args.page_size)
    print(
        f"Staged {manifest['record_count']} FoodData Central records from "
        f"{len(manifest['queries'])} search query(s) as run {manifest['run_id']}."
    )


if __name__ == "__main__":
    main()
