"""Stage selected compounds from a locally extracted FooDB CSV release.

This importer never makes network requests. It reads ``Compound.csv``,
``Content.csv`` and ``Food.csv`` from an already extracted FooDB CSV download
(for example ``foodb_2020_04_07_csv/``), keeps only the requested compounds,
their compound-content rows and the foods those rows reference, and stages
them source-shaped: every value is kept as the original text, and blank cells
stay null rather than becoming zero. Unit normalization belongs to the
normalization layer, not here.

The column requirements below come from public code that reads the
2020-04-07 CSV release; they have not been checked against a local copy yet.
An unexpected schema fails the run with the missing column names.
"""

import argparse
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

COMPOUND_FILE = "Compound.csv"
CONTENT_FILE = "Content.csv"
FOOD_FILE = "Food.csv"

REQUIRED_COLUMNS = {
    COMPOUND_FILE: ("id", "public_id", "name"),
    CONTENT_FILE: ("id", "source_id", "source_type", "food_id", "orig_content", "orig_unit"),
    FOOD_FILE: ("id", "public_id", "name"),
}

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
    """Stage the selected compounds, their content rows and referenced foods."""
    selected_ids = _validate_compound_ids(compound_ids)
    csv_paths = _resolve_csv_paths(csv_dir)

    connection = _connect()
    try:
        for file_name, path in csv_paths.items():
            _check_columns(connection, file_name, path)

        compounds = _query(
            connection,
            "SELECT * FROM read_csv(?, header = true, all_varchar = true) "
            "WHERE list_contains(?, trim(public_id))",
            [str(csv_paths[COMPOUND_FILE]), list(selected_ids)],
        )
        compound_internal_ids = sorted(
            {record["id"].strip() for record in compounds if record["id"]}
        )
        contents = _query(
            connection,
            "SELECT * FROM read_csv(?, header = true, all_varchar = true) "
            "WHERE trim(source_type) = 'Compound' "
            "AND list_contains(?, trim(source_id))",
            [str(csv_paths[CONTENT_FILE]), compound_internal_ids],
        )
        food_internal_ids = sorted(
            {record["food_id"].strip() for record in contents if record["food_id"]}
        )
        foods = _query(
            connection,
            "SELECT * FROM read_csv(?, header = true, all_varchar = true) "
            "WHERE list_contains(?, trim(id))",
            [str(csv_paths[FOOD_FILE]), food_internal_ids],
        )
    except duckdb.Error as error:
        raise FooDBCSVError(f"Could not read the FooDB CSV release: {error}") from error
    finally:
        connection.close()

    _check_unique_public_ids(compounds)

    ingested_at = datetime.now(timezone.utc)
    run_id = ingested_at.strftime("%Y%m%dT%H%M%S%fZ")
    staged_run_root = staged_root / "foodb_csv" / run_id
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
                "ingestion_method": "local_csv_release",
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
        "ingestion_method": "local_csv_release",
        "source_format": "FooDB CSV release (Compound.csv, Content.csv, Food.csv)",
        "source_release_directory": csv_paths[COMPOUND_FILE].parent.name,
        "raw_retention": "Source CSV files are not copied; checksums identify them.",
        "ingested_at": ingested_at.isoformat(),
        "run_id": run_id,
        "license_review_status": LICENSE_REVIEW_STATUS,
        "fetch_status": "not_applicable",
        "validation_status": "passed",
        "requested_compound_ids": list(selected_ids),
        "input_files": [
            {
                "file_name": file_name,
                "size_bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }
            for file_name, path in csv_paths.items()
        ],
        "record_count": len(compounds) + len(contents) + len(foods),
        "staged_files": staged_files,
        "quality": _quality_report(selected_ids, compounds, contents, foods),
    }
    write_json_atomically(raw_root / f"foodb_csv_{run_id}.manifest.json", manifest)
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


def _query(
    connection: duckdb.DuckDBPyConnection,
    sql: str,
    parameters: list[Any],
) -> list[dict[str, Any]]:
    cursor = connection.execute(sql, parameters)
    columns = [description[0] for description in cursor.description]
    return [dict(zip(columns, row)) for row in cursor.fetchall()]


def _check_columns(
    connection: duckdb.DuckDBPyConnection,
    file_name: str,
    path: Path,
) -> None:
    cursor = connection.execute(
        "DESCRIBE SELECT * FROM read_csv(?, header = true, all_varchar = true)",
        [str(path)],
    )
    columns = {row[0] for row in cursor.fetchall()}
    missing = [column for column in REQUIRED_COLUMNS[file_name] if column not in columns]
    if missing:
        raise FooDBCSVError(
            f"{file_name} is missing expected column(s): {', '.join(missing)}."
        )


def _resolve_csv_paths(csv_dir: str | Path) -> dict[str, Path]:
    directory = Path(csv_dir).expanduser()
    try:
        directory = directory.resolve(strict=True)
    except OSError as error:
        raise FooDBCSVError(f"Could not find the FooDB CSV directory {directory}.") from error
    if not directory.is_dir():
        raise FooDBCSVError(
            f"{directory} is not a directory; extract the FooDB CSV archive first."
        )

    paths: dict[str, Path] = {}
    for file_name in REQUIRED_COLUMNS:
        path = directory / file_name
        if not path.is_file():
            raise FooDBCSVError(f"The FooDB CSV directory has no {file_name}.")
        paths[file_name] = path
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
    counts = Counter(record["public_id"].strip() for record in compounds)
    duplicated = sorted(public_id for public_id, count in counts.items() if count > 1)
    if duplicated:
        raise FooDBCSVError(
            f"Compound.csv has more than one row for: {', '.join(duplicated)}."
        )


def _is_blank(value: Any) -> bool:
    return value is None or not str(value).strip()


def _quality_report(
    requested_ids: tuple[str, ...],
    compounds: list[dict[str, Any]],
    contents: list[dict[str, Any]],
    foods: list[dict[str, Any]],
) -> dict[str, Any]:
    found_ids = {record["public_id"].strip() for record in compounds}
    public_id_by_internal_id = {
        record["id"].strip(): record["public_id"].strip()
        for record in compounds
        if record["id"]
    }
    food_ids = {record["id"].strip() for record in foods if record["id"]}
    pair_counts = Counter(
        (str(record["food_id"]).strip(), str(record["source_id"]).strip())
        for record in contents
    )
    rows_per_compound = Counter(
        public_id_by_internal_id.get(str(record["source_id"]).strip(), "unknown")
        for record in contents
    )

    return {
        "missing_compound_ids": [
            compound_id for compound_id in requested_ids if compound_id not in found_ids
        ],
        "content_rows_per_compound": dict(sorted(rows_per_compound.items())),
        "content_rows_blank_orig_content": sum(
            _is_blank(record["orig_content"]) for record in contents
        ),
        "content_rows_blank_orig_unit": sum(
            _is_blank(record["orig_unit"]) for record in contents
        ),
        "content_rows_unknown_food": sum(
            1
            for record in contents
            if _is_blank(record["food_id"]) or record["food_id"].strip() not in food_ids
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
    parser.add_argument(
        "--csv-dir",
        required=True,
        type=Path,
        help="Extracted FooDB CSV directory containing Compound.csv, Content.csv and Food.csv",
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

    manifest = run_csv_ingestion(args.csv_dir, compound_ids)
    quality = manifest["quality"]
    print(
        f"Staged {manifest['record_count']} FooDB records "
        f"({len(manifest['requested_compound_ids'])} requested compound(s)) "
        f"as run {manifest['run_id']}."
    )
    if quality["missing_compound_ids"]:
        print(f"Not found in Compound.csv: {', '.join(quality['missing_compound_ids'])}")


if __name__ == "__main__":
    main()
