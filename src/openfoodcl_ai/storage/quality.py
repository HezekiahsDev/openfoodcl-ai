"""Data quality report for a warehouse build.

The report covers unmatched records, missing values, invalid values and
repeated keys. It describes problems without fixing them: source values stay
as the sources gave them, and only the unique-key checks in the warehouse
builder can stop a build. Every finding carries a count and a few example
keys, so a reviewer can look the records up.
"""

from typing import Any

import duckdb

from openfoodcl_ai.normalization.matching import count_rows

REPORT_SCHEMA_VERSION = 1
EXAMPLE_LIMIT = 5
UNMATCHED_EXAMPLE_LIMIT = 10

# (check, table, description, SQL selecting the key of every failing row).
INVALID_VALUE_CHECKS: tuple[tuple[str, str, str, str], ...] = (
    (
        "nova_group_out_of_range",
        "stg_off_products",
        "NOVA group outside 1-4",
        "SELECT product_code FROM stg_off_products WHERE nova_group NOT BETWEEN 1 AND 4",
    ),
    (
        "fdc_id_not_positive",
        "stg_fdc_foods",
        "USDA FDC ID of zero or less",
        "SELECT fdc_id FROM stg_fdc_foods WHERE fdc_id <= 0",
    ),
    (
        "negative_nutrient_amount",
        "stg_fdc_foods",
        "USDA nutrient amount below zero",
        """
        SELECT DISTINCT fdc_id
        FROM stg_fdc_foods,
            unnest(CAST(coalesce(record -> '$.foodNutrients', '[]') AS JSON[])) AS item(nutrient)
        WHERE TRY_CAST(nutrient ->> '$.amount' AS DOUBLE) < 0
        """,
    ),
    (
        "content_not_numeric",
        "stg_foodb_release_contents",
        "FooDB content amount that is not a number",
        """
        SELECT id FROM stg_foodb_release_contents
        WHERE nullif(trim(record ->> '$.orig_content'), '') IS NOT NULL
            AND TRY_CAST(record ->> '$.orig_content' AS DOUBLE) IS NULL
        """,
    ),
    (
        "content_negative",
        "stg_foodb_release_contents",
        "FooDB content amount below zero",
        """
        SELECT id FROM stg_foodb_release_contents
        WHERE TRY_CAST(record ->> '$.orig_content' AS DOUBLE) < 0
        """,
    ),
    (
        "content_min_above_max",
        "stg_foodb_release_contents",
        "FooDB content minimum above its maximum",
        """
        SELECT id FROM stg_foodb_release_contents
        WHERE TRY_CAST(record ->> '$.orig_min' AS DOUBLE)
            > TRY_CAST(record ->> '$.orig_max' AS DOUBLE)
        """,
    ),
    (
        "content_unknown_food",
        "stg_foodb_release_contents",
        "FooDB content row whose food is not in the staged foods",
        """
        SELECT id FROM stg_foodb_release_contents
        WHERE food_id IS NOT NULL
            AND food_id NOT IN (SELECT id FROM stg_foodb_release_foods WHERE id IS NOT NULL)
        """,
    ),
    (
        "pubchem_id_not_positive",
        "stg_flavordb_molecules",
        "FlavorDB PubChem ID of zero or less",
        "SELECT DISTINCT pubchem_id FROM stg_flavordb_molecules WHERE pubchem_id <= 0",
    ),
    (
        "found_without_title",
        "stg_pubchem_compounds",
        "PubChem compound found but without a title",
        "SELECT cid FROM stg_pubchem_compounds WHERE found AND nullif(trim(title), '') IS NULL",
    ),
    (
        "molecular_weight_invalid",
        "stg_pubchem_compounds",
        "PubChem molecular weight that is not a positive number",
        """
        SELECT cid FROM stg_pubchem_compounds
        WHERE record ->> '$.properties.MolecularWeight' IS NOT NULL
            AND coalesce(
                TRY_CAST(record ->> '$.properties.MolecularWeight' AS DOUBLE) <= 0, true
            )
        """,
    ),
    (
        "recipe_ingredient_unknown_recipe",
        "stg_culinarydb_recipe_ingredients",
        "Recipe ingredient whose recipe is not in the recipes",
        """
        SELECT DISTINCT recipe_id FROM stg_culinarydb_recipe_ingredients
        WHERE recipe_id NOT IN (
            SELECT recipe_id FROM stg_culinarydb_recipes WHERE recipe_id IS NOT NULL
        )
        """,
    ),
    (
        "recipe_ingredient_unknown_ingredient",
        "recipe_ingredients",
        "Recipe ingredient that is not on the ingredient list",
        """
        SELECT DISTINCT ingredient_id FROM recipe_ingredients
        WHERE ingredient_id NOT IN (SELECT ingredient_id FROM ingredients)
        """,
    ),
    (
        "recipe_without_ingredients",
        "recipes",
        "Recipe with no ingredients",
        "SELECT recipe_id FROM recipes WHERE ingredient_count = 0",
    ),
    (
        "name_empty_after_cleaning",
        "ingredient_link_targets",
        "Source name that has no letters or digits left after cleaning",
        """
        SELECT DISTINCT target_source || ':' || target_record_id
        FROM ingredient_link_targets
        WHERE match_name IS NULL AND target_name_type = 'name'
        """,
    ),
)

# Keys that may repeat without stopping a build. A USDA food found by two
# searches, for example, is staged twice.
REPEATABLE_KEYS: dict[str, tuple[str, ...]] = {
    "stg_fdc_foods": ("fdc_id",),
    "stg_foodb_api_foods": ("public_id",),
    "stg_foodb_release_compounds": ("public_id",),
    "stg_foodb_release_contents": ("id",),
    "stg_foodb_release_foods": ("public_id",),
    "stg_flavordb_molecules": ("entity_id", "pubchem_id"),
    "stg_culinarydb_recipe_ingredients": ("recipe_id", "entity_id"),
    "ingredient_names": ("name",),
}


def build_quality_report(
    connection: duckdb.DuckDBPyConnection, tables: dict[str, dict[str, str]]
) -> dict[str, Any]:
    """Return the quality report for a finished build.

    ``tables`` maps each staging table to its column types; every column
    except the ``record`` JSON is checked for missing values.
    """
    unmatched = _unmatched(connection)
    missing = _missing_values(connection, tables)
    invalid = [
        _invalid_values(connection, check, table, description, query)
        for check, table, description, query in INVALID_VALUE_CHECKS
    ]
    repeated = [
        _repeated_keys(connection, table, key) for table, key in REPEATABLE_KEYS.items()
    ]
    return {
        "schema_version": REPORT_SCHEMA_VERSION,
        "summary": {
            "unmatched_records": sum(
                source["unmatched"] for source in unmatched["ingredient_link_targets"].values()
            ),
            "invalid_value_checks_failing": sum(1 for check in invalid if check["count"]),
            "invalid_values": sum(check["count"] for check in invalid),
            "repeated_keys": sum(entry["keys_repeated"] for entry in repeated),
            "columns_with_missing_values": sum(
                1
                for table in missing.values()
                for column in table["columns"].values()
                if column["missing"]
            ),
        },
        "unmatched": unmatched,
        "missing_values": missing,
        "invalid_values": invalid,
        "repeated_keys": repeated,
    }


def _unmatched(connection: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    rows = connection.execute(
        """
        WITH records AS (
            SELECT target_source, target_record_id, min(target_name) AS target_name
            FROM ingredient_link_targets
            GROUP BY ALL
        ),
        unmatched AS (
            -- A record whose only links were rejected counts as unmatched.
            SELECT records.*
            FROM records
            WHERE NOT EXISTS (
                SELECT 1 FROM ingredient_links AS link
                WHERE link.target_source = records.target_source
                    AND link.target_record_id = records.target_record_id
                    AND link.status <> 'rejected'
            )
        )
        SELECT
            records.target_source,
            count(*) AS records,
            count(unmatched.target_record_id) AS unmatched,
            list(unmatched.target_record_id || ' ' || unmatched.target_name
                ORDER BY unmatched.target_record_id)
                FILTER (WHERE unmatched.target_record_id IS NOT NULL) AS examples
        FROM records
        LEFT JOIN unmatched USING (target_source, target_record_id)
        GROUP BY records.target_source
        ORDER BY records.target_source
        """
    ).fetchall()
    sources = {
        source: {
            "records": total,
            "unmatched": count,
            "rate": round(count / total, 4) if total else None,
            "examples": (examples or [])[:UNMATCHED_EXAMPLE_LIMIT],
        }
        for source, total, count, examples in rows
    }
    without_link = connection.execute(
        """
        SELECT count(*) FROM ingredients
        WHERE ingredient_id NOT IN (
            SELECT ingredient_id FROM ingredient_links WHERE status = 'confirmed'
        )
        """
    ).fetchall()[0][0]
    molecules = connection.execute(
        "SELECT target_source, status, count(*) FROM molecule_links "
        "WHERE status <> 'confirmed' GROUP BY ALL ORDER BY ALL"
    ).fetchall()
    molecule_statuses: dict[str, dict[str, int]] = {}
    for source, status, count in molecules:
        molecule_statuses.setdefault(source, {})[status] = count
    return {
        "ingredient_link_targets": sources,
        "ingredients_without_confirmed_link": without_link,
        "unconfirmed_molecule_links": molecule_statuses,
    }


def _missing_values(
    connection: duckdb.DuckDBPyConnection, tables: dict[str, dict[str, str]]
) -> dict[str, Any]:
    report = {}
    for table, columns in tables.items():
        rows = count_rows(connection, table)
        if not rows:
            continue
        checked = [column for column in columns if column != "record"]
        expressions = []
        for column in checked:
            condition = f'"{column}" IS NULL'
            if columns[column] == "VARCHAR":
                condition += f' OR trim("{column}") = \'\''
            expressions.append(f"count(*) FILTER (WHERE {condition})")
        counts = connection.execute(
            f'SELECT {", ".join(expressions)} FROM "{table}"'
        ).fetchall()[0]
        report[table] = {
            "rows": rows,
            "columns": {
                column: {"missing": missing, "rate": round(missing / rows, 4)}
                for column, missing in zip(checked, counts, strict=True)
            },
        }
    return report


def _invalid_values(
    connection: duckdb.DuckDBPyConnection, check: str, table: str, description: str, query: str
) -> dict[str, Any]:
    keys = connection.execute(
        f"SELECT CAST(key AS VARCHAR) FROM ({query}) AS failing(key) ORDER BY 1"
    ).fetchall()
    return {
        "check": check,
        "table": table,
        "description": description,
        "count": len(keys),
        "examples": [key for (key,) in keys[:EXAMPLE_LIMIT]],
    }


def _repeated_keys(
    connection: duckdb.DuckDBPyConnection, table: str, key: tuple[str, ...]
) -> dict[str, Any]:
    columns = ", ".join(f'"{column}"' for column in key)
    label = " || ' / ' || ".join(f'CAST("{column}" AS VARCHAR)' for column in key)
    rows = connection.execute(
        f"""
        SELECT {label} AS key, count(*) AS copies
        FROM "{table}"
        WHERE {" AND ".join(f'"{column}" IS NOT NULL' for column in key)}
        GROUP BY {columns}
        HAVING count(*) > 1
        ORDER BY copies DESC, key
        """
    ).fetchall()
    return {
        "table": table,
        "key": list(key),
        "keys_repeated": len(rows),
        "extra_rows": sum(copies - 1 for _, copies in rows),
        "examples": [key_value for key_value, _ in rows[:EXAMPLE_LIMIT]],
    }
