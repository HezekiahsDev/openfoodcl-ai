# OpenFoodCL AI

OpenFoodCL AI is a local-first data science project for exploring additive
patterns across food categories and whole-food alternatives associated with six
broad additive roles. It is a transparent research and ideation tool; generated
blends are not validated health, sensory, commercial formulation, or
food-safety recommendations.

See [PRD.md](docs/PRD.md) for product goals and MVP scope, [SRS.md](docs/SRS.md) for
software requirements and acceptance criteria, and [ARCHITECTURE.md](ARCHITECTURE.md)
for system components, boundaries, and data flow.

## Current status

The Open Food Facts multi-category importer, product normalization, coarse
E-number role classification, versioned local snapshots, role-filtered product
browser, and bounded USDA FoodData Central search/staging are implemented.
Cross-source matching, analytics, candidate generation, and automated refresh
remain planned.

## MVP scope

The MVP explores six broad additive-role groups: colorants, preservatives,
antioxidants/acidity regulators, emulsifiers/thickeners, flavor enhancers, and
intense sweeteners. The product audit starts with a bounded NOVA group 4 sample
across six Open Food Facts categories. Candidate recipes are evidence-gated;
role tags alone are not enough to derive a formula.

Preservation-role support is research discovery only. The app will not give
preservative use levels, shelf-life instructions, or claims of microbial
control. Barcode scanning and commercial formulation workflows are outside the
initial release.

## Architecture overview

The app reads versioned curated data produced by a separate ingestion and
transformation pipeline. Source adapters acquire data; validation,
normalization, and quality checks prepare it; analytics and recommendation
logic consume it; Streamlit presents results and provenance. See
[ARCHITECTURE.md](ARCHITECTURE.md) for component responsibilities, data flow,
publication behavior, and deployment boundaries.

### Data stages

| Stage | Location | Purpose |
|---|---|---|
| Raw | `data/raw/` | Locally retained source downloads or API responses; unchanged where permitted |
| Staged | `data/staged/` | Parsed data with source fields and basic schema checks |
| Curated | `data/curated/` | Normalized app-ready tables, versioned with provenance |

Raw and derived datasets are git-ignored. Do not commit datasets, credentials,
or `.env` files. Source terms may also restrict local retention or
redistribution; review them before downloading or publishing data.

## Data sources and acquisition approach

Use the smallest relevant datasets for the first iteration. Availability,
licensing, attribution, API requirements, and permitted redistribution must be
checked for the specific source and intended deployment. Publicly accessible
does not automatically mean unrestricted.

| Source | Intended use | Initial acquisition approach | Refresh profile |
|---|---|---|---|
| Open Food Facts | Inspect products, nutrition, ingredients, NOVA tags, and additive tags across food categories | One bounded category-filtered API request per configured category; keep source product IDs | Dynamic; refresh manually and respect the search rate limit |
| USDA FoodData Central | Nutrition reference for candidate ingredients | Bounded API searches limited to Foundation and SR Legacy records; keep FDC IDs and original nutrient fields | Reference data; refresh manually or periodically |
| FooDB | Food constituents and food-compound relationships | Food-table importer uses the supplied Food report route; API key required; license and download contents remain unverified | Food-table staging only |
| FlavorDB | Ingredient-to-flavor-molecule associations and pairing evidence | Manually download selected entity and molecule JSON exports; the local importer makes no network requests | Offline entity and molecule staging only; CC BY-NC-SA 3.0 |

### Planned sources (not implemented)

These candidates fill gaps the current sources leave. None has an importer yet,
and each still needs its access terms checked before any data is downloaded.
"Unconfirmed" means the source's own pages did not state it when checked on
2026-12-03.

| Source | Gap it fills | What is known | Still to check |
|---|---|---|---|
| [CulinaryDB](https://cosylab.iiitd.edu.in/culinarydb/) (IIIT-Delhi) | Recipe ingredient co-occurrence across regional cuisines, for culinary plausibility | Single zip of four CSV files; no login stated; CC BY-NC-SA 3.0 Unported. `04_Recipe-Ingredients_Aliases.csv` links each recipe ingredient to an aliased name "from FlavorDB or Compound Ingredient" with an Entity ID | Whether its Entity IDs equal FlavorDB entity IDs; download size; record counts |
| [PubChem](https://pubchem.ncbi.nlm.nih.gov/) (NIH) | Structures, identifiers and properties for the PubChem IDs that FlavorDB uses as its molecule key | NCBI places no restrictions on molecular data it holds, but some deposited material carries the depositor's terms | PUG-REST request limits (the docs did not load); a bounded lookup of only staged PubChem IDs would need its own rate limit |
| [Pyrfume](https://pyrfume.org/) data (GoodScents, Leffingwell) | Human odor descriptors that FlavorDB lacks | Public GitHub repository; the MIT license covers the code, not the datasets. The GoodScents folder is a 2022 web scrape of The Good Scents Company site | Each dataset's upstream terms; Leffingwell's terms (in its readme PDF, not yet read) |
| [Recipe1M+](http://im2recipe.csail.mit.edu/) (MIT) | Large-scale recipe co-occurrence; about 50,000 recipes carry nutrition data | Project page says "code, data and models are publicly available" and gives citations | Dataset access page and terms of use (not linked from the project page); download size |
| [Food.com Recipes and Interactions](https://www.kaggle.com/datasets/shuyangli94/food-com-recipes-and-user-interactions) (Kaggle) | User ratings for preference models | Hosted on Kaggle | License, files and account requirements (the page did not render) |

Suggested order: CulinaryDB first (small, terms stated, built to pair with
FlavorDB), then a bounded PubChem lookup for staged FlavorDB molecules. Recipe1M+
and Food.com are large and their terms unconfirmed; Pyrfume's datasets need
per-dataset license review before use.

The initial importer queries seasonings, sauces, beverages, snacks, desserts,
and plant-based foods. It keeps records tagged NOVA group 4, deduplicates
products across category results, and classifies recognized additive tags by
coarse E-number ranges. This bounded sample is not a representative census of
global products.

The range mapping does **not** prove that an additive is synthetic, unsafe, or
used for exactly one technological function. For example, E300-E399 includes
more than antioxidants. The UI must present these as role proxies, not
scientific or regulatory determinations.

## Ingestion and data pipeline

Each source should have a small, independently testable adapter. The pipeline
should follow these steps:

1. **Acquire:** Fetch a bounded set of records or download a documented source
   file. Respect API rate limits and identify the application when required.
2. **Record provenance:** Write a manifest with source name, retrieval time,
   source version if available, request/query scope, record count, and checksum.
3. **Stage:** Save the response or parsed source-shaped data without discarding
   source IDs or original values.
4. **Validate:** Check response status, required columns, expected data types,
   and basic value ranges. Fail visibly on unexpected schemas.
5. **Normalize:** Standardize names and units while preserving original
   values. Represent missing, invalid, unavailable, and measured-zero values
   separately.
6. **Classify tags:** Group recognized E-number tags by documented broad
   ranges; retain the raw tags and classification caveat.
7. **Resolve entities:** Link products and ingredients across sources only
   with a recorded matching method/status. Keep uncertain matches reviewable.
8. **Curate:** Build versioned tables used by the app and write a data-quality
   report covering counts, duplicates, missingness, and unresolved matches.
9. **Publish atomically:** Make a new curated version active only after all
   required checks pass. A failed refresh must leave the last known-good
   version available.

The curated schema should retain, where available:

- Stable internal ID and original source ID.
- Source name, source record reference, retrieval/version date.
- Original and normalized name.
- Nutrient value, canonical unit, source unit, and serving basis.
- Allergen/dietary metadata and its provenance.
- Raw additive tags, role proxy counts, and matched product categories.
- Flavor descriptors or culinary-pairing evidence and their provenance.
- Entity match status/confidence and quality flags.

Never treat missing nutrient values as zero. Comparisons should only be shown
when units and serving bases are compatible; otherwise explain why a
comparison is unavailable.

### Refresh strategy

- **Development:** Run ingestion manually against small samples or fixtures.
- **Initial local use:** Refresh on demand and inspect the generated quality
  report before publishing the new data version.
- **Later automation:** Add a scheduled job only after the importer is
  reliable, source terms permit the workflow, and failures are observable.
- **Static references:** Refresh when a new supported release is published or
  on a deliberate maintenance schedule.
- **Dynamic products:** Refresh at a documented interval appropriate to the
  source's API limits and the product's needs. Do not call this real-time.

Source URLs, licensing references, and review status are recorded in
[`config/data_sources.toml`](config/data_sources.toml).

GitHub Actions or another scheduler may eventually run refreshes. The workflow
must not commit secrets or large datasets, and it must report failures without
replacing valid published data.

### Import a bounded Open Food Facts sample

Before making a live API request, read the
[Open Food Facts API documentation](https://openfoodfacts.github.io/openfoodfacts-server/api/)
and [terms of use](https://world.openfoodfacts.org/terms-of-use), and complete
the API usage form requested by Open Food Facts. The importer uses the
backward-compatible **v2 category-search endpoint**: the documented v2 route
supports category filtering but not full-text search, and v2 is deprecated.
The adapter must be migrated when a supported v3 search route is available.

The default run makes one request for each of six categories, at up to 20
products per category. Results are filtered locally to known NOVA group 4
products and deduplicated by product code. The importer persists a local
sliding-window request history, spaces its requests by at least 6.1 seconds,
and limits its own calls to nine per minute. Requests from other clients on the
same IP also count toward Open Food Facts' rate limit.
It writes raw responses, a run manifest, and an app-ready dataset:

```bash
python -m openfoodcl_ai.ingestion.open_food_facts --limit-per-category 20
streamlit run app.py
```

The importer stores raw data under `data/raw/` and publishes an immutable
curated snapshot under `data/curated/openfoodfacts/`. The
`data/curated/openfoodfacts_latest.json` pointer is updated only after the
snapshot and manifest are written. Search requests are rate-limited by Open
Food Facts; avoid repeated or automated requests during development.

### Import a bounded USDA FoodData Central sample

The FDC API requires a data.gov API key on each request. Add
`FDC_API_KEY=your_key_here` to the project-root `.env` file; the importer loads
it automatically and never writes the key to manifests or staged files. Keep
`.env` private and do not commit it. USDA publishes FDC data under CC0 and
requests attribution. The importer searches only Foundation and SR Legacy
records, supports at most five queries per run, and caps each query at 100
results.

```bash
python -m openfoodcl_ai.ingestion.food_data_central \
  --query chickpeas mushrooms --page-size 20
```

Raw API responses and manifests are saved under `data/raw/`; validated,
source-shaped search records are saved under
`data/staged/food_data_central/`. This source is not yet matched to Open Food
Facts products or published as curated nutrition data. The FDC API allows
1,000 requests per hour per IP for standard keys; the demo key has lower
limits.

### Stage FooDB food records (license review pending)

The initial adapter uses the supplied Food report endpoint and JSON request
shape. Set `FOODB_API_KEY` in the project-root `.env` file. It accepts up to
five food-name queries per run and imports only page 1. Raw responses and
validated source-shaped records are written to `data/raw/` and
`data/staged/foodb/`; the API key is not stored.

```bash
python -m openfoodcl_ai.ingestion.foodb --food-name chickpeas mushrooms
```

For a locally saved FooDB API response JSON file in the documented
`{"status": 200, "value": [...]}` shape, use the offline file importer instead:

```bash
python -m openfoodcl_ai.ingestion.foodb --input-json /path/to/foodb-response.json
```

This mode needs no API key and makes no network requests. It preserves the
input JSON and stages validated Food-table records. It does not import an
unverified bulk-download format. The response's `licence` field (for example,
`DEMO`) is not proof of data reuse rights.

To stage compound-content data from the FooDB bulk CSV release
(`foodb_2020_4_7_csv.tar.gz`, about 950 MB, from the
[downloads page](https://foodb.ca/downloads)), extract the archive and point the
offline CSV importer at the extracted folder. Select compounds by FooDB public
ID, directly or from a text file with one ID per line:

```bash
python -m openfoodcl_ai.ingestion.foodb_csv \
  --csv-dir /path/to/foodb_2020_04_07_csv \
  --compound-id FDB000004 --compound-list /path/to/compounds.txt
```

The same importer reads FooDB's JSON release with `--json-dir`, pointed at a
folder holding `Compound.json`, `Content.json` and `Food.json`. Each file may be
a JSON array or one object per line, with the CSV column names as keys. JSON
records are staged unchanged under `data/staged/foodb_json/`, so numbers stay
numbers. These file names and the layout have not been checked against a real
download; a missing file or key stops the run.

```bash
python -m openfoodcl_ai.ingestion.foodb_csv \
  --json-dir /path/to/foodb_json --compound-id FDB000004
```

It makes no network requests and does not copy the CSV files; the manifest
records their checksums instead. It stages the selected compounds, their
compound-type `Content.csv` rows and the referenced foods under
`data/staged/foodb_csv/`, keeping every value as original text and blank amounts
as null. The manifest includes a quality summary: missing compound IDs, blank
amounts and units, duplicate food-compound pairs, and unit and citation-type
counts. The required columns come from public code that reads the 2020 release
and have not yet been checked against a local copy; an unexpected schema stops
the run. FooDB is reported as free for non-commercial use with attribution, but
commercial use or redistribution needs the authors' permission.

**Do not run this against the live service until FooDB's data license and
retention terms have been verified.** The Compound and Content tables are not
implemented because their endpoint routes have not been confirmed. FooDB's
download page is also still inaccessible from this environment.

### Stage FlavorDB entity and molecule exports

FlavorDB's official FAQ offers JSON downloads from individual entity pages and
molecule panels. Download only the entities and molecules you need from the
[FlavorDB site](https://cosylab.iiitd.edu.in/flavordb/) and pass the downloaded
`.json` files to the offline importer:

```bash
python -m openfoodcl_ai.ingestion.flavordb /path/to/entity.json /path/to/molecule.json
```

Multiple files of either kind can be passed in one run. A file with
`entity_id` is read as an entity export; a file with `pubchem_id` and no
`entity_id` is read as a molecule export and staged as `molecule_<pubchem_id>.json`.
FlavorDB documents neither format. Molecule exports are checked only for the
fields entity exports carry for each molecule (`pubchem_id`, `common_name`),
no real molecule download has been checked yet, and staged molecule records
carry no source link because no molecule URL is documented. The importer validates
entity and molecule identifiers, preserves the original JSON in `data/raw/`,
and stages source-shaped records in `data/staged/flavordb/`. It does not call
FlavorDB or crawl the site. The entity page and download links it records
(`entity_details?id=N`, `entities_json?id=N`) are unverified patterns: the
[How To Use page](https://cosylab.iiitd.edu.in/flavordb/how_to_use) and FAQ
describe download buttons but document no URLs, so staged records mark them
`source_url_status: unverified_pattern`. FlavorDB data is licensed CC BY-NC-SA 3.0: use it
only non-commercially, attribute FlavorDB and its cited paper, and share
adaptations under the same license. See the [official FAQ](https://cosylab.iiitd.edu.in/flavordb/faq)
and [license](https://creativecommons.org/licenses/by-nc-sa/3.0/). The FAQ
lists FooDB among the sources used to compile flavor-molecule data. Where an
entity export includes a molecule's `fooddb_id`, the staged record preserves a
link to that specific FooDB compound record; this is record-level provenance,
not a claim that every FlavorDB value came from FooDB.

## Recommendation behavior

The eventual role-based recommendation flow should:

1. Resolve a product and one of the six configured additive-role groups.
2. Find role-specific candidate ingredients from reviewed reference data.
3. Filter candidates using available dietary and user constraints.
4. Calculate a blend only when the role has sufficient data for a meaningful
   and testable objective.
5. Validate hard constraints and disclose evidence and uncertainty.
6. Return a clear no-evidence or infeasible-constraints message otherwise.

Word embeddings or other machine-learning models are optional, not a
prerequisite. A transparent ranking method is preferable until the source data
supports a useful and testable model. Similarity scores do not establish taste
or functional equivalence. The app must not generate preservative use levels or
claim that a candidate ensures safe storage or shelf life.

## Project layout

```text
.
├── app.py                         # Streamlit entry point
├── docs/
│   ├── PRD.md                     # Product goals and MVP scope
│   └── SRS.md                     # Functional and quality requirements
├── ARCHITECTURE.md                # System components and data flow
├── README.md                      # Setup, architecture, and data workflow
├── config/
│   └── data_sources.toml          # Source URLs, licenses, and review status
├── data/
│   ├── raw/                       # Local source snapshots; git-ignored
│   ├── staged/                    # Validated, source-shaped data; git-ignored
│   └── curated/                   # App-ready, versioned data; git-ignored
├── notebooks/                     # Exploratory analysis, not production ETL
├── src/openfoodcl_ai/
│   ├── models.py                  # Shared normalized product model
│   ├── analytics/                 # EDA and dashboard-ready metrics
│   ├── ingestion/                 # Source-specific acquisition and validation
│   ├── normalization/             # Cleaning, units, E-number roles, and matching
│   ├── recommendation/            # Candidate ranking and blend solver
│   ├── storage/                   # Curated dataset access and version selection
│   └── ui/                        # Reusable Streamlit components
└── tests/
    ├── fixtures/                  # Small synthetic source responses
    ├── integration/               # End-to-end pipeline and recommendation checks
    └── unit/                      # Focused module tests
```

Keep reusable application logic under `src/openfoodcl_ai`. Notebooks are for
exploration; production refreshes should be repeatable Python modules with
tests.

## Local development

Requirements: Python 3.10 or later. No GPU is required for the planned MVP.

Create and activate a virtual environment, then install the project and
development tools:

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
```

Run the app shell:

```bash
streamlit run app.py
```

Run tests and lint:

```bash
pytest
ruff check .
```

## Implementation sequence

1. Complete Open Food Facts API usage prerequisites and verify source terms.
2. Run and review the bounded multi-category importer and additive-role counts.
3. Import a focused USDA nutrition subset and normalize nutrient units.
4. Define cross-source ingredient matching and review statuses.
5. Add descriptive analysis by product category and additive role.
6. Build a reviewed candidate ingredient catalogue and role-specific tests.
7. Implement only evidence-supported generation paths; keep preservation
   discovery separate from shelf-life formulation.
8. Add other sources and scheduled refresh only after verifying coverage,
   terms, and pipeline reliability.

## Data and safety limitations

- Do not describe foods as “chemical-free.” Compare specific measured
  properties, such as sodium per serving.
- Do not make disease prevention, medical suitability, or blanket “healthier”
  claims from ingredient similarity or nutrient data alone.
- Dietary and allergen data may be incomplete. Never claim a generated blend is
  allergen-safe based only on missing labels.
- Generated blends need sensory testing and user suitability checks.
- Do not provide preservation, curing, shelf-life, or food-safety guarantees.
- Small food businesses must independently validate any formulation before
  production or sale.
