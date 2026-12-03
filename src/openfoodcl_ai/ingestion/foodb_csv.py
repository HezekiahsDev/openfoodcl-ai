"""Stage selected compounds from a locally extracted FooDB CSV or JSON release.

This importer never makes network requests. It reads the Compound, Content and
Food tables from an already extracted FooDB download, either the CSV release
(``Compound.csv``, ``Content.csv``, ``Food.csv``, for example in
``foodb_2020_04_07_csv/``) or the JSON release (``Compound.json``,
``Content.json``, ``Food.json``). It keeps only the requested compounds, their
compound-content rows and the foods those rows reference, and stages them
source-shaped. CSV values are kept as the original text, with blank cells as
null rather than zero. JSON records are kept exactly as written, so numbers
stay numbers and nulls stay null. Unit normalization belongs to the
normalization layer, not here.

The column requirements below come from public code that reads the
2020-04-07 CSV release; they have not been checked against a local copy yet.
The JSON release's file names and layout are also unchecked: each file may be
a JSON array or one object per line, and its objects are expected to use the
CSV column names as keys. An unexpected schema fails the run with the missing
column or key names.
"""

import argparse
import json
import re
from collections import Counter
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import duckdb

from openfoodcl_ai.ingestion._io import sha256_file, write_json_atomically

MAX_COMPOUNDS_PER_RUN = 200
COMPOUND_PUBLIC_ID_PATTERN = re.compile(r"^FDB\d{6}$")

COMPOUND_TABLE = "Compound"
CONTENT_TABLE = "Content"
FOOD_TABLE = "Food"

REQUIRED_COLUMNS = {
    COMPOUND_TABLE: ("id", "public_id", "name"),
    CONTENT_TABLE: ("id", "source_id", "source_type", "food_id", "orig_content", "orig_unit"),
    FOOD_TABLE: ("id", "public_id", "name"),
}
RELEASE_FORMATS = ("csv", "json")
# Rows sampled to check a JSON release's keys; JSON objects need not share keys.
JSON_KEY_SAMPLE_ROWS = 100

LICENSE_REVIEW_STATUS = "unverified_do_not_redistribute"
USE_RESTRICTION = (
    "FooDB is reported as free for non-commercial use with attribution; commercial "
    "use or redistribution needs the authors' permission. Verify the terms at "
    "https://foodb.ca/about before publishing anything derived from this data."
)


class FooDBCSVError(RuntimeError):
    """Raised when the FooDB CSV release is missing, unreadable or unexpected."""


def run_csv_ingestion(
    csv_dir: str | Path,
    compound_ids: Iterable[str],
    raw_root: Path = Path("data/raw"),
    staged_root: Path = Path("data/staged"),
) -> dict[str, Any]:
    """Stage selected compounds, their content rows and foods from the CSV release."""
    return _run_release_ingestion("csv", csv_dir, compound_ids, raw_root, staged_root)


def run_json_ingestion(
    json_dir: str | Path,
    compound_ids: Iterable[str],
    raw_root: Path = Path("data/raw"),
    staged_root: Path = Path("data/staged"),
) -> dict[str, Any]:
    """Stage selected compounds, their content rows and foods from the JSON release."""
    return _run_release_ingestion("json", json_dir, compound_ids, raw_root, staged_root)


def _run_release_ingestion(
    release_format: str,
    release_dir: str | Path,
    compound_ids: Iterable[str],
    raw_root: Path,
    staged_root: Path,
) -> dict[str, Any]:
    selected_ids = _validate_compound_ids(compound_ids)
    paths = _resolve_release_paths(release_format, release_dir)
    format_label = release_format.upper()

    connection = _connect()
    try:
        for table, path in paths.items():
            _check_columns(connection, release_format, table, path)

        compounds = _select(
            connection, release_format, paths[COMPOUND_TABLE],
            "list_contains(?, {public_id})", [list(selected_ids)],
        )
        compound_internal_ids = sorted(
            {_text(record.get("id")) for record in compounds} - {None}
        )
        contents = _select(
            connection, release_format, paths[CONTENT_TABLE],
            "{source_type} = 'Compound' AND list_contains(?, {source_id})",
            [compound_internal_ids],
        )
        food_internal_ids = sorted(
            {_text(record.get("food_id")) for record in contents} - {None}
        )
        foods = _select(
            connection, release_format, paths[FOOD_TABLE],
            "list_contains(?, {id})", [food_internal_ids],
        )
    except duckdb.Error as error:
        raise FooDBCSVError(
            f"Could not read the FooDB {format_label} release: {error}"
        ) from error
    finally:
        connection.close()

    _check_unique_public_ids(compounds)

    ingested_at = datetime.now(timezone.utc)
    run_id = ingested_at.strftime("%Y%m%dT%H%M%S%fZ")
    staged_run_root = staged_root / f"foodb_{release_format}" / run_id
    staged_run_root.mkdir(parents=True, exist_ok=False)

    staged_tables = {
        "compounds.json": ("compounds", compounds),
        "contents.json": ("contents", contents),
        "foods.json": ("foods", foods),
    }
    staged_files = []
    for file_name, (key, records) in staged_tables.items():
        staged_path = staged_run_root / file_name
        write_json_atomically(
            staged_path,
            {
                "source": "FooDB",
                "ingestion_method": f"local_{release_format}_release",
                "license_review_status": LICENSE_REVIEW_STATUS,
                "use_restriction": USE_RESTRICTION,
                key: records,
            },
        )
        staged_files.append(
            {
                "path": str(staged_path.relative_to(staged_root)),
                "sha256": sha256_file(staged_path),
                "record_count": len(records),
            }
        )

    manifest: dict[str, Any] = {
        "source": "FooDB",
        "source_registry_id": "foodb",
        "schema_version": 1,
        "ingestion_method": f"local_{release_format}_release",
        "source_format": (
            f"FooDB {format_label} release ("
            + ", ".join(path.name for path in paths.values())
            + ")"
        ),
        "source_release_directory": paths[COMPOUND_TABLE].parent.name,
        "raw_retention": (
            f"Source {format_label} files are not copied; checksums identify them."
        ),
        "ingested_at": ingested_at.isoformat(),
        "run_id": run_id,
        "license_review_status": LICENSE_REVIEW_STATUS,
        "fetch_status": "not_applicable",
        "validation_status": "passed",
        "requested_compound_ids": list(selected_ids),
        "input_files": [
            {
                "file_name": path.name,
                "size_bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }
            for path in paths.values()
        ],
        "record_count": len(compounds) + len(contents) + len(foods),
        "staged_files": staged_files,
        "quality": _quality_report(selected_ids, compounds, contents, foods),
    }
    write_json_atomically(
        raw_root / f"foodb_{release_format}_{run_id}.manifest.json", manifest
    )
    write_json_atomically(staged_run_root / "manifest.json", manifest)
    return manifest


def read_compound_list(path: str | Path) -> list[str]:
    """Read compound public IDs, one per line; blank lines and # comments are ignored."""
    list_path = Path(path).expanduser()
    try:
        lines = list_path.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise FooDBCSVError(f"Could not read compound list {list_path}: {error}") from error
    return [
        line.split("#", 1)[0].strip()
        for line in lines
        if line.split("#", 1)[0].strip()
    ]


def _connect() -> duckdb.DuckDBPyConnection:
    connection = duckdb.connect(":memory:")
    # Local files only: never fetch DuckDB extensions over the network.
    connection.execute("SET autoinstall_known_extensions = false")
    connection.execute("SET autoload_known_extensions = false")
    return connection


def _select(
    connection: duckdb.DuckDBPyConnection,
    release_format: str,
    path: Path,
    condition: str,
    parameters: list[Any],
) -> list[dict[str, Any]]:
    """Return the table's records matching a condition on trimmed text fields.

    ``condition`` names fields as ``{field}``; each becomes the field's value as
    trimmed text, so numeric JSON IDs and CSV text IDs compare the same way.
    """
    fields = ("id", "public_id", "source_id", "source_type")
    if release_format == "csv":
        where = condition.format(**{field: f"trim({field})" for field in fields})
        cursor = connection.execute(
            "SELECT * FROM read_csv(?, header = true, all_varchar = true) "
            f"WHERE {where}",
            [str(path), *parameters],
        )
        columns = [description[0] for description in cursor.description]
        return [dict(zip(columns, row)) for row in cursor.fetchall()]

    where = condition.format(
        **{field: f"trim(json_extract_string(json, '$.{field}'))" for field in fields}
    )
    cursor = connection.execute(
        f"SELECT json FROM read_json_objects(?, format = 'auto') WHERE {where}",
        [str(path), *parameters],
    )
    return [json.loads(row[0]) for row in cursor.fetchall()]


def _check_columns(
    connection: duckdb.DuckDBPyConnection,
    release_format: str,
    table: str,
    path: Path,
) -> None:
    if release_format == "csv":
        cursor = connection.execute(
            "DESCRIBE SELECT * FROM read_csv(?, header = true, all_varchar = true)",
            [str(path)],
        )
        columns = {row[0] for row in cursor.fetchall()}
        kind = "column"
    else:
        try:
            cursor = connection.execute(
                "SELECT DISTINCT unnest(json_keys(json)) FROM ("
                "SELECT json FROM read_json_objects(?, format = 'auto') "
                "WHERE json_type(json) = 'OBJECT' LIMIT ?)",
                [str(path), JSON_KEY_SAMPLE_ROWS],
            )
            columns = {row[0] for row in cursor.fetchall()}
        except duckdb.Error as error:
            raise FooDBCSVError(f"{path.name} is not readable JSON: {error}") from error
        kind = "key"
    missing = [column for column in REQUIRED_COLUMNS[table] if column not in columns]
    if missing:
        raise FooDBCSVError(
            f"{path.name} is missing expected {kind}(s): {', '.join(missing)}."
        )


def _resolve_release_paths(release_format: str, release_dir: str | Path) -> dict[str, Path]:
    if release_format not in RELEASE_FORMATS:
        raise ValueError(f"Unknown FooDB release format: {release_format!r}")
    label = release_format.upper()
    directory = Path(release_dir).expanduser()
    try:
        directory = directory.resolve(strict=True)
    except OSError as error:
        raise FooDBCSVError(
            f"Could not find the FooDB {label} directory {directory}."
        ) from error
    if not directory.is_dir():
        raise FooDBCSVError(
            f"{directory} is not a directory; extract the FooDB {label} archive first."
        )

    paths: dict[str, Path] = {}
    for table in REQUIRED_COLUMNS:
        path = directory / f"{table}.{release_format}"
        if not path.is_file():
            raise FooDBCSVError(f"The FooDB {label} directory has no {path.name}.")
        paths[table] = path
    return paths


def _validate_compound_ids(compound_ids: Iterable[str]) -> tuple[str, ...]:
    if isinstance(compound_ids, str):
        raise TypeError("Compound IDs must be a sequence, not a string.")

    selected: list[str] = []
    for compound_id in compound_ids:
        if not isinstance(compound_id, str):
            raise TypeError("FooDB compound IDs must be strings.")
        normalized = compound_id.strip().upper()
        if not COMPOUND_PUBLIC_ID_PATTERN.fullmatch(normalized):
            raise ValueError(
                f"Not a FooDB compound public ID (expected FDB plus six digits): "
                f"{compound_id!r}"
            )
        if normalized not in selected:
            selected.append(normalized)

    if not selected:
        raise ValueError("Provide at least one FooDB compound ID.")
    if len(selected) > MAX_COMPOUNDS_PER_RUN:
        raise ValueError(
            f"A run can contain at most {MAX_COMPOUNDS_PER_RUN} compound IDs."
        )
    return tuple(selected)


def _check_unique_public_ids(compounds: list[dict[str, Any]]) -> None:
    counts = Counter(_text(record.get("public_id")) for record in compounds)
    duplicated = sorted(public_id for public_id, count in counts.items() if count > 1)
    if duplicated:
        raise FooDBCSVError(
            f"The Compound table has more than one row for: {', '.join(duplicated)}."
        )


def _is_blank(value: Any) -> bool:
    return value is None or not str(value).strip()


def _text(value: Any) -> str | None:
    """Return a value as trimmed text for ID matching, or None when blank."""
    return None if _is_blank(value) else str(value).strip()


def _quality_report(
    requested_ids: tuple[str, ...],
    compounds: list[dict[str, Any]],
    contents: list[dict[str, Any]],
    foods: list[dict[str, Any]],
) -> dict[str, Any]:
    found_ids = {_text(record.get("public_id")) for record in compounds}
    public_id_by_internal_id = {
        _text(record.get("id")): _text(record.get("public_id"))
        for record in compounds
        if _text(record.get("id"))
    }
    food_ids = {_text(record.get("id")) for record in foods} - {None}
    pair_counts = Counter(
        (_text(record.get("food_id")), _text(record.get("source_id")))
        for record in contents
    )
    rows_per_compound = Counter(
        public_id_by_internal_id.get(_text(record.get("source_id")), "unknown")
        for record in contents
    )

    return {
        "missing_compound_ids": [
            compound_id for compound_id in requested_ids if compound_id not in found_ids
        ],
        "content_rows_per_compound": dict(sorted(rows_per_compound.items())),
        "content_rows_blank_orig_content": sum(
            _is_blank(record.get("orig_content")) for record in contents
        ),
        "content_rows_blank_orig_unit": sum(
            _is_blank(record.get("orig_unit")) for record in contents
        ),
        "content_rows_unknown_food": sum(
            1
            for record in contents
            if _text(record.get("food_id")) not in food_ids
        ),
        "duplicate_food_compound_pairs": sum(1 for count in pair_counts.values() if count > 1),
        "orig_unit_values": _value_counts(contents, "orig_unit"),
        "citation_type_values": _value_counts(contents, "citation_type"),
    }


def _value_counts(records: list[dict[str, Any]], column: str) -> dict[str, int]:
    counts = Counter(
        "(blank)" if _is_blank(record.get(column)) else str(record[column]).strip()
        for record in records
        if column in record
    )
    return dict(sorted(counts.items()))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument(
        "--csv-dir",
        type=Path,
        help="Extracted FooDB CSV directory containing Compound.csv, Content.csv and Food.csv",
    )
    source.add_argument(
        "--json-dir",
        type=Path,
        help=(
            "Extracted FooDB JSON directory containing Compound.json, Content.json "
            "and Food.json"
        ),
    )
    parser.add_argument(
        "--compound-id",
        nargs="+",
        default=[],
        help="FooDB compound public ID(s), for example FDB000004",
    )
    parser.add_argument(
        "--compound-list",
        type=Path,
        help="Text file of compound public IDs, one per line (# starts a comment)",
    )
    args = parser.parse_args()

    compound_ids = list(args.compound_id)
    if args.compound_list:
        compound_ids.extend(read_compound_list(args.compound_list))
    if not compound_ids:
        parser.error("Give --compound-id and/or --compound-list.")

    if args.csv_dir:
        manifest = run_csv_ingestion(args.csv_dir, compound_ids)
    else:
        manifest = run_json_ingestion(args.json_dir, compound_ids)
    quality = manifest["quality"]
    print(
        f"Staged {manifest['record_count']} FooDB records "
        f"({len(manifest['requested_compound_ids'])} requested compound(s)) "
        f"as run {manifest['run_id']}."
    )
    if quality["missing_compound_ids"]:
        print(
            "Not found in the Compound table: "
            f"{', '.join(quality['missing_compound_ids'])}"
        )


if __name__ == "__main__":
    main()
