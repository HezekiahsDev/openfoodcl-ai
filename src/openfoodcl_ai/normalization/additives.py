"""Coarse additive-role grouping from Open Food Facts E-number tags."""

import re
from collections.abc import Iterable

FUNCTIONAL_ROLE_LABELS = {
    "colorants": "Colorants (E100-E199)",
    "preservatives": "Preservatives (E200-E299)",
    "antioxidants_acidity_regulators": "Antioxidants/acidity regulators (E300-E399)",
    "emulsifiers_thickeners": "Emulsifiers/thickeners (E400-E499)",
    "flavor_enhancers": "Flavor enhancers (E600-E699)",
    "intense_sweeteners": "Intense sweeteners (E950-E969)",
}

# Open Food Facts tags can carry letter and roman-numeral suffixes, e.g. e341iii
# or e160aiv. Four-digit codes (e1422) stay unmatched: outside the role ranges.
_E_NUMBER_PATTERN = re.compile(r"(?:^|[^a-z0-9])e(\d{3})[a-z]{0,4}(?:$|[^a-z0-9])")


def classify_additive_tags(tags: Iterable[str]) -> dict[str, int]:
    """Count coarse E-number ranges without inferring synthetic origin or safety."""
    counts = dict.fromkeys(FUNCTIONAL_ROLE_LABELS, 0)
    for tag in set(tags):
        role = role_for_tag(tag)
        if role is not None:
            counts[role] += 1
    return counts


def role_for_tag(tag: str) -> str | None:
    """Return the role range an additive tag's E-number falls in, if any."""
    match = _E_NUMBER_PATTERN.search(tag.lower())
    if match is None:
        return None
    return _role_for_e_number(int(match.group(1)))


def _role_for_e_number(code: int) -> str | None:
    if 100 <= code <= 199:
        return "colorants"
    if 200 <= code <= 299:
        return "preservatives"
    if 300 <= code <= 399:
        return "antioxidants_acidity_regulators"
    if 400 <= code <= 499:
        return "emulsifiers_thickeners"
    if 600 <= code <= 699:
        return "flavor_enhancers"
    if 950 <= code <= 969:
        return "intense_sweeteners"
    return None
