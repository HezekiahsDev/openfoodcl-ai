# OpenFoodCL AI

OpenFoodCL AI helps replace synthetic and highly processed additives in food
with natural, whole-food alternatives. Take a processed product, see which
additives it relies on and what job each one does, then find whole ingredients
that can do the same job: a vegetable or spice for color, a plant extract to
slow oxidation, a fruit to sweeten. The project is local-first and backed by
public nutrition, flavor-chemistry and culinary data.

> **This is a research and ideation tool.** Every alternative is a starting
> point for testing, not a guaranteed equivalent in taste, texture, shelf life
> or safety. Nothing here is health, food-safety, shelf-life or commercial
> formulation advice.

## How it works

1. **Find the additives.** Import real products from Open Food Facts and read
   their additive tags (E-numbers).
2. **Identify each additive's job.** Group additives into six roles: colorants,
   preservatives, antioxidants/acidity regulators, emulsifiers/thickeners,
   flavor enhancers and intense sweeteners.
3. **Find natural alternatives for that job.** Draw on ingredient data:
   nutrients (USDA FoodData Central), food compounds (FooDB), flavor molecules
   (FlavorDB) and, later, how ingredients are combined in real recipes.
4. **Suggest only what the evidence supports.** An alternative is suggested
   only where a role has enough evidence, with its sources and limits shown.
   Otherwise the app says there isn't enough evidence.

Steps 1 and 2 work today, and the data for step 3 can be imported. Linking that
data together and making suggestions (steps 3 and 4) are next.

## What works today

- **Product explorer:** a Streamlit app for browsing imported products, filtering
  them by additive role, and seeing NOVA group, sodium, ingredients and
  additive tags, with a link back to each source record.
- **Open Food Facts import:** a bounded, rate-limited sample of ultra-processed
  (NOVA group 4) products from six food categories, published as versioned
  local snapshots.
- **Additive-role classification:** E-number tags grouped into six role ranges:
  colorants, preservatives, antioxidants/acidity regulators,
  emulsifiers/thickeners, flavor enhancers and intense sweeteners.
- **Reference-data importers** that validate and stage source data with
  provenance, checksums and license notes:
  - USDA FoodData Central nutrition search
  - FooDB food constituents, from the API, saved API responses, or the bulk
    CSV and JSON releases
  - FlavorDB ingredient and flavor-molecule JSON files you download yourself

**Not built yet:** linking records across sources, category analytics,
ingredient suggestions and scheduled refreshes. See the [roadmap](#roadmap).

## Quick start

Requires Python 3.10 or later. No GPU is needed.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
```

Import a small Open Food Facts sample, then open the explorer. Read the
[Open Food Facts terms](https://world.openfoodfacts.org/terms-of-use) and
complete their API usage form first.

```bash
python -m openfoodcl_ai.ingestion.open_food_facts --limit-per-category 20
streamlit run app.py
```

The default import makes six requests, one per category, spaced at least 6.1
seconds apart to respect the source's rate limit, so it takes about 30 seconds.

## Data sources

| Source | What it adds | How it is imported | License |
|---|---|---|---|
| [Open Food Facts](https://world.openfoodfacts.org/) | Packaged products, ingredients, additive tags, NOVA groups | Rate-limited API sample | ODbL (database) |
| [USDA FoodData Central](https://fdc.nal.usda.gov/) | Nutrient reference values for ingredients | API search; needs `FDC_API_KEY` | CC0 1.0 |
| [FooDB](https://foodb.ca/) | Food compounds and how much of each a food contains | API (`FOODB_API_KEY`), saved responses, or local bulk releases | Reported non-commercial; unverified |
| [FlavorDB](https://cosylab.iiitd.edu.in/flavordb/) | Flavor molecules found in each ingredient | JSON files downloaded by hand; no network requests | CC BY-NC-SA 3.0 |

Planned, not yet implemented: CulinaryDB (recipe ingredient co-occurrence),
PubChem (molecule structures and properties), Pyrfume (odor descriptors),
Recipe1M+ and Food.com (recipes and ratings). Their terms still need checking.

Every source has its own terms. Check them before downloading, and especially
before publishing anything derived from the data. FooDB's license is
unconfirmed, so don't redistribute FooDB data yet. FlavorDB data may only be
used non-commercially, with attribution, and adaptations must be shared under
the same license.

[docs/DATA_SOURCES.md](docs/DATA_SOURCES.md) has the full details for each
importer: limits, what each one checks, and what is still unverified.

### Importer commands

Put API keys in a project-root `.env` file (`FDC_API_KEY=...`,
`FOODB_API_KEY=...`). The importers never write keys to disk.

```bash
# Open Food Facts: bounded category sample
python -m openfoodcl_ai.ingestion.open_food_facts --limit-per-category 20

# USDA FoodData Central: up to five searches per run
python -m openfoodcl_ai.ingestion.food_data_central --query chickpeas mushrooms

# FooDB: API, saved API response, or extracted bulk release
python -m openfoodcl_ai.ingestion.foodb --food-name chickpeas
python -m openfoodcl_ai.ingestion.foodb --input-json /path/to/foodb-response.json
python -m openfoodcl_ai.ingestion.foodb_csv --csv-dir /path/to/foodb_csv --compound-id FDB000004
python -m openfoodcl_ai.ingestion.foodb_csv --json-dir /path/to/foodb_json --compound-id FDB000004

# FlavorDB: ingredient (entity) and molecule JSON files you downloaded
python -m openfoodcl_ai.ingestion.flavordb /path/to/entity.json /path/to/molecule.json
```

## How the data flows

| Stage | Location | Contents |
|---|---|---|
| Raw | `data/raw/` | Source responses and files as received, plus a manifest for each run |
| Staged | `data/staged/` | Validated records that keep the source's own fields and IDs |
| Curated | `data/curated/` | Normalized, versioned tables the app reads |

Each import run records where its data came from, when, how many records it
kept, and checksums. A new curated version becomes active only after it is
fully written, so a failed refresh leaves the last good version in place.
Missing values stay missing: they are never turned into zeros. All three data
folders are git-ignored.

[ARCHITECTURE.md](ARCHITECTURE.md) describes the components, data flow and
design decisions.

## About the additive roles

Products are grouped by E-number ranges, for example E100–E199 for colorants.
This is a coarse proxy. A range doesn't show that an additive is synthetic or
unsafe, or that it has only one function: E300–E399, for instance, contains
more than antioxidants. The app labels these as role proxies, and tags outside
the six ranges are left unclassified rather than guessed.

## Project layout

```text
.
├── app.py                    # Streamlit product explorer
├── config/data_sources.toml  # Source URLs, licenses and review status
├── data/                     # raw/, staged/, curated/ (git-ignored)
├── docs/
│   ├── PRD.md                # Product goals and MVP scope
│   ├── SRS.md                # Requirements and acceptance criteria
│   └── DATA_SOURCES.md       # Per-source import details
├── ARCHITECTURE.md           # Components and data flow
├── src/openfoodcl_ai/
│   ├── ingestion/            # One importer per source
│   ├── normalization/        # Product cleaning and additive roles
│   ├── storage/              # Loading curated snapshots
│   ├── analytics/            # Planned: category and role metrics
│   ├── recommendation/       # Planned: ingredient suggestions
│   └── ui/                   # Reusable Streamlit components
└── tests/                    # Unit and integration tests with synthetic fixtures
```

Notebooks under `notebooks/` are for exploration. Anything that refreshes data
belongs in a tested module under `src/openfoodcl_ai/`.

## Development

```bash
pytest          # small synthetic fixtures; network calls are mocked
ruff check .
```

Commit messages use `feat:`, `fix:` or `chore:` prefixes; see
[AGENTS.md](AGENTS.md).

## Roadmap

1. Review a bounded Open Food Facts sample and its additive-role counts.
2. Normalize a focused USDA nutrition subset and its units.
3. Link ingredients across sources, recording how each match was made and
   keeping uncertain matches reviewable.
4. Add descriptive analysis by product category and additive role.
5. Import CulinaryDB, then look up staged FlavorDB molecules in PubChem.
6. Build a reviewed catalogue of candidate ingredients for each role.
7. Suggest ingredients only where a role has enough evidence. Preservation
   stays discovery-only, with no shelf-life guidance.
8. Add scheduled refreshes once importers are reliable and source terms allow
   them.

## Limitations

- Additive roles are E-number range proxies, not regulatory or safety findings.
- The product sample is small and limited to six categories; it is not
  representative of all foods.
- Shared flavor molecules or similar nutrients don't mean two ingredients taste
  or work the same.
- Allergen and dietary data may be incomplete; a missing label doesn't mean a
  food is allergen-free.
- Nothing here gives preservation, curing, shelf-life or food-safety
  guidance. Anyone making food for sale must validate formulations
  independently.

## License

The code is released under the [MIT License](LICENSE). The license covers this
repository's code and documentation only. Data you import stays under each
source's own terms: see [Data sources](#data-sources).

## Documentation

- [PRD.md](docs/PRD.md): product goals, users and MVP scope
- [SRS.md](docs/SRS.md): functional and quality requirements
- [ARCHITECTURE.md](ARCHITECTURE.md): components, data flow and decisions
- [DATA_SOURCES.md](docs/DATA_SOURCES.md): import details for each source
