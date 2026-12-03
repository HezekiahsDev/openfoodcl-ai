"""Normalization for product records returned by food data sources."""

import math
from dataclasses import dataclass
from typing import Any

from openfoodcl_ai.models import FoodProduct, SodiumStatus
from openfoodcl_ai.normalization.additives import classify_additive_tags


@dataclass(frozen=True)
class ProductIssue:
    record_index: int
    reason: str
    category: str | None = None


def normalize_openfoodfacts_products(
    payload: dict[str, Any],
    target_category: str | None = None,
) -> tuple[list[FoodProduct], list[ProductIssue]]:
    """Normalize Open Food Facts search results, retaining missing values as None."""
    records = payload.get("products")
    if not isinstance(records, list):
        raise TypeError("Open Food Facts response must contain a products list.")

    products: list[FoodProduct] = []
    issues: list[ProductIssue] = []

    for index, record in enumerate(records):
        if not isinstance(record, dict):
            issues.append(ProductIssue(index, "Product record is not an object.", target_category))
            continue

        product_code = _text(record.get("code"))
        product_name = _text(record.get("product_name"))
        if not product_code or not product_name:
            issues.append(
                ProductIssue(index, "Product is missing its code or name.", target_category)
            )
            continue

        additives_tags = _string_tuple(record.get("additives_tags"))
        sodium_mg, sodium_status = _parse_sodium(record.get("nutriments"))

        products.append(
            FoodProduct(
                product_code=product_code,
                product_name=product_name,
                brands=_text(record.get("brands")),
                categories_tags=_string_tuple(record.get("categories_tags")),
                ingredients_text=_text(record.get("ingredients_text")),
                sodium_mg_per_100g=sodium_mg,
                sodium_status=sodium_status,
                additives_tags=additives_tags,
                nova_group=_nova_group(record.get("nova_group")),
                quantity=_text(record.get("quantity")),
                source_url=f"https://world.openfoodfacts.org/product/{product_code}",
                target_categories=(target_category,) if target_category else (),
                functional_role_counts=classify_additive_tags(additives_tags),
            )
        )

    return products, issues


def _text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = " ".join(value.split())
    return normalized or None


def _string_tuple(value: Any) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(item.strip() for item in value if isinstance(item, str) and item.strip())


def _non_negative_number(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    try:
        converted = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(converted) or converted < 0:
        return None
    return converted


def _parse_sodium(nutriments: Any) -> tuple[float | None, SodiumStatus]:
    if nutriments is None:
        return None, "missing"
    if not isinstance(nutriments, dict):
        return None, "invalid"
    if "sodium_100g" not in nutriments or nutriments["sodium_100g"] is None:
        return None, "missing"

    sodium_grams = _non_negative_number(nutriments["sodium_100g"])
    if sodium_grams is None:
        return None, "invalid"
    # Open Food Facts reports sodium_100g in grams per 100 g.
    return sodium_grams * 1000, "available"


def _nova_group(value: Any) -> int | None:
    if value is None:
        return None
    try:
        converted = int(value)
    except (TypeError, ValueError):
        return None
    return converted if 1 <= converted <= 4 else None
