# OpenFoodCL AI Architecture

## 1. Purpose and status

This document describes the intended architecture for the OpenFoodCL AI MVP: a
local-first application for exploring additive patterns and evidence-gated
whole-food alternatives across six additive-role groups.

The repository includes an Open Food Facts category importer, normalization,
coarse E-number role classification, versioned local JSON snapshots,
curated-data loading, a role-filtered Streamlit product-browsing view, and
bounded USDA FoodData Central search/staging. Cross-source analysis,
role-specific candidate generation, and scheduled refresh remain planned.

## 2. Architectural principles

- **Local-first:** the MVP should work on a personal computer without a GPU or
  hosted database.
- **Batch data, interactive app:** ingest and transform source data separately
  from UI requests.
- **Traceability:** retain source IDs, versions, retrieval dates, and
  transformation metadata for displayed facts.
- **Fail safely:** validate data before publishing; preserve the last
  known-good dataset when a refresh fails.
- **Explicit uncertainty:** missing, invalid, unavailable, and zero values are
  distinct states.
- **Interpretable recommendations:** show evidence and enforce constraints;
  do not overstate similarity as sensory or health equivalence.
- **Source-term compliance:** each dataset is reviewed for its license,
  attribution, API, and retention requirements before use.

## 3. System context

```text
 USDA FoodData Central     Open Food Facts     (FlavorDB, FooDB, CulinaryDB, PubChem)  --- more to come
          │                      │                          │
          └──────────────────────┴──────────────────────────┘
                                     │
                      Category source adapters
                                     │
                      Raw snapshots + manifests
                                     │
                  Schema validation and staging
                                     │
               Normalization and entity resolution
                                     │
                 Quality checks and curated tables
                       ┌─────────────┴─────────────┐
                       │                           │
                 Analytics tables          Recommendation engine
                       │                           │
                       └─────────────┬─────────────┘
                                     │
                              Streamlit UI
```

External sources are read-only inputs. The MVP does not write data back to
those sources and should not require user accounts or personal/health data.

## 4. Component responsibilities

### 4.1 Source adapters — `src/openfoodcl_ai/ingestion/`

One adapter per source is responsible for:

- Fetching a bounded query or documented source file.
- Respecting source identifiers, rate limits, and attribution requirements.
- Saving source responses or files where retention is permitted.
- Recording retrieval time, source/version, query scope, record count, and
  checksum in a manifest.
- Reporting network, authentication, rate-limit, and schema errors explicitly.

The Open Food Facts adapter queries six configured product categories through
Search-a-licious, Open Food Facts' search service, one bounded page per
category: NOVA group 4 products in the category, most-scanned first. The older
v2 search API now refuses anonymous clients. The index has no `en:seasonings`
tag, so "seasonings" means condiments that aren't sauces. Raw responses are
kept as received; Search-a-licious field names (`additives`, `categories`) are
renamed to the product API's (`additives_tags`, `categories_tags`) only when
normalized. The importer still checks NOVA group 4 locally and spaces requests
to respect search rate limits.
The USDA FoodData Central adapter requires `FDC_API_KEY`, searches Foundation
and SR Legacy records in bounded queries, and writes raw responses plus
validated source-shaped records to staging. It does not yet match records to
Open Food Facts products or publish curated nutrition data. FlavorDB's official
FAQ describes per-entity and molecule JSON downloads under CC BY-NC-SA 3.0.
Its offline importer stages manually downloaded entity and molecule JSON with
attribution and share-alike metadata; it makes no FlavorDB network requests.
The CulinaryDB importer reads the manually downloaded release zip (four CSV
files of recipes, ingredients, compound ingredients and recipe-ingredient
links) in memory, validates its IDs, and stages each table as JSON Lines.
The PubChem lookup takes the PubChem IDs from staged FlavorDB runs and fetches
their computed properties in batches, within PubChem's published request
limits.
The molecule export format is undocumented and unchecked against a real file. No bulk API
has been confirmed. The supplied FooDB API documentation describes Food,
Compound, and Content queries requiring an API key and identifies a Food report
endpoint. An unauthenticated request to that endpoint returned HTTP 403; the
official documentation and downloads pages are also inaccessible here. The
Food-table adapter stages bounded, source-shaped records from the supplied API
response format or offline API-response JSON files. Neither has been run
against the live service or a downloaded source file. FooDB's credential scope,
bulk-download contents, and data license remain unverified, so live retrieval
and redistribution are blocked pending license review. Compound and Content
table routes are not implemented. The offline release importer
(`foodb_csv.py`) reads either the CSV release or the JSON release through
DuckDB, keeping JSON records unchanged.

### 4.2 Normalization and quality — `src/openfoodcl_ai/normalization/`

This layer converts source-shaped records into consistent internal fields. It
normalizes ingredient names and nutrient units, preserves original values,
records entity-match status, and produces quality reports. Ambiguous matches
remain reviewable; they are not silently promoted to confirmed matches.

`names.py` gives the comparison form of a name (case, accents, separators and
punctuation removed) without replacing the source's own name. `matching.py`
runs inside each warehouse build: it links FlavorDB molecules to PubChem and
FooDB compounds by shared ID, giving each link a method, evidence and status
(`confirmed`, `needs_review` when IDs match but names don't, `not_looked_up`,
`not_found_in_target` or `not_staged`), and compares names wherever CulinaryDB
and FlavorDB share an entity ID. Their IDs count as the same only when at least
20 shared IDs exist and at least 95% of them name the same ingredient.

`matching.py` also builds the shared ingredient list from CulinaryDB, whose
ingredients and compound ingredients get stable IDs (`culinarydb:<entity_id>`)
and whose names and synonyms are indexed in `ingredient_names`. Foods from
FlavorDB, FooDB (name and scientific name) and USDA are linked to it by exact
cleaned name: one candidate gives a `confirmed` link, several give one
`needs_review` link each. FlavorDB entities are linked by entity ID as well,
but only after the entity-ID check reports "consistent". Recipes and their
ingredients are carried into `recipes` and `recipe_ingredients`.

Records left without an exact or ID link get up to three `suggested` links,
ranked by Jaro-Winkler similarity of a looser match key (plurals reduced,
bracketed text dropped, and for USDA-style names also the part before the
first comma), or found when an ingredient's name appears as whole words in the
record's name. `decisions.py` reads reviewers' decisions from
`config/match_decisions.csv`, which is versioned in git; each build applies
them, so accepted links become `confirmed` and rejected ones `rejected`, and
records which decisions file (by checksum) it used. Reviewers work from a CSV
queue exported from the active version and record it back with
`record-decisions`.

`storage/quality.py` writes a quality report for every warehouse version
(`<version>.quality.json`): unmatched records per source, missing values in
each staging table's key columns, rule-based invalid-value checks and repeated
keys, each with a count and example keys. The report changes no data and
doesn't stop a build; only the unique-key checks in the builder do. The build
manifest carries the report's summary, and the `quality` command prints the
active version's report.

Additive tags are grouped into six coarse E-number ranges: colorants
(E100-E199), preservatives (E200-E299), antioxidants/acidity regulators
(E300-E399), emulsifiers/thickeners (E400-E499), flavor enhancers (E600-E699),
and intense sweeteners (E950-E969). This is a role proxy only; it does not
establish that an additive is synthetic, unsafe, or used for one exact function.

### 4.3 Storage — `src/openfoodcl_ai/storage/`

The bounded product dataset uses versioned JSON files for transparent
inspection and simple local operation. Cross-source work uses a curated DuckDB
warehouse (`storage/warehouse.py`): each build loads the latest successful
staged run of every source into one versioned DuckDB file, records which runs
and licenses it used in a `source_runs` table, checks unique keys, and only
then switches the `warehouse_latest.json` pointer. DuckDB runs inside the
Python process, so there is no database server. Storage is divided into:

- **Raw:** retained source snapshots, unchanged where permitted.
- **Staged:** parsed source records after schema checks.
- **Curated:** normalized app-ready records with provenance and quality flags.

The app reads a selected curated version. Publishing a refresh should be
atomic: build and validate a new version, then switch the active version only
after required checks pass.

### 4.4 Analytics — `src/openfoodcl_ai/analytics/`

This layer computes descriptive summaries for the UI, such as product
coverage, available nutrient distributions, and ingredient-pairing counts.
Analytics should disclose coverage and avoid implying causal or clinical
conclusions.

`category_roles.py` describes the Open Food Facts sample by category and
additive role. Each category, plus an "all" group that counts each product
once, gets the share of products with each role and a 95% Wilson interval.
Products with neither additive tags nor an ingredient list have unknown
additives and are left out of the shares. Each group also gets its coverage
and an evidence level (`complete`, `partial` or `limited`), and the report
lists the most common tags in each role and outside the six roles. It works on
the same product records the app loads, so it needs no warehouse build;
`ui/analysis.py` turns it into display rows.

### 4.5 Recommendation — `src/openfoodcl_ai/recommendation/`

The intended role-based recommendation flow:

1. Resolve a product and a supported additive role.
2. Retrieve candidate ingredients from role-specific curated reference data.
3. Filter candidates using available dietary exclusions and user constraints.
4. Generate a candidate only if the role has sufficient data for a meaningful
   and testable objective.
5. Independently validate all hard constraints before returning a result.

The first implementation may use deterministic ranking and constrained
optimization. Word embeddings are optional; they should be introduced only if
available data supports a useful, testable improvement. Insufficient evidence
or infeasible constraints produce an explicit no-result state. Preservation
role support must not give use levels or storage guidance, or claim microbial
control or shelf-life performance.

### 4.6 User interface — `app.py` and `src/openfoodcl_ai/ui/`

Streamlit is the initial presentation layer. It should:

- Read curated data and call recommendation functions.
- Display the dataset version/freshness and source-backed evidence.
- Distinguish estimates, missing data, and unavailable comparisons.
- Explain failed loads, infeasible constraints, and no-match outcomes.
- State that role classifications are coarse proxies and generated blends are
  experimental, not validated for health, allergen safety, sensory equivalence,
  preservation, or shelf life.

The UI must not perform full source downloads or long-running ETL during page
rendering.

## 5. Data flow and publication

```text
Fetch → Record manifest → Stage → Validate → Normalize/match
      → Quality report → Curate version → Validate result → Publish
```

Each run should have a unique run/version identifier. Validation should cover
expected columns, field types, required identifiers, invalid ranges, duplicate
records, and minimum usable coverage. A failed stage stops publication and
leaves the active curated version unchanged.

Curated records should retain, where available:

- Internal ID and original source ID.
- Source name, source record reference, source version/retrieval time.
- Original and normalized names.
- Nutrient values, canonical/source units, and serving basis.
- Allergen/dietary metadata and provenance.
- Additive tags, role proxy counts, and matched product categories.
- Flavor/pairing data and provenance.
- Entity match status/confidence and quality flags.

Never use missing nutrition as zero. Comparisons are only valid when
measurement units and serving bases are compatible.

## 6. Runtime and deployment

### MVP

- One Python environment.
- Streamlit UI process.
- Versioned local JSON snapshots for the bounded product sample.
- Manual data refresh initiated separately from the UI.
- No GPU, backend API, Redis, cloud warehouse, or vector database required.

A single VPS can host the MVP: Streamlit as a system service behind an HTTPS
reverse proxy, reading curated snapshots from local disk. See
[DEPLOYMENT.md](docs/DEPLOYMENT.md), which also covers what each source's
license allows on a hosted site.

### Possible future evolution

If usage or data volume outgrows the local-first design, evaluate a separately
deployed API, managed database/object storage, caching, and automated
horizontal scaling. Make those changes in response to measured bottlenecks;
they are not MVP requirements.

## 7. Operational and security considerations

- Keep credentials out of the repository; use environment configuration or a
  secrets manager if a source requires a key.
- Do not commit raw or derived data. Review source terms before storing or
  redistributing any dataset.
- Respect API request limits and identify the client where required.
- Log run IDs, source, status, counts, and errors without logging secrets or
  unnecessary user input.
- Do not include personal or health data in the MVP.
- Scheduled refreshes are a later operational step; they must alert on failure
  and must not publish incomplete data.

## 8. Key decisions and open questions

| Topic                  | Current direction                         | To resolve                                                                       |
| ---------------------- | ----------------------------------------- | -------------------------------------------------------------------------------- |
| Application UI         | Streamlit                                 | Reassess only if measured UX or traffic needs demand it                          |
| Local analytics        | Versioned JSON for products; DuckDB warehouse for cross-source data | Move the app to the warehouse when category and role analysis needs it |
| Initial dynamic source | Open Food Facts category search (Search-a-licious) | Verify category coverage; revisit if Search-a-licious changes its query fields |
| Nutrition reference    | USDA FoodData Central                     | Add FDC ID matching and curated nutrient normalization after review              |
| Flavor/pairing data    | Optional                                  | Verify source coverage, license, attribution, and reuse rights                   |
| Recommendation method  | Transparent ranking plus hard constraints | Establish test fixtures and minimum evidence thresholds                          |
| Refresh orchestration  | Manual first                              | Add a scheduler only after refresh reliability is demonstrated                   |
| Target definitions     | Six E-number role proxies                 | Build reviewed candidate evidence for each role; do not infer safety from a role |

## 9. Related documents

- [Product Requirements Document](docs/PRD.md)
- [Software Requirements Specification](docs/SRS.md)
- [Project setup and data workflow](README.md)
- [Data source import details](docs/DATA_SOURCES.md)
- [Deploying to a VPS](docs/DEPLOYMENT.md)
