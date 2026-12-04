"""Link records across sources inside a warehouse build.

Every link records how it was made (``method``), what supports it
(``evidence``) and its ``status``:

- ``confirmed``: the shared identifier matches and the names agree.
- ``needs_review``: the identifier matches but the names disagree, which can
  mean a wrong identifier in one source. It is not treated as confirmed.
- ``not_looked_up``: the target source has not been queried for this record.
- ``not_found_in_target``: the target source was queried and has no record.
- ``not_staged``: the target record exists upstream but isn't in the staged run.

This module links molecules by shared identifiers, checks whether CulinaryDB
and FlavorDB use the same entity IDs, and builds the shared ingredient list
from CulinaryDB with links to the other sources' foods by exact cleaned name.
For a name link, ``confirmed`` means exactly one ingredient has that name;
when several do, each candidate is a ``needs_review`` link. Records with no
exact match get up to three ``suggested`` links to similar names. Reviewers'
decisions (``normalization.decisions``) then confirm or reject links: a
rejected link keeps the status ``rejected``.
"""

from typing import Any

import duckdb

from openfoodcl_ai.normalization.decisions import COLUMNS as DECISION_COLUMNS
from openfoodcl_ai.normalization.names import (
    leading_match_key,
    match_key,
    normalize_name,
    split_synonyms,
)

# The CulinaryDB and FlavorDB entity IDs are treated as the same identifier
# only when enough shared IDs exist and nearly all of them name the same thing.
MIN_ENTITY_OVERLAP = 20
MIN_ENTITY_AGREEMENT = 0.95

# Name suggestions for records with no exact match: ingredients whose match
# key is similar (Jaro-Winkler) or appears as whole words in the record's key,
# such as "egg" in "hen egg". They are ranked by similarity and never
# confirmed without a reviewer.
MIN_SUGGESTION_SCORE = 0.9
MAX_SUGGESTIONS = 3


def register_name_functions(connection: duckdb.DuckDBPyConnection) -> None:
    """Make the name functions callable from SQL.

    They accept and may return NULL, which DuckDB only allows with
    ``null_handling="special"``.
    """
    functions = {
        "normalize_name": (normalize_name, "VARCHAR"),
        "split_synonyms": (split_synonyms, "VARCHAR[]"),
        "match_key": (match_key, "VARCHAR"),
        "leading_match_key": (leading_match_key, "VARCHAR"),
    }
    for name, (function, return_type) in functions.items():
        connection.create_function(
            name, function, ["VARCHAR"], return_type, null_handling="special"
        )


def build_molecule_tables(connection: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    """Create ``molecules`` and ``molecule_links`` and return their summary."""
    connection.execute(
        """
        CREATE TABLE molecules AS
        WITH cids AS (
            SELECT pubchem_id AS cid FROM stg_flavordb_molecules WHERE pubchem_id IS NOT NULL
            UNION
            SELECT cid FROM stg_pubchem_compounds
        ),
        flavordb AS (
            SELECT
                pubchem_id AS cid,
                list(DISTINCT common_name ORDER BY common_name) AS flavordb_names,
                list(DISTINCT entity_id ORDER BY entity_id)
                    FILTER (WHERE entity_id IS NOT NULL) AS flavordb_entity_ids
            FROM stg_flavordb_molecules
            GROUP BY pubchem_id
        ),
        pubchem AS (
            SELECT cid, found, record -> '$.properties' AS properties
            FROM stg_pubchem_compounds
        )
        SELECT
            cids.cid,
            coalesce(pubchem.properties ->> '$.Title', flavordb.flavordb_names[1]) AS name,
            pubchem.found AS pubchem_found,
            pubchem.properties ->> '$.MolecularFormula' AS molecular_formula,
            TRY_CAST(pubchem.properties ->> '$.MolecularWeight' AS DOUBLE) AS molecular_weight,
            pubchem.properties ->> '$.SMILES' AS smiles,
            pubchem.properties ->> '$.InChIKey' AS inchikey,
            TRY_CAST(pubchem.properties ->> '$.XLogP' AS DOUBLE) AS xlogp,
            TRY_CAST(pubchem.properties ->> '$.TPSA' AS DOUBLE) AS tpsa,
            coalesce(flavordb.flavordb_names, []) AS flavordb_names,
            coalesce(flavordb.flavordb_entity_ids, []) AS flavordb_entity_ids
        FROM cids
        LEFT JOIN flavordb USING (cid)
        LEFT JOIN pubchem USING (cid)
        ORDER BY cids.cid
        """
    )
    connection.execute(
        """
        CREATE TABLE molecule_links AS
        WITH flavordb AS (
            SELECT DISTINCT pubchem_id AS cid, common_name, fooddb_id
            FROM stg_flavordb_molecules
            WHERE pubchem_id IS NOT NULL
        ),
        to_pubchem AS (
            SELECT
                flavordb.cid,
                'pubchem' AS target_source,
                CAST(flavordb.cid AS VARCHAR) AS target_record_id,
                flavordb.common_name AS flavordb_name,
                compound.title AS target_name,
                compound.cid IS NOT NULL AS target_present,
                compound.found AS target_found,
                'flavordb.pubchem_id = pubchem.cid' AS evidence
            FROM flavordb
            LEFT JOIN stg_pubchem_compounds AS compound ON compound.cid = flavordb.cid
        ),
        to_foodb AS (
            SELECT
                flavordb.cid,
                'foodb' AS target_source,
                flavordb.fooddb_id AS target_record_id,
                flavordb.common_name AS flavordb_name,
                compound.name AS target_name,
                compound.public_id IS NOT NULL AS target_present,
                compound.public_id IS NOT NULL AS target_found,
                'flavordb.fooddb_id = foodb.public_id' AS evidence
            FROM flavordb
            LEFT JOIN stg_foodb_release_compounds AS compound
                ON compound.public_id = flavordb.fooddb_id
            WHERE flavordb.fooddb_id IS NOT NULL
        ),
        links AS (SELECT * FROM to_pubchem UNION ALL SELECT * FROM to_foodb)
        SELECT
            cid,
            target_source,
            target_record_id,
            'shared_id' AS method,
            evidence,
            flavordb_name,
            target_name,
            CASE WHEN target_found
                THEN normalize_name(flavordb_name) = normalize_name(target_name)
            END AS names_agree,
            CASE
                WHEN NOT target_present AND target_source = 'foodb' THEN 'not_staged'
                WHEN NOT target_present THEN 'not_looked_up'
                WHEN NOT target_found THEN 'not_found_in_target'
                WHEN normalize_name(flavordb_name) = normalize_name(target_name) THEN 'confirmed'
                ELSE 'needs_review'
            END AS status
        FROM links
        ORDER BY cid, target_source, target_record_id
        """
    )
    counts = connection.execute(
        "SELECT target_source, status, count(*) FROM molecule_links GROUP BY ALL ORDER BY ALL"
    ).fetchall()
    summary: dict[str, dict[str, int]] = {}
    for target_source, status, count in counts:
        summary.setdefault(target_source, {})[status] = count
    return {
        "molecule_count": count_rows(connection, "molecules"),
        "molecule_link_status_counts": summary,
    }


def check_entity_ids(connection: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    """Compare names wherever CulinaryDB and FlavorDB use the same entity ID.

    Creates ``entity_id_checks`` (one row per shared ID) and returns a summary
    whose ``verdict`` says whether the IDs can be treated as the same.
    """
    pairs = connection.execute(
        """
        SELECT
            culinary.entity_id,
            culinary.name,
            culinary.synonyms,
            flavor.name,
            flavor.record ->> '$.entity_alias_synonyms'
        FROM stg_culinarydb_ingredients AS culinary
        JOIN stg_flavordb_entities AS flavor USING (entity_id)
        ORDER BY culinary.entity_id
        """
    ).fetchall()
    connection.execute(
        "CREATE TABLE entity_id_checks (entity_id BIGINT, culinarydb_name VARCHAR, "
        "flavordb_name VARCHAR, names_agree BOOLEAN, matched_on VARCHAR)"
    )
    rows = []
    for entity_id, culinary_name, culinary_synonyms, flavor_name, flavor_synonyms in pairs:
        matched_on = _matched_on(culinary_name, culinary_synonyms, flavor_name, flavor_synonyms)
        rows.append((entity_id, culinary_name, flavor_name, matched_on is not None, matched_on))
    if rows:
        connection.executemany("INSERT INTO entity_id_checks VALUES (?, ?, ?, ?, ?)", rows)
    flavordb_entities = count_rows(connection, "stg_flavordb_entities")
    return summarize_entity_check([row[3] for row in rows], flavordb_entities)


def summarize_entity_check(agreements: list[bool], flavordb_entity_count: int) -> dict[str, Any]:
    """Turn per-ID name agreements into a verdict on the shared entity IDs."""
    overlap = len(agreements)
    agreeing = sum(agreements)
    rate = agreeing / overlap if overlap else None
    if flavordb_entity_count == 0:
        verdict = "unconfirmed_no_flavordb_entities"
    elif overlap < MIN_ENTITY_OVERLAP:
        verdict = "unconfirmed_insufficient_overlap"
    elif rate >= MIN_ENTITY_AGREEMENT:
        verdict = "consistent"
    else:
        verdict = "inconsistent"
    return {
        "verdict": verdict,
        "flavordb_entities": flavordb_entity_count,
        "shared_ids": overlap,
        "names_agree": agreeing,
        "agreement_rate": round(rate, 4) if rate is not None else None,
        "thresholds": {"min_shared_ids": MIN_ENTITY_OVERLAP, "min_agreement": MIN_ENTITY_AGREEMENT},
    }


def _matched_on(
    culinary_name: str | None,
    culinary_synonyms: str | None,
    flavor_name: str | None,
    flavor_synonyms: str | None,
) -> str | None:
    culinary = normalize_name(culinary_name)
    flavor = normalize_name(flavor_name)
    if culinary and culinary == flavor:
        return "name"
    culinary_all = {culinary, *split_synonyms(culinary_synonyms)} - {None}
    flavor_all = {flavor, *split_synonyms(flavor_synonyms)} - {None}
    if culinary_all & flavor_all:
        return "synonym"
    return None


def build_ingredient_tables(
    connection: duckdb.DuckDBPyConnection,
    entity_id_verdict: str,
    decisions: list[dict[str, str]] = (),
) -> dict[str, Any]:
    """Create the shared ingredient list, its links and the recipes.

    Creates ``ingredients``, ``ingredient_names``, ``ingredient_link_targets``,
    ``match_decisions``, ``ingredient_links``, ``recipes`` and
    ``recipe_ingredients``. FlavorDB entities are also linked by entity ID, but
    only when ``entity_id_verdict`` is ``consistent``. ``decisions`` are
    reviewers' accept or reject rows, as read by ``decisions.read_decisions``.
    """
    connection.execute(
        """
        CREATE TABLE ingredients AS
        SELECT
            'culinarydb:' || entity_id AS ingredient_id,
            name,
            normalize_name(name) AS normalized_name,
            category,
            kind,
            entity_id AS culinarydb_entity_id,
            synonyms,
            constituents
        FROM (
            SELECT entity_id, name, synonyms, category, 'ingredient' AS kind,
                NULL::VARCHAR AS constituents
            FROM stg_culinarydb_ingredients
            UNION ALL
            SELECT entity_id, name, synonyms, category, 'compound_ingredient',
                constituents
            FROM stg_culinarydb_compound_ingredients
        )
        ORDER BY entity_id
        """
    )
    connection.execute(
        """
        CREATE TABLE ingredient_names AS
        WITH names AS (
            SELECT ingredient_id, normalized_name AS name, 'name' AS name_type
            FROM ingredients
            UNION ALL
            SELECT ingredient_id, unnest(split_synonyms(synonyms)), 'synonym'
            FROM ingredients
        )
        -- A synonym that repeats the name counts as the name ('name' < 'synonym').
        SELECT ingredient_id, name, min(name_type) AS name_type
        FROM names
        WHERE name IS NOT NULL
        GROUP BY ingredient_id, name
        ORDER BY name, ingredient_id
        """
    )
    connection.execute(
        """
        CREATE TABLE ingredient_link_targets AS
        WITH targets AS (
            SELECT 'flavordb' AS target_source, CAST(entity_id AS VARCHAR) AS target_record_id,
                name AS target_name, normalize_name(name) AS match_name,
                'name' AS target_name_type
            FROM stg_flavordb_entities
            UNION ALL
            SELECT 'flavordb', CAST(entity_id AS VARCHAR), name,
                unnest(split_synonyms(record ->> '$.entity_alias_synonyms')), 'synonym'
            FROM stg_flavordb_entities
            UNION ALL
            SELECT 'foodb', public_id, food_name, normalize_name(food_name), 'name'
            FROM stg_foodb_api_foods
            UNION ALL
            SELECT 'foodb', public_id, food_name, normalize_name(food_name_scientific),
                'scientific_name'
            FROM stg_foodb_api_foods
            UNION ALL
            SELECT 'foodb', public_id, name, normalize_name(name), 'name'
            FROM stg_foodb_release_foods
            UNION ALL
            SELECT 'foodb', public_id, name, normalize_name(record ->> '$.name_scientific'),
                'scientific_name'
            FROM stg_foodb_release_foods
            UNION ALL
            SELECT 'food_data_central', CAST(fdc_id AS VARCHAR), description,
                normalize_name(description), 'name'
            FROM stg_fdc_foods
        )
        -- FooDB foods can come from both the API and the release, and USDA
        -- foods from several search queries: keep each record once.
        SELECT target_source, target_record_id, min(target_name) AS target_name,
            match_name, target_name_type
        FROM targets
        WHERE target_record_id IS NOT NULL
        GROUP BY target_source, target_record_id, match_name, target_name_type
        """
    )
    connection.execute(
        """
        CREATE TEMP TABLE proposed_links AS
        WITH pairs AS (
            SELECT
                target.target_source,
                target.target_record_id,
                target.target_name,
                names.ingredient_id,
                target.target_name_type || ' = ingredient ' || names.name_type
                    || ' "' || names.name || '"' AS reason
            FROM ingredient_link_targets AS target
            JOIN ingredient_names AS names ON names.name = target.match_name
        ),
        matches AS (
            SELECT target_source, target_record_id, target_name, ingredient_id,
                list(DISTINCT reason ORDER BY reason) AS evidence
            FROM pairs
            GROUP BY ALL
        ),
        by_name AS (
            SELECT
                ingredient_id,
                target_source,
                target_record_id,
                target_name,
                'exact_name' AS method,
                array_to_string(evidence, '; ') AS evidence,
                count(*) OVER (PARTITION BY target_source, target_record_id) AS candidate_count
            FROM matches
        ),
        by_id AS (
            SELECT
                'culinarydb:' || checks.entity_id AS ingredient_id,
                'flavordb' AS target_source,
                CAST(checks.entity_id AS VARCHAR) AS target_record_id,
                checks.flavordb_name AS target_name,
                'shared_id' AS method,
                'culinarydb.entity_id = flavordb.entity_id' AS evidence,
                1 AS candidate_count,
                checks.names_agree
            FROM entity_id_checks AS checks
            WHERE $verdict = 'consistent'
        )
        SELECT *, NULL::DOUBLE AS score,
            CASE WHEN candidate_count = 1 THEN 'confirmed' ELSE 'needs_review' END AS status
        FROM by_name
        UNION ALL
        SELECT ingredient_id, target_source, target_record_id, target_name, method, evidence,
            candidate_count, NULL,
            -- The IDs are trusted overall, but a pair whose names differ is still checked.
            CASE WHEN names_agree THEN 'confirmed' ELSE 'needs_review' END
        FROM by_id
        """,
        {"verdict": entity_id_verdict},
    )
    _suggest_similar_names(connection)
    _apply_decisions(connection, decisions)
    connection.execute(
        """
        CREATE TABLE recipe_ingredients AS
        SELECT
            'culinarydb:' || recipe_id AS recipe_id,
            'culinarydb:' || entity_id AS ingredient_id,
            list(DISTINCT original_name ORDER BY original_name)
                FILTER (WHERE original_name IS NOT NULL) AS original_names
        FROM stg_culinarydb_recipe_ingredients
        WHERE recipe_id IS NOT NULL AND entity_id IS NOT NULL
        GROUP BY ALL
        ORDER BY ALL
        """
    )
    connection.execute(
        """
        CREATE TABLE recipes AS
        SELECT
            'culinarydb:' || recipe.recipe_id AS recipe_id,
            recipe.title,
            recipe.source,
            recipe.cuisine,
            count(uses.ingredient_id) AS ingredient_count
        FROM stg_culinarydb_recipes AS recipe
        LEFT JOIN recipe_ingredients AS uses
            ON uses.recipe_id = 'culinarydb:' || recipe.recipe_id
        GROUP BY recipe.recipe_id, recipe.title, recipe.source, recipe.cuisine
        ORDER BY recipe.recipe_id
        """
    )
    return _summarize_ingredient_links(connection)


def _suggest_similar_names(connection: duckdb.DuckDBPyConnection) -> None:
    """Add ``suggested`` links for records that have no exact or ID link."""
    connection.execute(
        """
        INSERT INTO proposed_links
        WITH open_records AS (
            SELECT target_source, target_record_id FROM ingredient_link_targets
            EXCEPT
            SELECT target_source, target_record_id FROM proposed_links
        ),
        target_keys AS (
            -- Scientific names are left out: similar Latin names are often
            -- different species.
            SELECT target.target_source, target.target_record_id, target.target_name,
                match_key(target.match_name) AS key, target.target_name_type AS variant
            FROM ingredient_link_targets AS target
            JOIN open_records USING (target_source, target_record_id)
            WHERE target.target_name_type <> 'scientific_name'
            UNION ALL
            -- USDA-style names lead with the food: "Peppers, sweet, green, raw".
            SELECT target.target_source, target.target_record_id, target.target_name,
                leading_match_key(target.target_name), 'leading part'
            FROM ingredient_link_targets AS target
            JOIN open_records USING (target_source, target_record_id)
            WHERE target.target_name_type = 'name'
                AND leading_match_key(target.target_name) IS NOT NULL
        ),
        ingredient_keys AS (
            SELECT ingredient_id, name, name_type, match_key(name) AS key
            FROM ingredient_names
        ),
        compared AS (
            SELECT
                target.target_source,
                target.target_record_id,
                target.target_name,
                target.variant,
                target.key AS target_key,
                names.ingredient_id,
                names.name,
                names.name_type,
                jaro_winkler_similarity(target.key, names.key) AS similarity,
                length(names.key) >= 3
                    AND contains(' ' || target.key || ' ', ' ' || names.key || ' ')
                    AS contains_words
            FROM target_keys AS target
            CROSS JOIN ingredient_keys AS names
            WHERE target.key IS NOT NULL AND names.key IS NOT NULL
        ),
        scored AS (
            SELECT
                target_source,
                target_record_id,
                target_name,
                ingredient_id,
                similarity AS score,
                variant || ' "' || target_key || '" '
                    || CASE WHEN similarity >= $min_score THEN '~' ELSE 'contains' END
                    || ' ingredient ' || name_type || ' "' || name || '"' AS reason
            FROM compared
            WHERE similarity >= $min_score OR contains_words
        ),
        best AS (
            SELECT target_source, target_record_id, ingredient_id,
                min(target_name) AS target_name,
                max(score) AS score,
                arg_max(reason, score) AS reason
            FROM scored
            GROUP BY target_source, target_record_id, ingredient_id
        ),
        ranked AS (
            SELECT *, row_number() OVER (
                PARTITION BY target_source, target_record_id ORDER BY score DESC, ingredient_id
            ) AS rank
            FROM best
        )
        SELECT
            ingredient_id,
            target_source,
            target_record_id,
            target_name,
            'similar_name' AS method,
            reason AS evidence,
            count(*) OVER (PARTITION BY target_source, target_record_id) AS candidate_count,
            round(score, 4) AS score,
            'suggested' AS status
        FROM ranked
        WHERE rank <= $max_suggestions
        """,
        {"min_score": MIN_SUGGESTION_SCORE, "max_suggestions": MAX_SUGGESTIONS},
    )


def _apply_decisions(
    connection: duckdb.DuckDBPyConnection, decisions: list[dict[str, str]]
) -> None:
    """Create ``match_decisions`` and ``ingredient_links`` with decisions applied."""
    columns = ", ".join(f"{column} VARCHAR" for column in DECISION_COLUMNS)
    connection.execute(f"CREATE TABLE match_decisions ({columns})")
    if decisions:
        placeholders = ", ".join("?" for _ in DECISION_COLUMNS)
        connection.executemany(
            f"INSERT INTO match_decisions VALUES ({placeholders})",
            [[row.get(column) or None for column in DECISION_COLUMNS] for row in decisions],
        )
    connection.execute(
        """
        CREATE TABLE ingredient_links AS
        WITH records AS (
            SELECT target_source, target_record_id, min(target_name) AS target_name
            FROM ingredient_link_targets
            GROUP BY ALL
        ),
        -- An accepted pair that this build did not propose, such as a match
        -- no name rule could find, is added as a reviewed link.
        reviewed AS (
            SELECT
                decision.ingredient_id,
                decision.target_source,
                decision.target_record_id,
                records.target_name,
                'reviewed' AS method,
                'accepted by a reviewer' AS evidence,
                NULL::BIGINT AS candidate_count,
                NULL::DOUBLE AS score,
                'confirmed' AS status
            FROM match_decisions AS decision
            JOIN records USING (target_source, target_record_id)
            JOIN ingredients USING (ingredient_id)
            WHERE decision.decision = 'accept'
                AND NOT EXISTS (
                    SELECT 1 FROM proposed_links AS proposed
                    WHERE proposed.target_source = decision.target_source
                        AND proposed.target_record_id = decision.target_record_id
                        AND proposed.ingredient_id = decision.ingredient_id
                )
        ),
        links AS (
            SELECT * FROM proposed_links
            UNION ALL BY NAME
            SELECT * FROM reviewed
        )
        SELECT
            links.ingredient_id,
            links.target_source,
            links.target_record_id,
            links.target_name,
            links.method,
            links.evidence,
            links.candidate_count,
            links.score,
            decision.decision,
            CASE decision.decision
                WHEN 'accept' THEN 'confirmed'
                WHEN 'reject' THEN 'rejected'
                ELSE links.status
            END AS status
        FROM links
        LEFT JOIN match_decisions AS decision
            USING (target_source, target_record_id, ingredient_id)
        ORDER BY ALL
        """
    )
    connection.execute("DROP TABLE proposed_links")


def _summarize_ingredient_links(connection: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    # Each target record counts once, under its best outcome.
    rows = connection.execute(
        """
        WITH records AS (
            SELECT DISTINCT target_source, target_record_id FROM ingredient_link_targets
        ),
        outcomes AS (
            SELECT
                records.target_source,
                CASE
                    WHEN bool_or(links.status = 'confirmed') THEN 'confirmed'
                    WHEN bool_or(links.status = 'needs_review') THEN 'needs_review'
                    WHEN bool_or(links.status = 'suggested') THEN 'suggested'
                    ELSE 'unmatched'
                END AS outcome
            FROM records
            LEFT JOIN ingredient_links AS links USING (target_source, target_record_id)
            GROUP BY records.target_source, records.target_record_id
        )
        SELECT target_source, outcome, count(*) FROM outcomes GROUP BY ALL ORDER BY ALL
        """
    ).fetchall()
    records: dict[str, dict[str, int]] = {}
    for target_source, outcome, count in rows:
        records.setdefault(
            target_source, {"confirmed": 0, "needs_review": 0, "suggested": 0, "unmatched": 0}
        )
        records[target_source][outcome] = count
    covered = connection.execute(
        "SELECT target_source, count(DISTINCT ingredient_id) FROM ingredient_links "
        "WHERE status = 'confirmed' GROUP BY ALL ORDER BY ALL"
    ).fetchall()
    applied = connection.execute(
        """
        SELECT count(*) FROM match_decisions AS decision
        WHERE EXISTS (
            SELECT 1 FROM ingredient_links AS link
            WHERE link.target_source = decision.target_source
                AND link.target_record_id = decision.target_record_id
                AND link.ingredient_id = decision.ingredient_id
        )
        """
    ).fetchall()[0][0]
    decisions = count_rows(connection, "match_decisions")
    unknown = connection.execute(
        "SELECT count(*) FROM recipe_ingredients "
        "WHERE ingredient_id NOT IN (SELECT ingredient_id FROM ingredients)"
    ).fetchall()[0][0]
    return {
        "ingredient_count": count_rows(connection, "ingredients"),
        "recipe_count": count_rows(connection, "recipes"),
        "target_records_by_outcome": records,
        "ingredients_with_confirmed_link": dict(covered),
        # A stale decision names a record or ingredient missing from this build,
        # for example because its source run is not loaded. It is kept, not lost.
        "match_decisions": {"applied": applied, "stale": decisions - applied},
        "suggestion_settings": {
            "min_score": MIN_SUGGESTION_SCORE,
            "max_per_record": MAX_SUGGESTIONS,
        },
        "recipe_ingredients_without_ingredient": unknown,
    }


def count_rows(connection: duckdb.DuckDBPyConnection, table: str) -> int:
    """Count a table's rows, reading the whole result.

    DuckDB 2 treats a query as unfinished until every row is read, and then
    refuses some later calls on the connection, so avoid ``fetchone()``.
    """
    return connection.execute(f'SELECT count(*) FROM "{table}"').fetchall()[0][0]
