"""Normalize ingredient and molecule names for matching, keeping originals elsewhere."""

import re
import unicodedata

_SEPARATORS = re.compile(r"[=_\-/]")
_PUNCTUATION = re.compile(r"[^\w\s]")
_SYNONYM_SPLIT = re.compile(r"[;,]")


def normalize_name(text: str | None) -> str | None:
    """Return a comparison form of a name, or None when nothing is left.

    Case and accents are dropped, separators such as CulinaryDB's ``=`` and
    hyphens become spaces, other punctuation is removed, and whitespace is
    collapsed: ``"Pepper=Bell "`` and ``"pepper-bell"`` both become
    ``"pepper bell"``. The result is only for comparison; never show or store
    it in place of the source's own name.
    """
    if text is None:
        return None
    decomposed = unicodedata.normalize("NFKD", text)
    without_accents = "".join(char for char in decomposed if not unicodedata.combining(char))
    cleaned = _PUNCTUATION.sub("", _SEPARATORS.sub(" ", without_accents.casefold()))
    return " ".join(cleaned.split()) or None


def split_synonyms(text: str | None) -> list[str]:
    """Split a synonym list on ``;`` or ``,`` and normalize each, without repeats."""
    names: list[str] = []
    for part in _SYNONYM_SPLIT.split(text or ""):
        name = normalize_name(part)
        if name and name not in names:
            names.append(name)
    return names
