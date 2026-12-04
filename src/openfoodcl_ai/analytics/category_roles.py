"""Describe how often each additive role appears in each product category.

This is descriptive analysis of the imported Open Food Facts sample only. The
sample is bounded and limited to NOVA group 4 products from a few categories,
so the shares describe that sample, not the food supply, and say nothing about
health effects or why an additive is used.

A product's additive data is *known* when it has additive tags or an
ingredient list. Open Food Facts derives additive tags from the ingredient
list, so a product with neither is left out of role shares instead of being
counted as additive-free. Shares come with a 95% Wilson interval, because many
category samples are small.
"""

import argparse
import json
import math
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from openfoodcl_ai.models import FoodProduct
from openfoodcl_ai.normalization.additives import FUNCTIONAL_ROLE_LABELS, role_for_tag

ALL_CATEGORIES = "all"
# Evidence levels (SRS FR-033). "complete" means every product in the group
# has known additive data and there are enough of them to describe; it does not
# mean the sample represents the category as a whole.
MIN_PRODUCTS_FOR_DESCRIPTION = 30
MIN_COVERAGE_FOR_COMPLETE = 1.0
MIN_COVERAGE_FOR_PARTIAL = 0.8
Z_95 = 1.959964


@dataclass(frozen=True)
class CategorySummary:
    category: str
    products: int
    with_additive_data: int
    coverage: float | None
    no_tags_found: int
    evidence: str


@dataclass(frozen=True)
class RoleShare:
    category: str
    role: str
    products_with_role: int
    products_with_additive_data: int
    share: float | None
    interval_low: float | None
    interval_high: float | None


@dataclass(frozen=True)
class TagCount:
    tag: str
    role: str | None
    products: int
    share: float | None


@dataclass(frozen=True)
class CategoryRoleReport:
    categories: list[CategorySummary]
    role_shares: list[RoleShare]
    top_tags_by_role: dict[str, list[TagCount]]
    top_tags_outside_roles: list[TagCount]
    roles_per_product: dict[int, int]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def share(self, category: str, role: str) -> RoleShare:
        return next(
            entry
            for entry in self.role_shares
            if entry.category == category and entry.role == role
        )


def has_additive_data(product: FoodProduct) -> bool:
    """Whether the product's additive content is known, even if it has none."""
    return bool(product.additives_tags) or product.ingredients_text is not None


def analyze(
    products: Sequence[FoodProduct],
    categories: Iterable[str] = (),
    tag_limit: int = 10,
) -> CategoryRoleReport:
    """Summarize additive roles by category.

    ``categories`` sets the order of the category rows; categories found on
    products but not listed follow in alphabetical order. The ``all`` row
    counts each product once, however many categories it matched.
    """
    groups = _group_by_category(products, categories)
    known = [product for product in products if has_additive_data(product)]

    summaries = [_summarize(category, members) for category, members in groups.items()]
    shares = [
        _role_share(category, role, members)
        for category, members in groups.items()
        for role in FUNCTIONAL_ROLE_LABELS
    ]
    tag_products = Counter(tag for product in known for tag in set(product.additives_tags))
    tags = [
        TagCount(tag, role_for_tag(tag), count, _ratio(count, len(known)))
        for tag, count in sorted(tag_products.items(), key=lambda item: (-item[1], item[0]))
    ]
    top_tags_by_role = {
        role: [tag for tag in tags if tag.role == role][:tag_limit]
        for role in FUNCTIONAL_ROLE_LABELS
    }
    roles_per_product = Counter(
        sum(1 for count in product.functional_role_counts.values() if count > 0)
        for product in known
    )
    return CategoryRoleReport(
        categories=summaries,
        role_shares=shares,
        top_tags_by_role=top_tags_by_role,
        top_tags_outside_roles=[tag for tag in tags if tag.role is None][:tag_limit],
        roles_per_product={
            roles: roles_per_product.get(roles, 0)
            for roles in range(len(FUNCTIONAL_ROLE_LABELS) + 1)
        },
    )


def wilson_interval(successes: int, trials: int, z: float = Z_95) -> tuple[float, float] | None:
    """Return the Wilson score interval for a proportion, or None without trials."""
    if trials <= 0:
        return None
    proportion = successes / trials
    denominator = 1 + z * z / trials
    centre = (proportion + z * z / (2 * trials)) / denominator
    margin = (
        z * math.sqrt(proportion * (1 - proportion) / trials + z * z / (4 * trials * trials))
    ) / denominator
    return max(0.0, centre - margin), min(1.0, centre + margin)


def evidence_level(products: int, with_additive_data: int) -> str:
    """Grade a group as ``complete``, ``partial`` or ``limited`` evidence."""
    if with_additive_data < MIN_PRODUCTS_FOR_DESCRIPTION:
        return "limited"
    coverage = with_additive_data / products
    if coverage >= MIN_COVERAGE_FOR_COMPLETE:
        return "complete"
    if coverage >= MIN_COVERAGE_FOR_PARTIAL:
        return "partial"
    return "limited"


def format_report(report: CategoryRoleReport) -> str:
    """Render the report as plain-text tables."""
    roles = list(FUNCTIONAL_ROLE_LABELS)
    lines = [
        "Additive roles by category: share of products with known additive data, 95% interval",
        "Descriptive only: this sample is not representative and shows no health effects.",
        "",
        f"{'Category':<34}{'Products':>9}{'Known':>7}  Evidence",
    ]
    for summary in report.categories:
        lines.append(
            f"{summary.category:<34}{summary.products:>9}{summary.with_additive_data:>7}"
            f"  {summary.evidence}"
        )
    for summary in report.categories:
        lines += ["", f"{summary.category}:"]
        for role in roles:
            share = report.share(summary.category, role)
            lines.append(f"  {FUNCTIONAL_ROLE_LABELS[role]:<48}{format_share(share)}")
    lines += ["", "Most common additive tags by role (products):"]
    for role, tags in report.top_tags_by_role.items():
        listed = ", ".join(f"{tag.tag} ({tag.products})" for tag in tags) or "none"
        lines.append(f"  {FUNCTIONAL_ROLE_LABELS[role]}: {listed}")
    outside = ", ".join(f"{tag.tag} ({tag.products})" for tag in report.top_tags_outside_roles)
    lines.append(f"  Outside the six roles: {outside or 'none'}")
    distribution = ", ".join(
        f"{roles}: {count}" for roles, count in report.roles_per_product.items()
    )
    lines += ["", f"Products by number of roles present: {distribution}"]
    return "\n".join(lines)


def format_share(share: RoleShare) -> str:
    """Format a share as ``42% (35%-49%), 21 of 50`` or ``no data``."""
    if share.share is None:
        return "no data"
    return (
        f"{share.share:.0%} ({share.interval_low:.0%}-{share.interval_high:.0%}), "
        f"{share.products_with_role} of {share.products_with_additive_data}"
    )


def _group_by_category(
    products: Sequence[FoodProduct], categories: Iterable[str]
) -> dict[str, list[FoodProduct]]:
    found = {category for product in products for category in product.target_categories}
    ordered = list(dict.fromkeys(categories))
    ordered += sorted(found - set(ordered))
    groups: dict[str, list[FoodProduct]] = {ALL_CATEGORIES: list(products)}
    for category in ordered:
        groups[category] = [
            product for product in products if category in product.target_categories
        ]
    return groups


def _summarize(category: str, members: list[FoodProduct]) -> CategorySummary:
    known = [product for product in members if has_additive_data(product)]
    return CategorySummary(
        category=category,
        products=len(members),
        with_additive_data=len(known),
        coverage=_ratio(len(known), len(members)),
        no_tags_found=sum(1 for product in known if not product.additives_tags),
        evidence=evidence_level(len(members), len(known)),
    )


def _role_share(category: str, role: str, members: list[FoodProduct]) -> RoleShare:
    known = [product for product in members if has_additive_data(product)]
    with_role = sum(1 for product in known if product.functional_role_counts.get(role, 0) > 0)
    interval = wilson_interval(with_role, len(known))
    return RoleShare(
        category=category,
        role=role,
        products_with_role=with_role,
        products_with_additive_data=len(known),
        share=_ratio(with_role, len(known)),
        interval_low=round(interval[0], 4) if interval else None,
        interval_high=round(interval[1], 4) if interval else None,
    )


def _ratio(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def main() -> None:
    from openfoodcl_ai.ingestion.open_food_facts import DEFAULT_CATEGORIES
    from openfoodcl_ai.storage.products import CuratedDataError, load_latest_products

    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--curated-root", type=Path, default=Path("data/curated"))
    parser.add_argument("--output", type=Path, help="also write the report as JSON here")
    args = parser.parse_args()
    try:
        products, manifest = load_latest_products(args.curated_root)
    except FileNotFoundError as error:
        raise SystemExit(
            "No Open Food Facts snapshot found. Import one first: "
            "python -m openfoodcl_ai.ingestion.open_food_facts"
        ) from error
    except CuratedDataError as error:
        raise SystemExit(str(error)) from error

    report = analyze(products, DEFAULT_CATEGORIES)
    print(f"Open Food Facts snapshot {manifest.get('run_id', 'unknown')}")
    print(format_report(report))
    if args.output:
        payload = {"snapshot": manifest.get("run_id"), **report.to_dict()}
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        print(f"\nWrote {args.output}")


if __name__ == "__main__":
    main()
