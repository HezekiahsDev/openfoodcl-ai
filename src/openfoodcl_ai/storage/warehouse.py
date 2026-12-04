"""Build and publish the curated DuckDB warehouse from staged source runs.

Each build loads the latest successful staged run of every source into one
DuckDB file, records which runs it used, checks the loaded tables, and only
then publishes the file as the active version. A failed build leaves the
active version unchanged.

Staging tables (``stg_*``) hold the staged records with a few typed key
columns for joining. Where a source record has more fields than those columns,
the full record is kept in a ``record`` JSON column. After loading, the build
links molecules across sources by shared IDs and checks whether CulinaryDB and
FlavorDB share entity IDs, then builds the shared ingredient list, its links
to other sources by name, and the recipes (see ``normalization.matching``).
Each version also gets a data quality report (see ``storage.quality``).
"""

import argparse
import csv
import io
import json
import sys
import tempfile
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import duckdb

from openfoodcl_ai.ingestion._io import (
    sha256_file,
    write_bytes_atomically,
    write_json_atomically,
)
from openfoodcl_ai.normalization.decisions import (
    DEFAULT_DECISIONS,
    MatchDecisionError,
    merge_decisions,
    read_decisions,
)
from openfoodcl_ai.normalization.matching import (
    build_ingredient_tables,
    build_molecule_tables,
    check_entity_ids,
    count_rows,
    register_name_functions,
)
from openfoodcl_ai.storage.quality import build_quality_report

if sys.version_info >= (3, 11):
    import tomllib
else:  # Python 3.10: the same parser, from the tomli package.
    import tomli as tomllib

SCHEMA_VERSION = 1
POINTER_FILE = "warehouse_latest.json"
WAREHOUSE_DIR = "warehouse"
DEFAULT_REGISTRY = Path("config/data_sources.toml")

# Table name -> column name -> DuckDB type. Every table is created on every
# build, empty when its source has no staged run, so queries never depend on
# which sources happen to be present.
TABLES: dict[str, dict[str, str]] = {
    "stg_off_products": {
        "product_code": "VARCHAR",
        "product_name": "VARCHAR",
        "nova_group": "INTEGER",
        "additives_tags": "VARCHAR[]",
        "record": "JSON",
    },
    "stg_fdc_foods": {
        "fdc_id": "BIGINT",
        "description": "VARCHAR",
        "data_type": "VARCHAR",
        "query": "VARCHAR",
        "record": "JSON",
    },
    "stg_foodb_api_foods": {
        "public_id": "VARCHAR",
        "food_name": "VARCHAR",
        "food_name_scientific": "VARCHAR",
        "food_group": "VARCHAR",
        "record": "JSON",
    },
    "stg_foodb_release_compounds": {
        "id": "VARCHAR",
        "public_id": "VARCHAR",
        "name": "VARCHAR",
        "record": "JSON",
    },
    "stg_foodb_release_contents": {
        "id": "VARCHAR",
        "source_id": "VARCHAR",
        "food_id": "VARCHAR",
        "record": "JSON",
    },
    "stg_foodb_release_foods": {
        "id": "VARCHAR",
        "public_id": "VARCHAR",
        "name": "VARCHAR",
        "record": "JSON",
    },
    "stg_flavordb_entities": {
        "entity_id": "BIGINT",
        "name": "VARCHAR",
        "category": "VARCHAR",
        "record": "JSON",
    },
    "stg_flavordb_molecules": {
        "entity_id": "BIGINT",
        "pubchem_id": "BIGINT",
        "common_name": "VARCHAR",
        "fooddb_id": "VARCHAR",
        "export_type": "VARCHAR",
        "record": "JSON",
    },
    "stg_culinarydb_recipes": {
        "recipe_id": "BIGINT",
        "title": "VARCHAR",
        "source": "VARCHAR",
        "cuisine": "VARCHAR",
    },
    "stg_culinarydb_ingredients": {
        "entity_id": "BIGINT",
        "name": "VARCHAR",
        "synonyms": "VARCHAR",
        "category": "VARCHAR",
    },
    "stg_culinarydb_compound_ingredients": {
        "entity_id": "BIGINT",
        "name": "VARCHAR",
        "synonyms": "VARCHAR",
        "constituents": "VARCHAR",
        "category": "VARCHAR",
    },
    "stg_culinarydb_recipe_ingredients": {
        "recipe_id": "BIGINT",
        "entity_id": "BIGINT",
        "original_name": "VARCHAR",
        "aliased_name": "VARCHAR",
    },
    "stg_pubchem_compounds": {
        "cid": "BIGINT",
        "found": "BOOLEAN",
        "title": "VARCHAR",
        "record": "JSON",
    },
}

# Tables built from the staged tables by normalization.matching.
DERIVED_TABLES = (
    "molecules",
    "molecule_links",
    "entity_id_checks",
    "ingredients",
    "ingredient_names",
    "ingredient_link_targets",
    "match_decisions",
    "ingredient_links",
    "recipes",
    "recipe_ingredients",
)

# Derived tables whose key must be unique for the build to publish.
DERIVED_UNIQUE_KEYS = {
    "molecules": "cid",
    "ingredients": "ingredient_id",
    "recipes": "recipe_id",
}

# Tables whose key must be unique for the build to publish.
UNIQUE_KEYS = {
    "stg_off_products": "product_code",
    "stg_flavordb_entities": "entity_id",
    "stg_culinarydb_recipes": "recipe_id",
    "stg_culinarydb_ingredients": "entity_id",
    "stg_culinarydb_compound_ingredients": "entity_id",
    "stg_pubchem_compounds": "cid",
}


class WarehouseError(RuntimeError):
    """Raised when staged data cannot be loaded or a build fails its checks."""


@dataclass(frozen=True)
class SourceRun:
    source: str
    run_id: str
    path: Path
    manifest: dict[str, Any]


Rows = dict[str, list[dict[str, Any]]]


def build_warehouse(
    staged_root: Path = Path("data/staged"),
    curated_root: Path = Path("data/curated"),
    registry_path: Path = DEFAULT_REGISTRY,
    decisions_path: Path = DEFAULT_DECISIONS,
) -> dict[str, Any]:
    """Build a new warehouse version from the latest staged runs and publish it."""
    built_at = datetime.now(timezone.utc)
    version = built_at.strftime("%Y%m%dT%H%M%S%fZ")
    try:
        decisions = read_decisions(decisions_path)
    except MatchDecisionError as error:
        raise WarehouseError(str(error)) from error
    runs = select_source_runs(staged_root, curated_root)
    registry = _read_registry(registry_path)
    licenses = {run.source: _license(run.manifest, registry) for run in runs}

    rows: Rows = {table: [] for table in TABLES}
    for run in runs:
        for table, records in LOADERS[run.source](run).items():
            rows[table].extend(records)

    warehouse_root = curated_root / WAREHOUSE_DIR
    warehouse_root.mkdir(parents=True, exist_ok=True)
    database_path = warehouse_root / f"{version}.duckdb"
    temporary_path = warehouse_root / f"{version}.duckdb.tmp"
    try:
        connection = duckdb.connect(str(temporary_path))
        try:
            _configure(connection)
            _create_tables(connection, rows)
            _create_source_runs(connection, runs, licenses, built_at)
            table_counts = _check_tables(connection)
            register_name_functions(connection)
            linking = build_molecule_tables(connection)
            linking["entity_id_check"] = check_entity_ids(connection)
            linking["ingredients"] = build_ingredient_tables(
                connection, linking["entity_id_check"]["verdict"], decisions
            )
            _check_unique(connection, DERIVED_UNIQUE_KEYS)
            for table in DERIVED_TABLES:
                table_counts[table] = count_rows(connection, table)
            quality = build_quality_report(connection, TABLES)
        finally:
            connection.close()
        temporary_path.replace(database_path)
    except (duckdb.Error, WarehouseError):
        temporary_path.unlink(missing_ok=True)
        raise

    quality_path = warehouse_root / f"{version}.quality.json"
    write_json_atomically(
        quality_path, {"version": version, "built_at": built_at.isoformat(), **quality}
    )

    manifest: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "version": version,
        "built_at": built_at.isoformat(),
        "database_path": str(database_path.relative_to(curated_root)),
        "database_sha256": sha256_file(database_path),
        "validation_status": "passed",
        "source_runs": [
            {
                "source": run.source,
                "run_id": run.run_id,
                "path": str(run.path),
                "license": licenses[run.source],
            }
            for run in runs
        ],
        "sources_without_runs": sorted(set(LOADERS) - {run.source for run in runs}),
        "source_register": str(registry_path) if registry_path.is_file() else None,
        "match_decisions": {
            "path": str(decisions_path),
            "sha256": sha256_file(decisions_path) if decisions_path.is_file() else None,
            "rows": len(decisions),
        },
        "table_record_counts": table_counts,
        "linking": linking,
        "quality_report": {
            "path": str(quality_path.relative_to(curated_root)),
            "summary": quality["summary"],
        },
    }
    write_json_atomically(warehouse_root / f"{version}.manifest.json", manifest)
    # Switch the active version last, so readers never see a half-built file.
    write_json_atomically(
        curated_root / POINTER_FILE,
        {"version": version, "database_path": manifest["database_path"]},
    )
    return manifest


def open_warehouse(curated_root: Path = Path("data/curated")) -> duckdb.DuckDBPyConnection:
    """Open the active warehouse version read-only."""
    pointer_path = curated_root / POINTER_FILE
    try:
        pointer = json.loads(pointer_path.read_text(encoding="utf-8"))
        database_path = (curated_root / pointer["database_path"]).resolve()
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as error:
        raise WarehouseError(f"No usable warehouse pointer at {pointer_path}.") from error
    if not database_path.is_relative_to(curated_root.resolve()):
        raise WarehouseError("Warehouse path escapes the curated data directory.")
    connection = duckdb.connect(str(database_path), read_only=True)
    _configure(connection)
    return connection


REVIEW_QUEUE_COLUMNS = (
    "target_source",
    "target_record_id",
    "ingredient_id",
    "decision",
    "note",
    "target_name",
    "ingredient_name",
    "method",
    "status",
    "score",
    "candidate_count",
    "evidence",
)


def export_review_queue(curated_root: Path, output_path: Path) -> int:
    """Write the active version's undecided links to a CSV for reviewers.

    Lists ``needs_review`` and ``suggested`` links of records that have no
    confirmed link yet, with empty ``decision`` and ``note`` columns to fill in.
    Returns the number of rows written.
    """
    with open_warehouse(curated_root) as connection:
        rows = connection.execute(
            """
            SELECT
                link.target_source, link.target_record_id, link.ingredient_id,
                '' AS decision, '' AS note,
                link.target_name, ingredient.name AS ingredient_name,
                link.method, link.status, link.score, link.candidate_count, link.evidence
            FROM ingredient_links AS link
            JOIN ingredients AS ingredient USING (ingredient_id)
            WHERE link.status IN ('needs_review', 'suggested')
                AND NOT EXISTS (
                    SELECT 1 FROM ingredient_links AS other
                    WHERE other.target_source = link.target_source
                        AND other.target_record_id = link.target_record_id
                        AND other.status = 'confirmed'
                )
            ORDER BY link.target_source, link.target_record_id,
                link.status, link.score DESC NULLS FIRST, link.ingredient_id
            """
        ).fetchall()
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(REVIEW_QUEUE_COLUMNS)
    writer.writerows(rows)
    write_bytes_atomically(output_path, buffer.getvalue().encode("utf-8"))
    return len(rows)


def read_quality_report(curated_root: Path = Path("data/curated")) -> dict[str, Any]:
    """Return the active version's quality report."""
    pointer_path = curated_root / POINTER_FILE
    try:
        version = json.loads(pointer_path.read_text(encoding="utf-8"))["version"]
        report_path = curated_root / WAREHOUSE_DIR / f"{version}.quality.json"
        return json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, KeyError, TypeError, json.JSONDecodeError) as error:
        raise WarehouseError(f"No quality report for the active version in {curated_root}.") from error


def format_quality_report(report: dict[str, Any]) -> str:
    """Summarize a quality report as plain text: only what needs attention."""
    lines = [f"Quality report for warehouse version {report['version']}"]
    targets = report["unmatched"]["ingredient_link_targets"]
    lines.append("Unmatched records (no link, or only rejected links):")
    for source, entry in targets.items():
        lines.append(f"  {source}: {entry['unmatched']} of {entry['records']}")
    if not targets:
        lines.append("  no records from FlavorDB, FooDB or USDA")
    lines.append(
        "Ingredients without a confirmed link: "
        f"{report['unmatched']['ingredients_without_confirmed_link']}"
    )
    failing = [check for check in report["invalid_values"] if check["count"]]
    lines.append(f"Invalid values: {len(failing)} checks failing")
    for check in failing:
        examples = ", ".join(check["examples"])
        lines.append(f"  {check['description']}: {check['count']} (e.g. {examples})")
    repeated = [entry for entry in report["repeated_keys"] if entry["keys_repeated"]]
    lines.append(f"Repeated keys: {len(repeated)} tables")
    for entry in repeated:
        lines.append(
            f"  {entry['table']} ({', '.join(entry['key'])}): {entry['keys_repeated']} keys, "
            f"{entry['extra_rows']} extra rows"
        )
    missing = [
        f"  {table}.{column}: {counts['missing']} of {entry['rows']} ({counts['rate']:.1%})"
        for table, entry in report["missing_values"].items()
        for column, counts in entry["columns"].items()
        if counts["missing"]
    ]
    lines.append(f"Missing values: {len(missing)} columns")
    lines.extend(missing)
    return "\n".join(lines)


def select_source_runs(staged_root: Path, curated_root: Path) -> list[SourceRun]:
    """Pick the latest successful run of each source."""
    runs = []
    for source, directories in STAGED_DIRECTORIES.items():
        candidates = [
            run
            for directory in directories
            for run in _passed_runs(source, staged_root / directory)
        ]
        if candidates:
            runs.append(max(candidates, key=lambda run: run.run_id))
    off_run = _latest_off_snapshot(curated_root)
    if off_run:
        runs.append(off_run)
    return sorted(runs, key=lambda run: run.source)


def _passed_runs(source: str, directory: Path) -> Iterator[SourceRun]:
    if not directory.is_dir():
        return
    for run_path in sorted(path for path in directory.iterdir() if path.is_dir()):
        manifest_path = run_path / "manifest.json"
        if not manifest_path.is_file():
            continue
        manifest = _read_json(manifest_path)
        if manifest.get("validation_status") == "passed":
            yield SourceRun(source, run_path.name, run_path, manifest)


def _latest_off_snapshot(curated_root: Path) -> SourceRun | None:
    pointer_path = curated_root / "openfoodfacts_latest.json"
    if not pointer_path.is_file():
        return None
    pointer = _read_json(pointer_path)
    products_path = curated_root / str(pointer.get("products_path", ""))
    manifest_path = products_path.parent / "manifest.json"
    if not products_path.is_file() or not manifest_path.is_file():
        raise WarehouseError("The Open Food Facts pointer names a missing snapshot.")
    return SourceRun(
        "openfoodfacts", str(pointer.get("run_id")), products_path.parent, _read_json(manifest_path)
    )


def _load_openfoodfacts(run: SourceRun) -> Rows:
    products = _read_json(run.path / "products.json").get("products", [])
    return {
        "stg_off_products": [
            {
                "product_code": str(product["product_code"]),
                "product_name": product.get("product_name"),
                "nova_group": product.get("nova_group"),
                "additives_tags": list(product.get("additives_tags") or []),
                "record": product,
            }
            for product in products
        ]
    }


def _load_fdc(run: SourceRun) -> Rows:
    rows = []
    for path in sorted(run.path.glob("query_*.json")):
        payload = _read_json(path)
        for food in payload.get("foods", []):
            rows.append(
                {
                    "fdc_id": food.get("fdcId"),
                    "description": food.get("description"),
                    "data_type": food.get("dataType"),
                    "query": payload.get("query"),
                    "record": food,
                }
            )
    return {"stg_fdc_foods": rows}


def _load_foodb_api(run: SourceRun) -> Rows:
    rows = []
    for path in sorted(run.path.glob("food*.json")):
        for food in _read_json(path).get("foods", []):
            rows.append(
                {
                    "public_id": food.get("public_id"),
                    "food_name": food.get("food_name"),
                    "food_name_scientific": food.get("food_name_scientific"),
                    "food_group": food.get("food_group"),
                    "record": food,
                }
            )
    return {"stg_foodb_api_foods": rows}


def _load_foodb_release(run: SourceRun) -> Rows:
    def records(file_name: str, key: str) -> list[dict[str, Any]]:
        return _read_json(run.path / file_name).get(key, [])

    return {
        "stg_foodb_release_compounds": [
            {
                "id": _text(record.get("id")),
                "public_id": _text(record.get("public_id")),
                "name": record.get("name"),
                "record": record,
            }
            for record in records("compounds.json", "compounds")
        ],
        "stg_foodb_release_contents": [
            {
                "id": _text(record.get("id")),
                "source_id": _text(record.get("source_id")),
                "food_id": _text(record.get("food_id")),
                "record": record,
            }
            for record in records("contents.json", "contents")
        ],
        "stg_foodb_release_foods": [
            {
                "id": _text(record.get("id")),
                "public_id": _text(record.get("public_id")),
                "name": record.get("name"),
                "record": record,
            }
            for record in records("foods.json", "foods")
        ],
    }


def _load_flavordb(run: SourceRun) -> Rows:
    entities, molecules = [], []
    for path in sorted(run.path.glob("entity_*.json")):
        entity = _read_json(path)["entity"]
        entities.append(
            {
                "entity_id": entity["entity_id"],
                "name": entity.get("entity_alias_readable"),
                "category": entity.get("category_readable"),
                "record": {key: value for key, value in entity.items() if key != "molecules"},
            }
        )
        molecules.extend(
            _molecule_row(molecule, entity["entity_id"], "entity")
            for molecule in entity.get("molecules", [])
        )
    for path in sorted(run.path.glob("molecule_*.json")):
        molecules.append(_molecule_row(_read_json(path)["molecule"], None, "molecule"))
    return {"stg_flavordb_entities": entities, "stg_flavordb_molecules": molecules}


def _molecule_row(molecule: dict[str, Any], entity_id: int | None, export_type: str) -> dict[str, Any]:
    return {
        "entity_id": entity_id,
        "pubchem_id": molecule.get("pubchem_id"),
        "common_name": molecule.get("common_name"),
        "fooddb_id": _text(molecule.get("fooddb_id")),
        "export_type": export_type,
        "record": molecule,
    }


def _load_culinarydb(run: SourceRun) -> Rows:
    def records(name: str) -> Iterator[dict[str, Any]]:
        with (run.path / f"{name}.jsonl").open(encoding="utf-8") as file:
            for line in file:
                yield json.loads(line)

    return {
        "stg_culinarydb_recipes": [
            {
                "recipe_id": int(record["Recipe ID"]),
                "title": record["Title"],
                "source": record["Source"],
                "cuisine": record["Cuisine"],
            }
            for record in records("recipes")
        ],
        "stg_culinarydb_ingredients": [
            {
                "entity_id": int(record["Entity ID"]),
                "name": record["Aliased Ingredient Name"],
                "synonyms": record["Ingredient Synonyms"],
                "category": record["Category"],
            }
            for record in records("ingredients")
        ],
        "stg_culinarydb_compound_ingredients": [
            {
                "entity_id": int(record["entity_id"]),
                "name": record["Compound Ingredient Name"],
                "synonyms": record["Compound Ingredient Synonyms"],
                "constituents": record["Contituent Ingredients"],
                "category": record["Category"],
            }
            for record in records("compound_ingredients")
        ],
        "stg_culinarydb_recipe_ingredients": [
            {
                "recipe_id": int(record["Recipe ID"]),
                "entity_id": int(record["Entity ID"]),
                "original_name": record["Original Ingredient Name"],
                "aliased_name": record["Aliased Ingredient Name"],
            }
            for record in records("recipe_ingredients")
        ],
    }


def _load_pubchem(run: SourceRun) -> Rows:
    compounds = _read_json(run.path / "compounds.json").get("compounds", [])
    return {
        "stg_pubchem_compounds": [
            {
                "cid": compound["cid"],
                "found": compound.get("found"),
                "title": (compound.get("properties") or {}).get("Title"),
                "record": compound,
            }
            for compound in compounds
        ]
    }


LOADERS: dict[str, Callable[[SourceRun], Rows]] = {
    "culinarydb": _load_culinarydb,
    "flavordb": _load_flavordb,
    "food_data_central": _load_fdc,
    "foodb_api": _load_foodb_api,
    "foodb_release": _load_foodb_release,
    "openfoodfacts": _load_openfoodfacts,
    "pubchem": _load_pubchem,
}
# Staged directory names per source. The FooDB CSV and JSON releases share one
# source: whichever was staged most recently is used.
STAGED_DIRECTORIES: dict[str, tuple[str, ...]] = {
    "culinarydb": ("culinarydb",),
    "flavordb": ("flavordb",),
    "food_data_central": ("food_data_central",),
    "foodb_api": ("foodb",),
    "foodb_release": ("foodb_csv", "foodb_json"),
    "pubchem": ("pubchem",),
}


def _configure(connection: duckdb.DuckDBPyConnection) -> None:
    # Local files only: never fetch DuckDB extensions over the network.
    connection.execute("SET autoinstall_known_extensions = false")
    connection.execute("SET autoload_known_extensions = false")


def _create_tables(connection: duckdb.DuckDBPyConnection, rows: Rows) -> None:
    with tempfile.TemporaryDirectory(prefix="warehouse_") as temporary_directory:
        for table, columns in TABLES.items():
            column_sql = ", ".join(f'"{name}" {kind}' for name, kind in columns.items())
            connection.execute(f'CREATE TABLE "{table}" ({column_sql})')
            if not rows[table]:
                continue
            # Bulk-load through a JSON Lines file with an explicit schema:
            # much faster than row inserts, and no type guessing.
            lines_path = Path(temporary_directory) / f"{table}.jsonl"
            _write_lines(lines_path, rows[table], columns)
            spec = "{" + ", ".join(f"'{name}': '{kind}'" for name, kind in columns.items()) + "}"
            connection.execute(
                f'INSERT INTO "{table}" SELECT * FROM read_json(?, '
                f"format = 'newline_delimited', columns = {spec})",
                [str(lines_path)],
            )


def _write_lines(path: Path, rows: Iterable[dict[str, Any]], columns: dict[str, str]) -> None:
    with path.open("w", encoding="utf-8") as file:
        for row in rows:
            file.write(json.dumps({name: row.get(name) for name in columns}, ensure_ascii=False))
            file.write("\n")


def _create_source_runs(
    connection: duckdb.DuckDBPyConnection,
    runs: list[SourceRun],
    licenses: dict[str, str | None],
    built_at: datetime,
) -> None:
    connection.execute(
        "CREATE TABLE source_runs (source VARCHAR, run_id VARCHAR, run_path VARCHAR, "
        "license VARCHAR, manifest JSON, loaded_at TIMESTAMPTZ)"
    )
    for run in runs:
        connection.execute(
            "INSERT INTO source_runs VALUES (?, ?, ?, ?, ?, ?)",
            [
                run.source,
                run.run_id,
                str(run.path),
                licenses[run.source],
                json.dumps(run.manifest, ensure_ascii=False),
                built_at,
            ],
        )


def _check_tables(connection: duckdb.DuckDBPyConnection) -> dict[str, int]:
    _check_unique(connection, UNIQUE_KEYS)
    return {
        table: count_rows(connection, table)
        for table in [*TABLES, "source_runs"]
    }


def _check_unique(connection: duckdb.DuckDBPyConnection, keys: dict[str, str]) -> None:
    for table, key in keys.items():
        duplicates = connection.execute(
            f'SELECT "{key}" FROM "{table}" GROUP BY ALL HAVING count(*) > 1 LIMIT 5'
        ).fetchall()
        if duplicates:
            values = ", ".join(str(row[0]) for row in duplicates)
            raise WarehouseError(f"{table} repeats {key}: {values}.")


def _license(manifest: dict[str, Any], registry: dict[str, dict[str, Any]]) -> str | None:
    """Return the run's license, falling back to the source register's entry."""
    entry = registry.get(str(manifest.get("source_registry_id")), {})
    candidates = (
        manifest.get("license"),
        entry.get("license"),
        entry.get("reported_license"),
        entry.get("reported_terms"),
        manifest.get("license_review_status"),
    )
    return next((value for value in candidates if isinstance(value, str)), None)


def _read_registry(path: Path) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        return {}
    try:
        sources = tomllib.loads(path.read_text(encoding="utf-8")).get("sources", [])
    except (OSError, tomllib.TOMLDecodeError) as error:
        raise WarehouseError(f"Could not read the source register {path}: {error}") from error
    return {source["id"]: source for source in sources if isinstance(source.get("id"), str)}


def _text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _read_json(path: Path) -> dict[str, Any]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as error:
        raise WarehouseError(f"Could not read {path}: {error}") from error
    if not isinstance(payload, dict):
        raise WarehouseError(f"{path} does not hold a JSON object.")
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build", help="create and publish a version")
    build.add_argument("--staged-root", type=Path, default=Path("data/staged"))
    build.add_argument("--curated-root", type=Path, default=Path("data/curated"))
    build.add_argument(
        "--registry",
        type=Path,
        default=DEFAULT_REGISTRY,
        help="Source register used for licenses missing from run manifests",
    )
    build.add_argument("--decisions", type=Path, default=DEFAULT_DECISIONS)
    queue = commands.add_parser(
        "review-queue", help="export undecided ingredient links to a CSV for review"
    )
    queue.add_argument("--curated-root", type=Path, default=Path("data/curated"))
    queue.add_argument("--output", type=Path, default=Path("data/curated/review_queue.csv"))
    record = commands.add_parser(
        "record-decisions", help="copy a filled-in review queue into the decisions file"
    )
    record.add_argument("queue", type=Path, help="review queue CSV with decisions filled in")
    record.add_argument("--decisions", type=Path, default=DEFAULT_DECISIONS)
    quality = commands.add_parser("quality", help="show the active version's quality report")
    quality.add_argument("--curated-root", type=Path, default=Path("data/curated"))
    args = parser.parse_args()

    if args.command == "quality":
        try:
            print(format_quality_report(read_quality_report(args.curated_root)))
        except WarehouseError as error:
            raise SystemExit(str(error)) from error
        return

    if args.command == "review-queue":
        count = export_review_queue(args.curated_root, args.output)
        print(f"Wrote {count} links to review to {args.output}.")
        print("Fill in decision (accept or reject), then run record-decisions.")
        return
    if args.command == "record-decisions":
        try:
            counts = merge_decisions(args.queue, args.decisions)
        except MatchDecisionError as error:
            raise SystemExit(str(error)) from error
        print(
            f"Recorded {counts['added']} new and {counts['replaced']} changed decisions "
            f"in {args.decisions} ({counts['total']} in total); "
            f"{counts['skipped']} rows had no decision. Rebuild to apply them."
        )
        return

    manifest = build_warehouse(args.staged_root, args.curated_root, args.registry, args.decisions)
    loaded = ", ".join(run["source"] for run in manifest["source_runs"]) or "none"
    print(f"Published warehouse version {manifest['version']} ({loaded}).")
    linking = manifest["linking"]
    print(
        f"Molecules: {linking['molecule_count']}; links by status: "
        f"{linking['molecule_link_status_counts'] or 'none'}."
    )
    print(f"CulinaryDB/FlavorDB entity IDs: {linking['entity_id_check']['verdict']}.")
    ingredients = linking["ingredients"]
    print(
        f"Ingredients: {ingredients['ingredient_count']}; records by outcome: "
        f"{ingredients['target_records_by_outcome'] or 'none'}; "
        f"decisions: {ingredients['match_decisions']}."
    )
    summary = manifest["quality_report"]["summary"]
    print(
        f"Quality: {summary['unmatched_records']} unmatched records, "
        f"{summary['invalid_values']} invalid values in "
        f"{summary['invalid_value_checks_failing']} checks, "
        f"{summary['repeated_keys']} repeated keys. "
        f"Details: python -m openfoodcl_ai.storage.warehouse quality"
    )
    if manifest["sources_without_runs"]:
        print(f"No staged runs for: {', '.join(manifest['sources_without_runs'])}")
    if manifest["source_register"] is None:
        print(f"Source register {args.registry} not found; some licenses may be missing.")


if __name__ == "__main__":
    main()
