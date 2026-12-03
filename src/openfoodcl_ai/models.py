"""Shared data models used by ingestion, storage, and the application."""

import math
from dataclasses import asdict, dataclass, field
from typing import Any, Literal

SodiumStatus = Literal["available", "missing", "invalid"]


@dataclass(frozen=True)
class FoodProduct:
    product_code: str
    product_name: str
    brands: str | None
    categories_tags: tuple[str, ...]
    ingredients_text: str | None
    sodium_mg_per_100g: float | None
    sodium_status: SodiumStatus
    additives_tags: tuple[str, ...]
    nova_group: int | None
    quantity: str | None
    source_url: str
    target_categories: tuple[str, ...] = ()
    functional_role_counts: dict[str, int] = field(default_factory=dict)

    def to_record(self) -> dict[str, Any]:
        """Return a JSON-serializable representation."""
        return asdict(self)

    @classmethod
    def from_record(cls, record: dict[str, Any]) -> "FoodProduct":
        """Build a product from a curated JSON record."""
        sodium_amount = _optional_float(record.get("sodium_mg_per_100g"))
        sodium_status = _sodium_status(record.get("sodium_status"))
        if (sodium_status == "available") != (sodium_amount is not None):
            raise ValueError("Sodium amount and sodium status are inconsistent.")
        functional_role_counts = record.get("functional_role_counts")
        if not isinstance(functional_role_counts, dict) or not all(
            isinstance(key, str)
            and isinstance(value, int)
            and not isinstance(value, bool)
            and value >= 0
            for key, value in functional_role_counts.items()
        ):
            raise ValueError("Functional role counts must be non-negative integers.")
        return cls(
            product_code=str(record["product_code"]),
            product_name=str(record["product_name"]),
            brands=_optional_text(record.get("brands")),
            categories_tags=_string_tuple(record.get("categories_tags")),
            ingredients_text=_optional_text(record.get("ingredients_text")),
            sodium_mg_per_100g=sodium_amount,
            sodium_status=sodium_status,
            additives_tags=_string_tuple(record.get("additives_tags")),
            nova_group=_optional_int(record.get("nova_group")),
            quantity=_optional_text(record.get("quantity")),
            source_url=str(record["source_url"]),
            target_categories=_string_tuple(record.get("target_categories")),
            functional_role_counts=functional_role_counts,
        )


def _optional_text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = " ".join(value.split())
    return normalized or None


def _string_tuple(value: Any) -> tuple[str, ...]:
    if not isinstance(value, (list, tuple)):
        return ()
    return tuple(item.strip() for item in value if isinstance(item, str) and item.strip())


def _optional_float(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool):
        raise TypeError("Sodium amount cannot be a boolean.")
    try:
        converted = float(value)
    except (TypeError, ValueError):
        raise ValueError("Sodium amount must be numeric.") from None
    if not math.isfinite(converted) or converted < 0:
        raise ValueError("Sodium amount must be finite and non-negative.")
    return converted


def _sodium_status(value: Any) -> SodiumStatus:
    if value == "available":
        return "available"
    if value == "missing":
        return "missing"
    if value == "invalid":
        return "invalid"
    raise ValueError(f"Unknown sodium data status: {value!r}")


def _optional_int(value: Any) -> int | None:
    if value is None:
        return None
    try:
        converted = int(value)
    except (TypeError, ValueError):
        return None
    return converted
