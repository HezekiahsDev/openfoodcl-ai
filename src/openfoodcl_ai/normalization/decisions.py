"""Read, check and update reviewers' ingredient match decisions.

Decisions live in ``config/match_decisions.csv``, which is kept in git so every
decision has a history. Each row accepts or rejects one link between a source
record and an ingredient on the shared list. Warehouse builds apply them: an
accepted link is confirmed, a rejected one is set aside, and an accepted pair
that the build did not propose is added as a reviewed link.

Reviewers fill in the ``decision`` column of an exported review queue and
record it with ``merge_decisions``; the newest decision for a pair wins.
"""

import csv
import io
from collections.abc import Iterable
from datetime import date
from pathlib import Path
from typing import Any

from openfoodcl_ai.ingestion._io import write_bytes_atomically

DEFAULT_DECISIONS = Path("config/match_decisions.csv")
DECISIONS = ("accept", "reject")
TARGET_SOURCES = ("flavordb", "foodb", "food_data_central")
KEY = ("target_source", "target_record_id", "ingredient_id")
COLUMNS = (
    *KEY,
    "decision",
    "target_name",
    "ingredient_name",
    "decided_on",
    "note",
)

Decision = dict[str, str]


class MatchDecisionError(ValueError):
    """Raised when a decisions file or a filled-in review queue is invalid."""


def read_decisions(path: Path = DEFAULT_DECISIONS) -> list[Decision]:
    """Read and check the decisions file; a missing file means no decisions."""
    if not path.is_file():
        return []
    rows = _read_csv(path)
    decisions: dict[tuple[str, ...], Decision] = {}
    for line, row in rows:
        decision = _check_row(path, line, row, require_decision=True)
        key = tuple(decision[column] for column in KEY)
        if key in decisions:
            raise MatchDecisionError(f"{path}, line {line}: {key} is decided more than once.")
        decisions[key] = decision
    return list(decisions.values())


def merge_decisions(
    queue_path: Path,
    decisions_path: Path = DEFAULT_DECISIONS,
    decided_on: date | None = None,
) -> dict[str, int]:
    """Copy the decided rows of a filled-in review queue into the decisions file.

    Rows with an empty ``decision`` are skipped. A new decision for a pair that
    already has one replaces it.
    """
    today = (decided_on or date.today()).isoformat()
    existing = {tuple(row[column] for column in KEY): row for row in read_decisions(decisions_path)}
    added = replaced = skipped = 0
    seen: set[tuple[str, ...]] = set()
    for line, row in _read_csv(queue_path):
        decision = _check_row(queue_path, line, row, require_decision=False)
        if not decision["decision"]:
            skipped += 1
            continue
        key = tuple(decision[column] for column in KEY)
        if key in seen:
            raise MatchDecisionError(f"{queue_path}, line {line}: {key} appears more than once.")
        seen.add(key)
        decision["decided_on"] = today
        if key in existing:
            replaced += 1
        else:
            added += 1
        existing[key] = decision
    write_decisions(decisions_path, existing.values())
    return {"added": added, "replaced": replaced, "skipped": skipped, "total": len(existing)}


def write_decisions(path: Path, decisions: Iterable[Decision]) -> None:
    """Write decisions sorted by their key, so changes show up as small diffs."""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=COLUMNS, lineterminator="\n")
    writer.writeheader()
    for decision in sorted(decisions, key=lambda row: tuple(row[column] for column in KEY)):
        writer.writerow({column: decision.get(column, "") for column in COLUMNS})
    write_bytes_atomically(path, buffer.getvalue().encode("utf-8"))


def _read_csv(path: Path) -> list[tuple[int, dict[str, Any]]]:
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as error:
        raise MatchDecisionError(f"Could not read {path}: {error}") from error
    reader = csv.DictReader(io.StringIO(text))
    missing = [column for column in (*KEY, "decision") if column not in (reader.fieldnames or [])]
    if missing:
        raise MatchDecisionError(f"{path} is missing columns: {', '.join(missing)}.")
    # Line 1 is the header.
    return [(line, row) for line, row in enumerate(reader, start=2)]


def _check_row(path: Path, line: int, row: dict[str, Any], require_decision: bool) -> Decision:
    cleaned = {column: (row.get(column) or "").strip() for column in COLUMNS}
    cleaned["decision"] = cleaned["decision"].casefold()
    where = f"{path}, line {line}"
    if cleaned["decision"] not in DECISIONS and (cleaned["decision"] or require_decision):
        raise MatchDecisionError(f"{where}: decision must be accept or reject.")
    if cleaned["target_source"] not in TARGET_SOURCES:
        raise MatchDecisionError(
            f"{where}: target_source must be one of {', '.join(TARGET_SOURCES)}."
        )
    if not cleaned["target_record_id"] or not cleaned["ingredient_id"]:
        raise MatchDecisionError(f"{where}: target_record_id and ingredient_id are required.")
    return cleaned
