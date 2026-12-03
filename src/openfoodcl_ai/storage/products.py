"""Read and publish the curated local product dataset."""

import json
from pathlib import Path
from typing import Any

from openfoodcl_ai.models import FoodProduct


class CuratedDataError(ValueError):
    """Raised when the active curated dataset cannot be read safely."""


def load_latest_products(
    curated_root: Path = Path("data/curated"),
) -> tuple[list[FoodProduct], dict[str, Any]]:
    """Load the active product snapshot and its manifest."""
    pointer_path = curated_root / "openfoodfacts_latest.json"
    try:
        pointer = _read_json(pointer_path)
        relative_path = pointer["products_path"]
        if not isinstance(relative_path, str):
            raise TypeError("products_path must be a string")
        products_path = (curated_root / relative_path).resolve()
        if not products_path.is_relative_to(curated_root.resolve()):
            raise ValueError("Products path escapes the curated data directory.")
        products_data = _read_json(products_path)
        manifest_path = products_path.parent / "manifest.json"
        manifest = _read_json(manifest_path)
        records = products_data["products"]
        if not isinstance(records, list):
            raise TypeError("products must be a list")
        products = [FoodProduct.from_record(record) for record in records]
    except FileNotFoundError:
        raise
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
        raise CuratedDataError(f"Curated product data is invalid: {error}") from error

    return products, manifest


def _read_json(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as file:
        value = json.load(file)
    if not isinstance(value, dict):
        raise TypeError(f"{path} must contain a JSON object")
    return value
