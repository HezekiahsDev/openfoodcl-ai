"""Stage a locally downloaded CulinaryDB release.

CulinaryDB (Complex Systems Laboratory, IIIT-Delhi) is offered as one zip,
``CulinaryDB.zip``, holding four CSV files: recipes, ingredients, compound
ingredients (such as garam masala) and the ingredients used in each recipe.
This importer reads that zip, or a folder holding the extracted CSV files. It
never makes network requests and never extracts the zip to disk.

The column names below are as found in the release checked on 2026-12-03
(last modified 2022-02-04), including the compound table's lowercase
``entity_id`` and its "Contituent Ingredients" spelling. Values are staged as
the original text; trailing spaces in names are kept for the normalization
layer. Whether CulinaryDB's entity IDs equal FlavorDB's entity IDs is
unconfirmed, so no link to FlavorDB is made here.
"""

import argparse
import csv
import io
import re
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from openfoodcl_ai.ingestion._io import (
    sha256_file,
    write_bytes_atomically,
    write_json_atomically,
    write_jsonl_atomically,
)

SOURCE_NAME = "CulinaryDB"
HOMEPAGE_URL = "https://cosylab.iiitd.edu.in/culinarydb/"
DOWNLOAD_URL = "https://cosylab.iiitd.edu.in/culinarydb/static/data/CulinaryDB.zip"
LICENSE = "CC BY-NC-SA 3.0 Unported"
LICENSE_URL = "https://creativecommons.org/licenses/by-nc-sa/3.0/"
ATTRIBUTION = "CulinaryDB, Complex Systems Laboratory, IIIT-Delhi."
USE_RESTRICTION = "Non-commercial use only; share adaptations alike."
FLAVORDB_ENTITY_ID_STATUS = "unconfirmed_equivalence"
# The release this importer was checked against (CulinaryDB.zip, 5,310,046 bytes).
CHECKED_RELEASE_SHA256 = "ca8bd2e94e31990f7c5c0989ee9409a7959b05bc3daf9acabba93f2f8ef52b4e"
MAX_FILE_BYTES = 200 * 1024 * 1024
_ID_PATTERN = re.compile(r"^\d+$")

RECIPES = "recipes"
INGREDIENTS = "ingredients"
COMPOUND_INGREDIENTS = "compound_ingredients"
RECIPE_INGREDIENTS = "recipe_ingredients"

# Staged table name -> (CSV file name, required columns, unique ID column or None).
TABLES: dict[str, tuple[str, tuple[str, ...], str | None]] = {
    RECIPES: (
        "01_Recipe_Details.csv",
        ("Recipe ID", "Title", "Source", "Cuisine"),
        "Recipe ID",
    ),
    INGREDIENTS: (
        "02_Ingredients.csv",
        ("Aliased Ingredient Name", "Ingredient Synonyms", "Entity ID", "Category"),
        "Entity ID",
    ),
    COMPOUND_INGREDIENTS: (
        "03_Compound_Ingredients.csv",
        (
            "Compound Ingredient Name",
            "Compound Ingredient Synonyms",
            "entity_id",
            "Contituent Ingredients",
            "Category",
        ),
        "entity_id",
    ),
    RECIPE_INGREDIENTS: (
        "04_Recipe-Ingredients_Aliases.csv",
        ("Recipe ID", "Original Ingredient Name", "Aliased Ingredient Name", "Entity ID"),
        None,
    ),
}


class CulinaryDBError(RuntimeError):
    """Raised when a CulinaryDB release is missing, unreadable or unexpected."""


def run_ingestion(
    input_path: str | Path,
    raw_root: Path = Path("data/raw"),
    staged_root: Path = Path("data/staged"),
) -> dict[str, Any]:
    """Validate and stage every table of a local CulinaryDB release."""
    source_path = _resolve_input(input_path)
    raw_files = _read_release(source_path)
    tables = {
        table: _parse_csv(table, raw_bytes) for table, raw_bytes in raw_files.items()
    }
    _validate_ids(tables)

    ingested_at = datetime.now(timezone.utc)
    run_id = ingested_at.strftime("%Y%m%dT%H%M%S%fZ")
    raw_run_root = raw_root / "culinarydb" / run_id
    staged_run_root = staged_root / "culinarydb" / run_id
    raw_run_root.mkdir(parents=True, exist_ok=False)
    staged_run_root.mkdir(parents=True, exist_ok=False)

    input_sha256 = sha256_file(source_path) if source_path.is_file() else None
    manifest: dict[str, Any] = {
        "source": SOURCE_NAME,
        "source_registry_id": "culinarydb",
        "schema_version": 1,
        "ingestion_method": "local_release_download",
        "source_homepage_url": HOMEPAGE_URL,
        "source_download_url": DOWNLOAD_URL,
        "input_type": "zip" if source_path.is_file() else "directory",
        "input_name": source_path.name,
        "input_sha256": input_sha256,
        "matches_checked_release": (
            input_sha256 == CHECKED_RELEASE_SHA256 if input_sha256 else None
        ),
        "ingested_at": ingested_at.isoformat(),
        "run_id": run_id,
        "license": LICENSE,
        "license_url": LICENSE_URL,
        "attribution": ATTRIBUTION,
        "use_restriction": USE_RESTRICTION,
        "flavordb_entity_id_status": FLAVORDB_ENTITY_ID_STATUS,
        "fetch_status": "not_applicable",
        "validation_status": "passed",
        "record_count": sum(len(rows) for rows in tables.values()),
        "raw_files": [],
        "staged_files": [],
        "quality": _quality_report(tables),
    }

    for table, raw_bytes in raw_files.items():
        raw_path = raw_run_root / TABLES[table][0]
        write_bytes_atomically(raw_path, raw_bytes)
        manifest["raw_files"].append(
            {
                "path": str(raw_path.relative_to(raw_root)),
                "sha256": sha256_file(raw_path),
                "size_bytes": len(raw_bytes),
            }
        )
        staged_path = staged_run_root / f"{table}.jsonl"
        write_jsonl_atomically(staged_path, tables[table])
        manifest["staged_files"].append(
            {
                "path": str(staged_path.relative_to(staged_root)),
                "sha256": sha256_file(staged_path),
                "table": table,
                "source_file": TABLES[table][0],
                "record_count": len(tables[table]),
            }
        )

    write_json_atomically(
        staged_run_root / "source.json",
        {
            "source": SOURCE_NAME,
            "source_homepage_url": HOMEPAGE_URL,
            "license": LICENSE,
            "license_url": LICENSE_URL,
            "attribution": ATTRIBUTION,
            "use_restriction": USE_RESTRICTION,
            "flavordb_entity_id_status": FLAVORDB_ENTITY_ID_STATUS,
        },
    )
    write_json_atomically(raw_root / f"culinarydb_{run_id}.manifest.json", manifest)
    write_json_atomically(staged_run_root / "manifest.json", manifest)
    return manifest


def _resolve_input(input_path: str | Path) -> Path:
    path = Path(input_path).expanduser()
    try:
        path = path.resolve(strict=True)
    except OSError as error:
        raise CulinaryDBError(f"Could not find the CulinaryDB input {path}.") from error
    if path.is_file() and path.suffix.casefold() != ".zip":
        raise CulinaryDBError(
            f"CulinaryDB input must be the release zip or a folder: {path.name}"
        )
    if not path.is_file() and not path.is_dir():
        raise CulinaryDBError(f"CulinaryDB input is not a file or folder: {path}")
    return path


def _read_release(source_path: Path) -> dict[str, bytes]:
    if source_path.is_dir():
        return {
            table: _read_file(source_path / file_name)
            for table, (file_name, _, _) in TABLES.items()
        }
    try:
        with zipfile.ZipFile(source_path) as archive:
            return {
                table: _read_member(archive, file_name)
                for table, (file_name, _, _) in TABLES.items()
            }
    except (zipfile.BadZipFile, OSError) as error:
        raise CulinaryDBError(
            f"Could not read the CulinaryDB zip {source_path.name}: {error}"
        ) from error


def _read_file(path: Path) -> bytes:
    if not path.is_file():
        raise CulinaryDBError(f"The CulinaryDB folder has no {path.name}.")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise CulinaryDBError(f"{path.name} is larger than expected.")
    return path.read_bytes()


def _read_member(archive: zipfile.ZipFile, file_name: str) -> bytes:
    # Match by base name so a release that wraps the files in one folder still
    # works; the zip is read in memory and never extracted.
    members = [
        member
        for member in archive.infolist()
        if not member.is_dir() and member.filename.rsplit("/", 1)[-1] == file_name
    ]
    if not members:
        raise CulinaryDBError(f"The CulinaryDB zip has no {file_name}.")
    if len(members) > 1:
        raise CulinaryDBError(f"The CulinaryDB zip has more than one {file_name}.")
    if members[0].file_size > MAX_FILE_BYTES:
        raise CulinaryDBError(f"{file_name} is larger than expected.")
    return archive.read(members[0])


def _parse_csv(table: str, raw_bytes: bytes) -> list[dict[str, str]]:
    file_name, required_columns, _ = TABLES[table]
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise CulinaryDBError(f"{file_name} is not UTF-8 text.") from error

    reader = csv.DictReader(io.StringIO(text, newline=""))
    columns = reader.fieldnames or []
    missing = [column for column in required_columns if column not in columns]
    if missing:
        raise CulinaryDBError(
            f"{file_name} is missing expected column(s): {', '.join(missing)}."
        )

    rows: list[dict[str, str]] = []
    try:
        for row in reader:
            if None in row or None in row.values():
                raise CulinaryDBError(
                    f"{file_name} line {reader.line_num} has the wrong number of fields."
                )
            rows.append(row)
    except csv.Error as error:
        raise CulinaryDBError(f"{file_name} is not valid CSV: {error}") from error
    return rows


def _validate_ids(tables: dict[str, list[dict[str, str]]]) -> None:
    for table, (file_name, _, id_column) in TABLES.items():
        columns = (id_column,) if id_column else ("Recipe ID", "Entity ID")
        for line_number, row in enumerate(tables[table], start=2):
            for column in columns:
                if not _ID_PATTERN.fullmatch(row[column].strip()):
                    raise CulinaryDBError(
                        f"{file_name} line {line_number} has a non-numeric "
                        f"{column}: {row[column]!r}"
                    )
        if id_column:
            counts = Counter(row[id_column].strip() for row in tables[table])
            duplicated = sorted((value for value, count in counts.items() if count > 1), key=int)
            if duplicated:
                raise CulinaryDBError(
                    f"{file_name} repeats {id_column} {', '.join(duplicated[:10])}."
                )

    overlap = _ids(tables[INGREDIENTS], "Entity ID") & _ids(
        tables[COMPOUND_INGREDIENTS], "entity_id"
    )
    if overlap:
        raise CulinaryDBError(
            "Ingredients and compound ingredients share entity ID(s): "
            f"{', '.join(sorted(overlap, key=int)[:10])}."
        )


def _ids(rows: list[dict[str, str]], column: str) -> set[str]:
    return {row[column].strip() for row in rows}


def _quality_report(tables: dict[str, list[dict[str, str]]]) -> dict[str, Any]:
    recipe_ids = _ids(tables[RECIPES], "Recipe ID")
    ingredient_ids = _ids(tables[INGREDIENTS], "Entity ID")
    compound_ids = _ids(tables[COMPOUND_INGREDIENTS], "entity_id")
    links = tables[RECIPE_INGREDIENTS]
    pair_counts = Counter(
        (row["Recipe ID"].strip(), row["Entity ID"].strip()) for row in links
    )

    return {
        "table_record_counts": {table: len(rows) for table, rows in tables.items()},
        "recipe_ingredient_rows_unknown_recipe": sum(
            row["Recipe ID"].strip() not in recipe_ids for row in links
        ),
        "recipe_ingredient_rows_unknown_entity": sum(
            row["Entity ID"].strip() not in ingredient_ids | compound_ids
            for row in links
        ),
        "recipe_ingredient_rows_compound_entity": sum(
            row["Entity ID"].strip() in compound_ids for row in links
        ),
        "recipes_without_ingredients": len(
            recipe_ids - {recipe_id for recipe_id, _ in pair_counts}
        ),
        "repeated_recipe_entity_pairs": sum(1 for count in pair_counts.values() if count > 1),
        "cuisine_counts": _value_counts(tables[RECIPES], "Cuisine"),
        "recipe_source_counts": _value_counts(tables[RECIPES], "Source"),
        "ingredient_category_counts": _value_counts(tables[INGREDIENTS], "Category"),
    }


def _value_counts(rows: list[dict[str, str]], column: str) -> dict[str, int]:
    counts = Counter(row[column].strip() or "(blank)" for row in rows)
    return dict(sorted(counts.items()))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument(
        "input_path",
        type=Path,
        help="CulinaryDB.zip as downloaded, or a folder holding its four CSV files",
    )
    args = parser.parse_args()
    manifest = run_ingestion(args.input_path)
    counts = manifest["quality"]["table_record_counts"]
    print(
        f"Staged {counts[RECIPES]} CulinaryDB recipes, {counts[INGREDIENTS]} "
        f"ingredients, {counts[COMPOUND_INGREDIENTS]} compound ingredients and "
        f"{counts[RECIPE_INGREDIENTS]} recipe-ingredient rows as run {manifest['run_id']}."
    )
    if manifest["matches_checked_release"] is False:
        print("Note: this zip differs from the release the importer was checked against.")


if __name__ == "__main__":
    main()
