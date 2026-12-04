"""Turn the category and additive-role report into rows for display tables."""

from typing import Any

from openfoodcl_ai.analytics.category_roles import (
    ALL_CATEGORIES,
    CategoryRoleReport,
    format_share,
)
from openfoodcl_ai.normalization.additives import FUNCTIONAL_ROLE_LABELS

EVIDENCE_LABELS = {
    "complete": "Complete",
    "partial": "Partial: some products lack additive data",
    "limited": "Limited: too few products to describe",
}


def category_label(category: str) -> str:
    """Show a category slug as words, with the combined row named plainly."""
    if category == ALL_CATEGORIES:
        return "All categories (each product once)"
    return category.replace("-", " ").capitalize()


def evidence_rows(report: CategoryRoleReport) -> list[dict[str, Any]]:
    """One row per category: sample size, additive data coverage and evidence."""
    return [
        {
            "Category": category_label(summary.category),
            "Products": summary.products,
            "With additive data": summary.with_additive_data,
            "No additive tags found": summary.no_tags_found,
            "Evidence": EVIDENCE_LABELS[summary.evidence],
        }
        for summary in report.categories
    ]


def role_share_rows(report: CategoryRoleReport) -> list[dict[str, Any]]:
    """One row per category, one column per role: share, interval and counts."""
    return [
        {
            "Category": category_label(summary.category),
            **{
                label: format_share(report.share(summary.category, role))
                for role, label in FUNCTIONAL_ROLE_LABELS.items()
            },
        }
        for summary in report.categories
    ]


def top_tag_rows(report: CategoryRoleReport) -> list[dict[str, Any]]:
    """The most common additive tags in each role, and outside the six roles."""
    rows = [
        {"Role": FUNCTIONAL_ROLE_LABELS[role], "Tag": tag.tag, "Products": tag.products}
        for role, tags in report.top_tags_by_role.items()
        for tag in tags
    ]
    rows += [
        {"Role": "Outside the six roles", "Tag": tag.tag, "Products": tag.products}
        for tag in report.top_tags_outside_roles
    ]
    return rows
