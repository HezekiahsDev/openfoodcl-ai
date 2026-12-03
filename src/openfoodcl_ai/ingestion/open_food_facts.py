"""Fetch, classify, and curate bounded Open Food Facts product samples."""

import argparse
import hashlib
import json
import math
import time
from collections.abc import Callable, Iterable
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from openfoodcl_ai.models import FoodProduct
from openfoodcl_ai.normalization.additives import FUNCTIONAL_ROLE_LABELS
from openfoodcl_ai.normalization.products import normalize_openfoodfacts_products

API_URL = "https://world.openfoodfacts.org/api/v2/search"
DEFAULT_CATEGORIES = (
    "seasonings",
    "sauces",
    "beverages",
    "snacks",
    "desserts",
    "plant-based-foods-and-beverages",
)
REQUESTED_FIELDS = (
    "code,product_name,brands,categories_tags,ingredients_text,nutriments,"
    "additives_tags,nova_group,quantity"
)
USER_AGENT = "OpenFoodCL-AI/0.1.0"
MIN_SEARCH_INTERVAL_SECONDS = 6.1


class OpenFoodFactsError(RuntimeError):
    """Raised when an Open Food Facts request or response is unusable."""


def fetch_category_results(
    category: str,
    limit: int = 20,
    page: int = 1,
    timeout_seconds: float = 20,
) -> dict[str, Any]:
    """Fetch one bounded category query from the documented v2 search endpoint."""
    if category not in DEFAULT_CATEGORIES:
        raise ValueError(f"Unsupported Open Food Facts category: {category!r}")
    if not 1 <= limit <= 100:
        raise ValueError("Limit must be between 1 and 100 products.")
    if page < 1:
        raise ValueError("Page must be a positive integer.")

    parameters = urlencode(
        {
            "categories_tags_en": category,
            "page": page,
            "page_size": limit,
            "fields": REQUESTED_FIELDS,
        }
    )
    request = Request(
        f"{API_URL}?{parameters}",
        headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
    )

    try:
        with urlopen(request, timeout=timeout_seconds) as response:
            payload = json.loads(response.read())
    except HTTPError as error:
        raise OpenFoodFactsError(
            f"Open Food Facts returned HTTP {error.code} for category {category!r}."
        ) from error
    except (URLError, TimeoutError) as error:
        raise OpenFoodFactsError(
            f"Could not reach Open Food Facts for category {category!r}: {error}"
        ) from error
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise OpenFoodFactsError(
            f"Open Food Facts returned invalid JSON for category {category!r}."
        ) from error

    if not isinstance(payload, dict) or not isinstance(payload.get("products"), list):
        raise OpenFoodFactsError(
            f"Open Food Facts response for category {category!r} "
            "did not contain a products list."
        )
    return payload


def run_ingestion(
    categories: Iterable[str] = DEFAULT_CATEGORIES,
    limit_per_category: int = 20,
    raw_root: Path = Path("data/raw"),
    curated_root: Path = Path("data/curated"),
) -> dict[str, Any]:
    """Fetch several categories and atomically publish a deduplicated NOVA 4 sample."""
    selected_categories = _validate_categories(categories)
    if not 1 <= limit_per_category <= 100:
        raise ValueError("Limit per category must be between 1 and 100.")
    fetched_at = datetime.now(timezone.utc)
    run_id = fetched_at.strftime("%Y%m%dT%H%M%S%fZ")
    raw_root.mkdir(parents=True, exist_ok=True)
    raw_manifest_path = raw_root / f"openfoodfacts_{run_id}.manifest.json"
    manifest: dict[str, Any] = {
        "source": "Open Food Facts",
        "source_registry_id": "openfoodfacts",
        "schema_version": 1,
        "api_url": API_URL,
        "categories": list(selected_categories),
        "requested_limit_per_category": limit_per_category,
        "fetched_at": fetched_at.isoformat(),
        "run_id": run_id,
        "category_product_counts": {},
        "completed_categories": [],
        "raw_files": [],
        "validation_status": "pending",
        "fetch_status": "in_progress",
    }
    _write_json_atomically(raw_manifest_path, manifest)

    fetched: list[tuple[str, dict[str, Any]]] = []
    for category in selected_categories:
        _reserve_search_slot(raw_root / "openfoodfacts_search_rate_limit.json")
        try:
            payload = fetch_category_results(category, limit_per_category)
        except OpenFoodFactsError as error:
            _write_json_atomically(
                raw_manifest_path,
                {
                    **manifest,
                    "fetch_status": "failed",
                    "failed_category": category,
                    "error": str(error),
                },
            )
            raise

        raw_path = raw_root / f"openfoodfacts_{run_id}_{category}.json"
        _write_json_atomically(raw_path, payload)
        fetched.append((category, payload))
        manifest["category_product_counts"][category] = len(payload["products"])
        manifest["completed_categories"].append(category)
        manifest["raw_files"].append(
            {"path": raw_path.name, "sha256": _sha256_file(raw_path)}
        )
        _write_json_atomically(raw_manifest_path, manifest)

    manifest["source_product_count"] = sum(
        len(payload["products"]) for _, payload in fetched
    )
    manifest["fetch_status"] = "passed"

    products_by_code: dict[str, FoodProduct] = {}
    issues: list[dict[str, Any]] = []
    nova_excluded_count = 0
    nova_missing_count = 0
    try:
        for category, payload in fetched:
            products, product_issues = normalize_openfoodfacts_products(
                payload,
                target_category=category,
            )
            issues.extend(
                {
                    "category": issue.category,
                    "record_index": issue.record_index,
                    "reason": issue.reason,
                }
                for issue in product_issues
            )
            for product in products:
                if product.nova_group is None:
                    nova_missing_count += 1
                    continue
                if product.nova_group != 4:
                    nova_excluded_count += 1
                    continue
                existing = products_by_code.get(product.product_code)
                if existing is None:
                    products_by_code[product.product_code] = product
                    continue
                matched_categories = tuple(
                    sorted(set(existing.target_categories + product.target_categories))
                )
                products_by_code[product.product_code] = replace(
                    existing,
                    target_categories=matched_categories,
                )
    except (TypeError, ValueError) as error:
        _write_json_atomically(
            raw_manifest_path,
            {
                **manifest,
                "validation_status": "failed",
                "fetch_status": "passed",
                "error": str(error),
            },
        )
        raise

    products = list(products_by_code.values())
    if not products:
        message = "No usable NOVA group 4 products; the active dataset was not changed."
        _write_json_atomically(
            raw_manifest_path,
            {
                **manifest,
                "validation_status": "failed",
                "nova_excluded_record_count": nova_excluded_count,
                "nova_missing_record_count": nova_missing_count,
                "error": message,
            },
        )
        raise OpenFoodFactsError(message)

    role_counts = {
        role: sum(product.functional_role_counts.get(role, 0) for product in products)
        for role in FUNCTIONAL_ROLE_LABELS
    }
    manifest.update(
        {
            "validation_status": "passed",
            "curated_product_count": len(products),
            "nova_excluded_record_count": nova_excluded_count,
            "nova_missing_record_count": nova_missing_count,
            "skipped_product_count": len(issues),
            "sodium_available_count": sum(
                product.sodium_status == "available" for product in products
            ),
            "sodium_missing_count": sum(
                product.sodium_status == "missing" for product in products
            ),
            "sodium_invalid_count": sum(
                product.sodium_status == "invalid" for product in products
            ),
            "functional_role_counts": role_counts,
            "classification_basis": (
                "Coarse E-number range proxy; not proof of synthetic origin, "
                "toxicity, safety, or exact technological function."
            ),
            "issues": issues,
        }
    )
    _write_json_atomically(raw_manifest_path, manifest)

    dataset_root = curated_root / "openfoodfacts" / run_id
    dataset_root.mkdir(parents=True, exist_ok=False)
    products_path = dataset_root / "products.json"
    manifest_path = dataset_root / "manifest.json"
    _write_json_atomically(
        products_path,
        {"products": [product.to_record() for product in products]},
    )
    _write_json_atomically(manifest_path, manifest)
    _write_json_atomically(
        curated_root / "openfoodfacts_latest.json",
        {
            "run_id": run_id,
            "products_path": str(products_path.relative_to(curated_root)),
        },
    )
    return manifest


def _validate_categories(categories: Iterable[str]) -> tuple[str, ...]:
    if isinstance(categories, str):
        raise TypeError("Categories must be a sequence of category tags, not a string.")
    selected = tuple(dict.fromkeys(categories))
    if not selected:
        raise ValueError("Select at least one product category.")
    unsupported = set(selected) - set(DEFAULT_CATEGORIES)
    if unsupported:
        raise ValueError(f"Unsupported product categories: {', '.join(sorted(unsupported))}")
    return selected


def _write_json_atomically(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(f"{path.suffix}.tmp")
    with temporary_path.open("w", encoding="utf-8") as file:
        json.dump(payload, file, ensure_ascii=False, indent=2)
        file.write("\n")
    temporary_path.replace(path)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _reserve_search_slot(
    state_path: Path,
    clock: Callable[[], float] | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> None:
    """Persistently limit this client to nine search calls per rolling minute."""
    get_time = clock or time.time
    sleep = sleeper or time.sleep
    try:
        state = json.loads(state_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        timestamps: list[float] = []
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as error:
        raise OpenFoodFactsError(f"Could not read the API rate-limit state: {error}") from error
    else:
        values = state.get("request_timestamps") if isinstance(state, dict) else None
        if not isinstance(values, list) or any(
            not isinstance(value, (int, float))
            or isinstance(value, bool)
            or not math.isfinite(value)
            for value in values
        ):
            raise OpenFoodFactsError("The API rate-limit state file is invalid.")
        timestamps = [float(value) for value in values]

    while True:
        current_time = get_time()
        recent = sorted(
            timestamp
            for timestamp in timestamps
            if 0 <= current_time - timestamp < 60
        )
        spacing_delay = (
            max(0, max(timestamps) + MIN_SEARCH_INTERVAL_SECONDS - current_time)
            if timestamps
            else 0
        )
        window_delay = (
            max(0, recent[0] + 60.1 - current_time)
            if len(recent) >= 9
            else 0
        )
        delay = max(spacing_delay, window_delay)
        if delay <= 0:
            break
        sleep(delay)

    timestamps = [
        timestamp for timestamp in timestamps if current_time - timestamp < 60
    ]
    timestamps.append(current_time)
    try:
        _write_json_atomically(state_path, {"request_timestamps": timestamps})
    except OSError as error:
        raise OpenFoodFactsError(f"Could not write the API rate-limit state: {error}") from error


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--categories",
        nargs="+",
        choices=DEFAULT_CATEGORIES,
        default=list(DEFAULT_CATEGORIES),
        help="Product categories to fetch (default: all configured categories)",
    )
    parser.add_argument(
        "--limit-per-category",
        type=int,
        default=20,
        help="Maximum products per category (1-100; default: 20)",
    )
    args = parser.parse_args()
    manifest = run_ingestion(args.categories, args.limit_per_category)
    print(
        f"Published {manifest['curated_product_count']} unique NOVA group 4 products "
        f"from {len(manifest['completed_categories'])} categories "
        f"as dataset {manifest['run_id']}."
    )


if __name__ == "__main__":
    main()
