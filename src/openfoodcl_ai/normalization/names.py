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


_BRACKETED = re.compile(r"\([^)]*\)|\[[^\]]*\]")


def match_key(text: str | None) -> str | None:
    """Return a looser comparison form of a name, for suggestions only.

    Text in brackets is dropped and each word is reduced to a rough singular,
    so ``"Chickpeas (garbanzo beans)"`` becomes ``"chickpea"``. The singular
    rule is crude (``"molasses"`` becomes ``"molasse"``), but it is applied to
    both names being compared, so only the comparison matters. Never use it to
    confirm a match.
    """
    if text is None:
        return None
    name = normalize_name(_BRACKETED.sub(" ", text))
    if name is None:
        return None
    return " ".join(_singular(word) for word in name.split())


def leading_match_key(text: str | None) -> str | None:
    """Return the match key of the part before the first comma outside brackets.

    USDA-style names lead with the food: ``"Chickpeas (garbanzo beans, bengal
    gram), dry"`` gives ``"chickpea"``. Returns None when there is no comma.
    """
    if text is None:
        return None
    unbracketed = _BRACKETED.sub(" ", text)
    if "," not in unbracketed:
        return None
    return match_key(unbracketed.split(",", 1)[0])


def _singular(word: str) -> str:
    if len(word) <= 3 or not word.isalpha():
        return word
    if word.endswith("ies"):
        return word[:-3] + "y"
    if word.endswith(("ches", "shes", "xes", "oes")):
        return word[:-2]
    if word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word
