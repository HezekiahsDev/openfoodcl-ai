"""Link records across sources inside a warehouse build.

Every link records how it was made (``method``), what supports it
(``evidence``) and its ``status``:

- ``confirmed``: the shared identifier matches and the names agree.
- ``needs_review``: the identifier matches but the names disagree, which can
  mean a wrong identifier in one source. It is not treated as confirmed.
- ``not_looked_up``: the target source has not been queried for this record.
- ``not_found_in_target``: the target source was queried and has no record.
- ``not_staged``: the target record exists upstream but isn't in the staged run.

This module links molecules by shared identifiers and checks whether
CulinaryDB and FlavorDB use the same entity IDs. Ingredient matching by name
comes later.
"""

from typing import Any

import duckdb

from openfoodcl_ai.normalization.names import normalize_name, split_synonyms

# The CulinaryDB and FlavorDB entity IDs are treated as the same identifier
# only when enough shared IDs exist and nearly all of them name the same thing.
MIN_ENTITY_OVERLAP = 20
MIN_ENTITY_AGREEMENT = 0.95


def build_molecule_tables(connection: duckdb.DuckDBPyConnection) -> dict[str, Any]:
    """Create ``molecules`` and ``molecule_links`` and return their summary."""
    connection.create_function("normalize_name", normalize_name, ["VARCHAR"], "VARCHAR")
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


def count_rows(connection: duckdb.DuckDBPyConnection, table: str) -> int:
    """Count a table's rows, reading the whole result.

    DuckDB 2 treats a query as unfinished until every row is read, and then
    refuses some later calls on the connection, so avoid ``fetchone()``.
    """
    return connection.execute(f'SELECT count(*) FROM "{table}"').fetchall()[0][0]
