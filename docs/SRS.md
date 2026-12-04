# Software Requirements Specification

## 1. Introduction

### 1.1 Purpose

This specification defines the initial software requirements for OpenFoodCL AI, described in [PRD.md](./PRD.md). The initial release is a CPU-friendly, local-first web application for exploring processed products and additive roles across six broad functional groups. It is not a validated food formulation, medical, or food-safety system.

### 1.2 Scope

The software ingests permitted product and ingredient data; normalizes records; classifies observed additive tags into coarse, documented E-number ranges; and displays product analysis, evidence-backed candidate ideas, provenance, and limitations. Candidate generation is conditional on adequate role-specific data and safety constraints.

### 1.3 Terms

- **Target:** A supported processed product or additive functional role selected for exploration.
- **Candidate ingredient:** An ingredient eligible for a generated blend under the available metadata and user constraints.
- **Blend:** A proposed set of ingredients and quantities; not a validated commercial formulation.
- **Role proxy:** A coarse additive grouping inferred from an E-number range; it does not prove an additive's origin, safety, or exact use.
- **Provenance:** Source identity, version/date, record reference, and any transformation relevant to a displayed value.
- **Hard constraint:** A user-selected requirement that must be met, such as a sodium ceiling or excluded allergen.

## 2. Overall description

### 2.1 User classes

- **Explorer:** Generates blends and reviews ingredient, nutrition, and matching evidence.
- **Maintainer:** Configures data sources, executes refreshes, reviews data-quality reports, and publishes supported dataset versions.

### 2.2 Operating environment

- Python application, initially deployable locally on a CPU-only computer.
- Streamlit UI; versioned JSON for the initial bounded dataset, with DuckDB
  and/or Parquet available if later data volume warrants them.
- Pandas or Polars for transformations; SciPy may be used for constrained optimization.
- No GPU is required for the MVP.
- Exact package versions and supported Python version are to be fixed in the implementation repository.

### 2.3 Design constraints

- Source data must not be used or redistributed until its license, attribution, and access terms are reviewed.
- Open Food Facts and other sources may impose attribution, share-alike, rate-limit, or API requirements; these must be honored.
- Recipe datasets are optional until permitted use is established. Candidate sources not yet implemented (Pyrfume, Recipe1M+, Food.com, Google Patents Public Data, Google Knowledge Graph Search API) are listed in `config/data_sources.toml` with `ingestion_status = "planned_not_implemented"` and their unchecked terms. “Free to access” does not by itself mean unrestricted or commercially reusable.
- Missing, stale, or unmatched data must remain distinguishable from measured zero values.
- An E-number range may indicate a broad additive class, but shall not alone be used to infer that a substance is synthetic, unsafe, or suitable for a particular replacement.
- A model score is not a sensory equivalence, health outcome, regulatory status, or safety result.

### 2.4 Assumptions and dependencies

- Source schemas and endpoints may change; each importer must validate expected fields.
- Nutrition comparisons are only valid when serving basis and units are comparable.
- Candidate eligibility depends on the completeness and reliability of ingredient, dietary, and allergen metadata.
- Users understand that generated blends require their own taste testing and suitability checks.

## 3. System context and data flow

1. **Acquire:** Download permitted static reference data and query supported dynamic sources.
2. **Stage:** Preserve raw source snapshots or references, retrieval timestamps, and source versions.
3. **Validate and transform:** Check schema, normalize units and names, resolve entities, and produce quality reports.
4. **Publish:** Expose a versioned analytical dataset to the app only after validation succeeds.
5. **Recommend:** Filter candidates, rank them with available evidence, and solve for blend quantities under hard constraints.
6. **Present:** Display results, provenance, uncertainty, and limitations.

Static scientific/reference data may be refreshed manually or periodically. Dynamic product data may be refreshed on demand or on a schedule. Refresh cadence is configurable and must not be represented as real-time unless the source and system support it.

## 4. Functional requirements

### 4.1 Data source management

- **FR-001:** The system shall maintain a source register containing source name, source URL or access method, license/terms reference, attribution obligations, retrieval date, and intended use.
- **FR-002:** Each ingestion run shall record its start/end time, source version or retrieval date, record counts, validation outcome, and actionable error details.
- **FR-003:** The system shall validate required fields and data types before publishing a dataset.
- **FR-004:** A failed or incomplete refresh shall not silently replace the last known-good published dataset.
- **FR-005:** The system shall preserve source identifiers and raw source values needed to trace transformed records.
- **FR-006:** The system shall distinguish unavailable, missing, invalid, and measured-zero values.
- **FR-007:** The system shall allow supported data sources to be refreshed manually; scheduled refresh is optional for local deployments.

### 4.2 Cleaning and entity resolution

- **FR-008:** The system shall normalize ingredient/product text for matching while retaining original names.
- **FR-009:** The system shall normalize nutrient values to declared canonical units and retain source units and conversion metadata.
- **FR-010:** The system shall associate cross-source ingredient matches with a match method and confidence/status.
- **FR-011:** The system shall route ambiguous or low-confidence matches to a reviewable state rather than treating them as confirmed.
- **FR-012:** The system shall produce a quality report containing unmatched records, missingness, invalid values, and duplicate counts.
- **FR-013:** The system shall retain the basis for ingredient eligibility and functional-role labels, including source or curator and definition.

### 4.3 Candidate generation

- **FR-014:** The system shall support the configured additive-role groups: colorants, preservatives, antioxidants/acidity regulators, emulsifiers/thickeners, flavor enhancers, and intense sweeteners.
- **FR-015:** The system shall label the evidence and classification basis for each candidate and additive-role mapping.
- **FR-016:** The system shall return candidate recipes only when role-specific candidate and constraint data are available; otherwise it shall show a no-evidence state.
- **FR-017:** The system shall not infer a replacement formula from an additive tag or role proxy alone.
- **FR-018:** The system shall not calculate preservative use levels, give shelf-life or storage instructions, or claim that a candidate controls microbial growth.
- **FR-019:** Users shall be able to apply supported dietary exclusions and relevant numeric constraints for eligible roles.
- **FR-020:** The system shall filter ineligible candidates before ranking and optimization.
- **FR-021:** The system shall expose recommendation signals and evidence coverage; similarity shall not be described as proof of sensory or functional equivalence.
- **FR-022:** The system shall return a clear no-result or infeasible-constraint state when a supported blend cannot be calculated.
- **FR-023:** Generated quantities shall be non-negative and sum to the requested batch size within a documented numeric tolerance.
- **FR-024:** The optimizer shall enforce all configured hard constraints and shall not substitute missing nutrient values with zero.
- **FR-025:** The system shall attach a generation timestamp, data version, method/version, constraint summary, and evidence references to each result.

### 4.4 Recipe details and comparisons

- **FR-026:** The result shall show ingredient names, quantities in supported units, preparation guidance, and applicable caveats.
- **FR-027:** Preparation guidance shall come from curated rules or reviewed content; the system shall not invent food-safety, preservation, or shelf-life instructions.
- **FR-028:** The system shall show source and serving basis for each nutrient comparison.
- **FR-029:** The system shall suppress a direct comparison when the target and blend lack sufficiently comparable data, and explain why.
- **FR-030:** The system shall not claim that a blend prevents disease, is medically appropriate, is allergen-safe, or is commercially shelf-stable.
- **FR-031:** The system shall identify generated blends as experimental suggestions requiring sensory and suitability testing.

### 4.5 User interface and analytics

- **FR-032:** The UI shall provide a substitute-generation workflow, a result/evidence view, and an ingredient/product exploration view.
- **FR-033:** The UI shall show data freshness and whether results are based on complete, partial, or limited evidence.
- **FR-034:** The UI shall use explicit labels for estimates, unavailable data, and user-imposed constraints.
- **FR-035:** The UI shall provide an actionable explanation when generation, data loading, or refresh fails.
- **FR-036:** The exploratory dashboard shall distinguish descriptive analysis from causal or health claims.

### 4.6 Feedback

- **FR-037:** The UI may allow users to mark a suggestion as useful, unsuitable, or incorrect.
- **FR-038:** If feedback is stored, the system shall disclose what is collected and where it is stored; the initial local-first release shall not transmit feedback to a third party without explicit configuration and notice.

### 4.7 Additive-role classification and category analysis

- **FR-039:** The system shall support the six configured additive-role groups and retain their versioned mapping definitions.
- **FR-040:** The system shall preserve source additive tags and record the E-number range used for each role proxy.
- **FR-041:** The UI shall not label an additive as synthetic, unsafe, or harmful solely from its E-number range.
- **FR-042:** Users shall be able to filter the imported product sample by matched category and additive-role proxy.
- **FR-043:** Products returned by multiple category queries shall be deduplicated by source product identifier while retaining all matched query categories.
- **FR-044:** The importer shall use documented category filters, request only required fields, cap page size, and respect source API rate limits.
- **FR-081:** The system shall report, for each matched category and for all categories with each product counted once, the share of products containing each additive role, with the counts and a 95% confidence interval.
- **FR-082:** Products with neither additive tags nor an ingredient list shall be reported as having unknown additive data and left out of role shares, not counted as having no additives.
- **FR-083:** Each category shall be given its additive data coverage and an evidence level: `complete` (every product has additive data, at least 30 products), `partial` (at least 80% do) or `limited` (otherwise).
- **FR-084:** The analysis shall list the most common additive tags in each role and outside the six roles, and shall be labelled as descriptive of the imported sample only, with no health or causal claims.

### 4.8 USDA FoodData Central ingestion

- **FR-045:** The USDA FoodData Central importer shall read its API key from the `FDC_API_KEY` environment variable and shall not persist the key in manifests or staged data.
- **FR-046:** The USDA FoodData Central importer shall make bounded searches of Foundation and SR Legacy records, preserve FDC identifiers and source nutrient fields, and stage results without silently matching them to Open Food Facts products.

### 4.9 FooDB ingestion

- **FR-047:** The FooDB importer shall read its API key from the `FOODB_API_KEY` environment variable and shall not persist the key in manifests or staged data.
- **FR-048:** The initial FooDB importer shall limit each run to five food-name queries, retrieve only the first page, validate food identifiers and names, and preserve source-shaped Food-table records.
- **FR-049:** The system shall not publish or redistribute FooDB data until the source's data license and retention terms have been verified.
- **FR-054:** The FooDB importer shall accept local JSON files in the documented API response format, validate the response status and Food-table records, and stage them without API credentials or network requests.
- **FR-055:** The FooDB CSV importer shall read a locally extracted FooDB CSV release without network requests, stage only user-selected compounds (at most 200 per run), their compound-type Content rows, and the foods those rows reference, keep every value as original text with blank cells as null, fail on missing files or required columns, and record input checksums and a quality summary (missing compounds, blank amounts and units, duplicate food-compound pairs, unit and citation-type counts) in its manifest.
- **FR-056:** The FooDB release importer shall also read a locally extracted JSON release (`Compound.json`, `Content.json`, `Food.json`, each a JSON array or one object per line) with the same selection, limits and quality summary as FR-055, keep JSON values unchanged, compare identifiers as trimmed text, and fail on missing files, missing keys or unreadable JSON.

### 4.10 FlavorDB ingestion

- **FR-050:** The FlavorDB importer shall accept user-selected JSON exports downloaded from individual official entity pages or molecule panels and shall not make automated network requests or crawl FlavorDB.
- **FR-051:** The importer shall validate entity and molecule identifiers and names, preserve the source-shaped entity export, and record its entity URL, attribution, and license.
- **FR-052:** FlavorDB data shall be marked CC BY-NC-SA 3.0 and non-commercial only; attribution and share-alike requirements shall remain visible in staged records and manifests.
- **FR-057:** The FlavorDB importer shall treat a JSON object with `entity_id` as an entity export and one with `pubchem_id` and no `entity_id` as a molecule export, reject other objects and molecules repeated across input files, and mark molecule records as having no documented source URL and an unverified export schema.
- **FR-053:** Where a FlavorDB molecule export includes an upstream FooDB identifier, the importer shall preserve a link to that specific FooDB compound record without implying that all FlavorDB data originated from FooDB.

### 4.11 CulinaryDB ingestion

- **FR-058:** The CulinaryDB importer shall read a manually downloaded release zip, or a folder of its four CSV files, without network requests or extracting the zip to disk, and shall stage the recipe, ingredient, compound-ingredient and recipe-ingredient tables with their original column names and text values.
- **FR-059:** The importer shall fail on a missing file or column, a malformed row, a non-numeric ID, a repeated recipe or entity ID, or an entity ID shared by ingredients and compound ingredients; it shall count unknown references, recipes without ingredients and repeated recipe–entity pairs in the manifest's quality report.
- **FR-060:** CulinaryDB data shall be marked CC BY-NC-SA 3.0 and non-commercial only in staged output and manifests, and the importer shall not link CulinaryDB entity IDs to FlavorDB until their equivalence has been verified.

### 4.12 PubChem lookup

- **FR-061:** The PubChem lookup shall collect PubChem CIDs from staged FlavorDB runs or take them directly, request a fixed set of computed properties from PUG-REST in batches of at most 100 CIDs, and limit each run to 1,000 CIDs.
- **FR-062:** The lookup shall send at most one request per second, record PubChem's throttling header for every request, back off when PubChem reports heavy load, retry HTTP 503 a bounded number of times, and stop when PubChem reports the client over its limit.
- **FR-063:** The lookup shall preserve raw responses, stage each CID with its properties as returned, its PubChem record link and its FlavorDB context, and report missing CIDs and title–name mismatches in the manifest without treating a missing CID as an error.

### 4.13 Curated warehouse

- **FR-064:** The warehouse builder shall load the latest staged run of each source whose manifest reports `validation_status: passed`, record each run's source, run ID and license in the warehouse, and create every staging table even when a source has no run.
- **FR-065:** The builder shall take a run's license from its manifest, or from the source register when the manifest has none, and shall report when the source register cannot be found.
- **FR-066:** The builder shall check unique keys before publishing, publish a new version only after its database file is complete, and leave the active version unchanged when a build fails.

### 4.14 Cross-source linking

- **FR-067:** Each warehouse build shall link FlavorDB molecules to PubChem compounds and FooDB compounds by shared identifier, recording for each link its method, evidence, both source names and a status: `confirmed`, `needs_review` (identifiers match but names disagree), `not_looked_up`, `not_found_in_target` or `not_staged`.
- **FR-068:** A link whose identifiers match but whose names disagree shall not be treated as confirmed.
- **FR-069:** Each build shall compare names wherever CulinaryDB and FlavorDB use the same entity ID and report a verdict; the IDs shall be treated as the same only when at least 20 shared IDs exist and at least 95% of them name the same ingredient by name or synonym.
- **FR-070:** Each build shall create one shared ingredient list from CulinaryDB's ingredients and compound ingredients, with identifiers derived from CulinaryDB's entity IDs so they stay the same across rebuilds of the same release, and shall index every cleaned name and synonym.
- **FR-071:** Each build shall link FlavorDB entities, FooDB foods (name and scientific name) and USDA foods to the ingredient list when a cleaned name matches exactly, recording the method and the names that matched. A name that matches one ingredient shall be `confirmed`; a name that matches several shall produce one `needs_review` link per candidate.
- **FR-072:** FlavorDB entities shall be linked by entity ID only when the entity-ID verdict is "consistent", and a shared-ID pair whose names disagree shall stay `needs_review`.
- **FR-073:** Each build shall load CulinaryDB recipes and their ingredients, keeping one row per recipe and ingredient with the original names used, and shall report recipe ingredients that are missing from the ingredient list.
- **FR-074:** The build manifest shall count, for each source, the records with a confirmed link, the records needing review and the unmatched records.
- **FR-075:** Each build shall give records with no exact or shared-ID link up to three `suggested` links to similar ingredient names, with the similarity score and the names compared, and shall never confirm a suggestion without a reviewer's decision.
- **FR-076:** Reviewers' decisions shall be stored in a versioned file, `config/match_decisions.csv`, one accept or reject per record and ingredient pair. A build shall reject a decisions file with invalid values or repeated pairs.
- **FR-077:** Each build shall apply the decisions: an accepted link shall be `confirmed`, a rejected link `rejected`, and an accepted pair the build did not propose shall be added as a reviewed link. Decisions that refer to records or ingredients not in the build shall be kept and reported as stale, and the manifest shall record the decisions file's checksum.
- **FR-078:** The system shall export the active version's undecided links to a CSV review queue, excluding records that already have a confirmed link, and shall merge a filled-in queue into the decisions file without changing it when the queue is invalid.
- **FR-079:** Each warehouse build shall write a quality report (FR-012) next to its manifest, giving for each finding a count and example keys: unmatched FlavorDB, FooDB and USDA records per source; missing (null or blank) values in each staging table's key columns; invalid values from rule checks (out-of-range or non-positive identifiers, negative or non-numeric amounts, minimums above maximums, PubChem compounds without a title or valid molecular weight, references to missing recipes, foods or ingredients, recipes without ingredients, names with nothing left after cleaning); and keys that repeat without stopping the build.
- **FR-080:** The quality report shall not change any value or stop a build; the build manifest shall carry its summary, and the system shall print the active version's report on request.

## 5. External interface requirements

### 5.1 User interface

- Web UI shall work on common desktop browser sizes and remain usable on smaller screens.
- Controls shall have clear labels, units, validation, and accessible text alternatives for charts.
- Hard-constraint violations shall be prevented or surfaced before generation.

### 5.2 Data interfaces

- Importers shall use documented file formats or source APIs and validate source response status and schema.
- API credentials, if later required, shall be provided through environment configuration or a secrets manager, never committed to source control.
- Importers shall respect source rate limits and attribution requirements.

### 5.3 Internal interfaces

- Data-processing, candidate-ranking, optimization, and UI layers shall have explicit inputs and outputs so they can be tested independently.
- Recommendation results shall include machine-readable ingredient quantities, constraint checks, provenance, and warnings.

## 6. Non-functional requirements

### 6.1 Correctness and reliability

- **NFR-001:** Published data shall be immutable/versioned for a given application run.
- **NFR-002:** Failed data refreshes shall preserve the previously published dataset and report the failure.
- **NFR-003:** For each generated blend, automated checks shall verify quantity sum, non-negativity, sodium ceiling, and exclusions before display.
- **NFR-004:** The application shall not silently swallow ingestion, solver, or data validation errors.

### 6.2 Performance

- **NFR-005:** On the target local environment, generation from an already-loaded dataset should complete within 3 seconds for the configured MVP ingredient catalogue under normal conditions.
- **NFR-006:** Large source data shall be filtered/projected during ingestion where practical; the app shall not require loading an entire global product dump into memory.
- Performance targets shall be measured and revised from observed data, not treated as claims about unspecified hardware.

### 6.3 Usability and accessibility

- **NFR-007:** A first-time user shall be able to complete a basic generation without command-line interaction.
- **NFR-008:** Core information shall not be communicated by color alone.
- **NFR-009:** Units, data limitations, dietary metadata coverage, and non-validation status shall be visible at the point of use.

### 6.4 Maintainability and reproducibility

- **NFR-010:** Ingestion and transformation steps shall be repeatable from documented configuration.
- **NFR-011:** Data schema and transformation changes shall be version-controlled and covered by tests.
- **NFR-012:** Randomized model steps, if any, shall use a recorded seed for reproducibility.
- **NFR-013:** The project shall document setup, data-source terms, refresh procedure, and known limitations.

### 6.5 Privacy and security

- **NFR-014:** The MVP shall not require personal or health data.
- **NFR-015:** User input shall be processed locally unless a hosted deployment explicitly documents otherwise.
- **NFR-016:** Logs shall not include secrets or unnecessary user-provided data.

## 7. Data requirements

Each normalized record should retain, where available:

- Stable internal identifier and original source identifier.
- Source name, source record reference, retrieval/version date.
- Original and normalized name.
- Nutrient value, canonical unit, source unit, and serving basis.
- Allergen/dietary metadata and its provenance.
- Flavor or functional-role descriptors and their provenance.
- Entity-match status/confidence.
- Quality flags and missingness indicators.

The implementation must not assume that every source contains all listed fields. Missing fields are represented explicitly.

## 8. Recommendation and optimization behavior

The recommendation pipeline shall:

1. Resolve the requested target against supported target data.
2. Apply dietary exclusions and ingredient eligibility rules.
3. Rank remaining ingredients using available, documented evidence.
4. Calculate quantities subject to total batch, sodium, and configured intensity constraints.
5. Validate all hard constraints after solving.
6. Return a result only if validation passes; otherwise return a meaningful infeasible/no-evidence message.

Word2Vec, flavor-molecule similarity, or any single model is an implementation option, not a required claim of capability. The MVP may use transparent deterministic ranking if source coverage is insufficient for robust ML.

## 9. Error handling

The system shall distinguish at least:

- Source unavailable or rate-limited.
- Invalid or changed source schema.
- Dataset validation failure.
- Insufficient evidence or no candidate match.
- Infeasible user constraints.
- Optimization failure.
- UI or storage failure.

Each error shall be logged with enough diagnostic context for maintainers while avoiding secrets and unnecessary user data. The UI shall not present an error as a valid recommendation.

## 10. Acceptance criteria

The MVP is acceptable when:

1. A user can inspect products and additive-role summaries for the configured multi-category dataset.
2. A valid generated blend sums to the requested batch size within the documented tolerance.
3. Automated tests cover the six role ranges, unknown tags, and cross-category product de-duplication.
4. The UI makes clear that role ranges do not prove an additive is synthetic or unsafe.
5. Candidate generation returns no result when role-specific evidence is missing.
6. Preservation-role results do not include use levels, storage advice, or microbial-safety claims.
7. Each displayed data-derived value links to a source/version or is explicitly labeled as unavailable.
8. Missing values are not interpreted as zero, and failed refreshes do not replace the last known-good dataset.
9. Setup and refresh instructions allow a maintainer to reproduce the published local dataset.

## 11. Verification approach

- Unit tests for normalization, unit conversion, matching states, constraint checks, and result validation.
- Importer tests using small fixtures, including missing fields, malformed values, and schema changes.
- Integration tests for a complete refresh into a temporary dataset and preservation of the prior dataset on failure.
- Recommendation tests for supported role evidence, dietary exclusions, numeric boundaries, missing nutrition values, and infeasible constraints.
- UI smoke tests for successful results, no-result states, stale data, and visible warnings.
- Manual review of licenses, attribution, data freshness, and preparation guidance before release.

## 12. Traceability

| Product goal | Requirements |
|---|---|
| Trustworthy, traceable data | FR-001–FR-013, FR-028–FR-029, FR-064–FR-080, NFR-001–NFR-004 |
| Useful constrained suggestions | FR-014–FR-025 |
| Understandable and responsible UX | FR-026–FR-036, FR-081–FR-084, NFR-007–NFR-009 |
| Reproducible, refreshable data flow | FR-002–FR-007, NFR-010–NFR-013 |
| Local-first and privacy-conscious operation | NFR-014–NFR-016 |
