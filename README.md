# OpenFoodCL AI

OpenFoodCL AI helps replace synthetic and highly processed additives in food
with natural, whole-food alternatives. Take a processed product, see which
additives it relies on and what job each one does, then find whole ingredients
that can do the same job: a vegetable or spice for color, a plant extract to
slow oxidation, a fruit to sweeten. The project is local-first and backed by
public nutrition, flavor-chemistry and culinary data.

It supports four of the UN's
[Sustainable Development Goals](#sustainable-development-goals) through open
information and education: SDG 3 (Good Health and Well-being), SDG 4 (Quality
Education), SDG 9 (Industry, Innovation and Infrastructure) and SDG 12
(Responsible Consumption and Production).

> **This is a research and ideation tool.** Every alternative is a starting
> point for testing, not a guaranteed equivalent in taste, texture, shelf life
> or safety. Nothing here is health, food-safety, shelf-life or commercial
> formulation advice.

## Contents

- [How it works](#how-it-works)
- [Sustainable Development Goals](#sustainable-development-goals)
- [Who it's for](#who-its-for)
- [The six additive roles](#the-six-additive-roles)
  - [Colorants (E100–E199)](#colorants-e100e199)
  - [Preservatives (E200–E299)](#preservatives-e200e299)
  - [Antioxidants and acidity regulators (E300–E399)](#antioxidants-and-acidity-regulators-e300e399)
  - [Emulsifiers and thickeners (E400–E499)](#emulsifiers-and-thickeners-e400e499)
  - [Flavor enhancers (E600–E699)](#flavor-enhancers-e600e699)
  - [Intense sweeteners (E950–E969)](#intense-sweeteners-e950e969)
  - [Additives outside the six roles](#additives-outside-the-six-roles)
  - [Why an E-number is only a proxy](#why-an-e-number-is-only-a-proxy)
- [Example](#example)
- [What works today](#what-works-today)
- [Quick start](#quick-start)
- [Data sources](#data-sources)
  - [Importer commands](#importer-commands)
- [How the data flows](#how-the-data-flows)
  - [Reviewing matches](#reviewing-matches)
  - [Data quality report](#data-quality-report)
  - [Category and additive-role analysis](#category-and-additive-role-analysis)
- [Project layout](#project-layout)
- [Development](#development)
- [Roadmap](#roadmap)
- [Limitations](#limitations)
- [Glossary](#glossary)
- [License](#license)
- [Documentation](#documentation)

## How it works

1. **Find the additives.** Import real products from Open Food Facts and read
   their additive tags (E-numbers).
2. **Identify each additive's job.** Group additives into six roles: colorants,
   preservatives, antioxidants/acidity regulators, emulsifiers/thickeners,
   flavor enhancers and intense sweeteners.
3. **Find natural alternatives for that job.** Draw on ingredient data:
   nutrients (USDA FoodData Central), food compounds (FooDB), flavor molecules
   (FlavorDB) and how ingredients are combined in real recipes (CulinaryDB).
4. **Suggest only what the evidence supports.** An alternative is suggested
   only where a role has enough evidence, with its sources and limits shown.
   Otherwise the app says there isn't enough evidence.

Steps 1 and 2 work today, and the data for step 3 can be imported. Linking that
data together and making suggestions (steps 3 and 4) are next.

## Sustainable Development Goals

The project relates to several of the United Nations'
[Sustainable Development Goals](https://sdgs.un.org/goals). It supports these
goals in a small way through information and education; it does not claim to
measure progress toward them.

| Goal | How the project contributes | What it doesn't claim |
|---|---|---|
| **SDG 3: Good Health and Well-being** | Makes what is in processed food visible and comparable, so people can make informed choices | That any food or alternative is healthier or prevents disease |
| **SDG 4: Quality Education** (target 4.4, skills) | An open, documented, end-to-end data project for learners and educators | Formal curriculum or certification |
| **SDG 9: Industry, Innovation and Infrastructure** (target 9.5, research and innovation) | Open tools that help small producers explore reformulation ideas early | Validated commercial formulations |
| **SDG 12: Responsible Consumption and Production** (target 12.8, information and awareness) | Clear, sourced information on additives and whole-food alternatives | That natural ingredients are always more sustainable |

Whole-food alternatives aren't automatically more sustainable: some need more
land, water or transport than the additive they replace. The project compares
measured properties and shows its sources instead of making blanket claims.

## Who it's for

- **Home cooks and food hobbyists** who want to cook with fewer additives and
  need ideas for what does the same job in a recipe.
- **Data-science learners** looking for a complete, real-world data project:
  ingestion, validation, provenance, analysis and an app.
- **Nutrition and culinary educators** who want to show what additives do and
  where whole-food alternatives come from.
- **Small food businesses** at the early idea stage. Any formulation must be
  validated independently before it is made or sold.

## The six additive roles

Additives are grouped by their E-number, the code used for approved food
additives in the EU and in many other countries. Each range of numbers
roughly matches a job the additive does in food. The project looks for
whole-food ingredients that can do the same job.

| Role | E-number range | What the additives do | Natural directions to research |
|---|---|---|---|
| Colorants | E100–E199 | Add or restore color | Beetroot, turmeric, paprika, spirulina, red cabbage |
| Preservatives | E200–E299 | Slow spoilage by microbes | Research only: vinegar, salt, sugar, fermentation |
| Antioxidants and acidity regulators | E300–E399 | Slow rancidity and browning; adjust sourness | Citrus juice, rosemary, green tea |
| Emulsifiers and thickeners | E400–E499 | Keep oil and water mixed; add body and texture | Egg yolk, mustard, chia, flax, oats, fruit pectin |
| Flavor enhancers | E600–E699 | Add savory depth (umami) | Tomato, mushrooms, seaweed, aged cheese, miso |
| Intense sweeteners | E950–E969 | Sweeten with few or no calories | Ripe fruit, dates, stevia leaf, monk fruit |

The "natural directions" are areas the project will gather evidence for, not
recommendations yet. Each role below gives example additives, alternatives
and their trade-offs.

### Colorants (E100–E199)

Colorants give food a consistent, appealing color, or replace color lost in
processing.

- **Examples:** E102 tartrazine (yellow) and E129 Allura Red AC are synthetic
  dyes. E150a–d are caramel colors. Several colorants already come from plants
  or insects: E100 curcumin (from turmeric), E120 carmine (from cochineal
  insects), E160c paprika extract and E162 beetroot red.
- **Whole-food alternatives to research:** beetroot for red and pink, turmeric
  for yellow, paprika for orange-red, spinach for green, spirulina or
  butterfly pea flower for blue, and red cabbage or purple carrot for purple.
- **Trade-offs:** natural pigments can fade with heat or light, change color
  with acidity (red cabbage turns blue as acidity falls), and carry their own
  flavor.

### Preservatives (E200–E299)

Preservatives slow the growth of bacteria, yeasts and molds, extending shelf
life.

- **Examples:** E202 potassium sorbate, E211 sodium benzoate, E220 sulfur
  dioxide and E250 sodium nitrite (used in cured meats). Some are familiar
  food acids: E260 is acetic acid, the acid in vinegar, and E270 is lactic
  acid, which fermentation produces.
- **Traditional methods the project studies:** acidity (vinegar, citrus),
  salt, sugar, fermentation, drying and cold storage.
- **Safety boundary:** this role is **research and discovery only**. Spoilage
  control is a food-safety matter, so the project gives no use levels,
  shelf-life estimates or claims that an ingredient controls microbes.

### Antioxidants and acidity regulators (E300–E399)

These additives slow fats going rancid and cut fruit turning brown, or adjust
how sour a food is.

- **Examples:** E300 ascorbic acid (vitamin C), E306–E309 tocopherols (vitamin
  E), E320 BHA and E321 BHT (synthetic antioxidants), E330 citric acid, E338
  phosphoric acid (common in cola), and E392 rosemary extract.
- **Whole-food alternatives to research:** lemon or lime juice and acerola
  (vitamin C), rosemary, green tea, and nuts and seeds rich in vitamin E.
- **Trade-offs:** whole foods bring flavor and are less consistent in strength.
  This range also contains additives with other jobs: E322 lecithins, for
  instance, are emulsifiers.

### Emulsifiers and thickeners (E400–E499)

Emulsifiers keep oil and water mixed. Thickeners, stabilizers and gelling
agents give body, prevent separation and set gels.

- **Examples:** E407 carrageenan (from red seaweed), E410 locust bean gum,
  E412 guar gum, E415 xanthan gum, E440 pectins, E466 carboxymethyl cellulose
  and E471 mono- and diglycerides of fatty acids.
- **Whole-food alternatives to research:** egg yolk and mustard (classic
  emulsifiers in mayonnaise and dressings), chia and ground flax (form gels
  with water), oats, okra, apples and citrus peel (rich in pectin), and root
  starches such as arrowroot.
- **Trade-offs:** whole-food thickeners can change flavor and appearance and
  may not survive freezing or long storage the same way.

### Flavor enhancers (E600–E699)

Flavor enhancers add or deepen savory taste (umami).

- **Examples:** E621 monosodium glutamate (MSG), E627 disodium guanylate,
  E631 disodium inosinate and E635 disodium 5'-ribonucleotides.
- **Whole-food alternatives to research:** ripe tomatoes, mushrooms
  (especially dried shiitake), kombu and other seaweeds, aged cheeses such as
  Parmesan, and fermented foods such as miso and soy sauce.
- **Note:** many of these foods taste savory because they naturally contain
  glutamate, the same molecule MSG provides. FooDB and FlavorDB data can show
  this compound-level overlap.

### Intense sweeteners (E950–E969)

Intense sweeteners are many times sweeter than sugar, so tiny amounts sweeten
with few or no calories.

- **Examples:** E950 acesulfame K, E951 aspartame, E952 cyclamates, E954
  saccharin, E955 sucralose and E960 steviol glycosides (purified from the
  stevia plant).
- **Whole-food alternatives to research:** ripe or dried fruit, dates and fruit
  purées, whole stevia leaf, monk fruit, and spices such as cinnamon and
  vanilla that make food seem sweeter.
- **Trade-offs:** fruit-based sweetness adds sugar and calories, which is the
  opposite of what an intense sweetener is for. Each alternative is compared
  on measured nutrients such as sugar per serving, not called "healthier".

### Additives outside the six roles

Some E-numbers fall outside the six ranges and are left unclassified rather
than guessed:

- **E500–E599:** acidity regulators and anti-caking agents.
- **E700–E799:** antibiotics.
- **E900–E949 and E970–E999:** glazing agents, packaging gases and others.
- **E1000 and above** (four-digit codes): for example, modified starches.

### Why an E-number is only a proxy

An E-number range is a rough guide to an additive's job, not a precise label:

- **It doesn't say whether an additive is synthetic.** E100 comes from
  turmeric and E162 from beetroot.
- **It doesn't say whether an additive is safe or unsafe.** An E-number means
  the additive was assessed for food use in the EU, and approvals change: E171
  titanium dioxide was withdrawn in 2022. Rules also differ between countries.
- **One additive can do several jobs**, and ranges overlap: the E300 range
  includes emulsifiers as well as antioxidants.

So the app labels every role as a proxy, keeps the original additive tags, and
never calls an additive harmful because of its number.

## Example

A hypothetical strawberry yogurt drink lists E120 (carmine), E412 (guar gum)
and E955 (sucralose). The project would show:

| Additive | Role | Alternatives to research |
|---|---|---|
| E120 carmine | Colorant | Beetroot or strawberry purée for pink color |
| E412 guar gum | Thickener | Chia, oats, or more fruit for body |
| E955 sucralose | Intense sweetener | Ripe fruit or dates, with the added sugar shown |

Steps 1 and 2 (the first two columns) work today. Suggestions are planned,
and they will only appear where the evidence supports them.

## What works today

- **Product explorer:** a Streamlit app for browsing imported products, filtering
  them by category and additive role, and seeing NOVA group, sodium,
  ingredients and additive tags, with a link back to each source record.
- **Category and additive-role analysis:** how often each role appears in each
  category of the sample, with 95% intervals, data coverage, an evidence level
  per category, and the most common tags in each role. It is in the app and
  on the command line.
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
  - CulinaryDB's 45,772 recipes from 26 cuisines and the ingredients each uses
  - PubChem structures and properties for the molecules in staged FlavorDB data
- **DuckDB warehouse:** one versioned database built from the latest staged run
  of every source, with:
  - a shared ingredient list from CulinaryDB, and its recipes
  - molecule links by shared ID, and ingredient links by exact name
  - suggested matches for everything else, settled by reviewers' decisions
    kept in git
  - a data quality report for every build

**Not built yet:** ingredient suggestions for additive roles and scheduled
refreshes. See the [roadmap](#roadmap).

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
| [CulinaryDB](https://cosylab.iiitd.edu.in/culinarydb/) | Which ingredients real recipes combine, across 26 cuisines | Release zip (5.3 MB) downloaded by hand; no network requests | CC BY-NC-SA 3.0 |
| [PubChem](https://pubchem.ncbi.nlm.nih.gov/) | Structure, formula, weight and other properties of each FlavorDB molecule | Batched API lookups, at most one request per second | NCBI: no restrictions on its molecular data |

Planned, not yet implemented: Pyrfume (odor descriptors), Recipe1M+ and
Food.com (recipes and ratings), Google Patents Public Data (patented
whole-food replacements for each additive role) and the Google Knowledge Graph
Search API (matching ingredient names across sources). Their terms still need
checking.

Every source has its own terms. Check them before downloading, and especially
before publishing anything derived from the data. FooDB's license is
unconfirmed, so don't redistribute FooDB data yet. FlavorDB and CulinaryDB
data may only be used non-commercially, with attribution, and adaptations must
be shared under the same license.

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

# CulinaryDB: the release zip you downloaded, or a folder of its CSV files
python -m openfoodcl_ai.ingestion.culinarydb /path/to/CulinaryDB.zip

# PubChem: properties for the molecules in a staged FlavorDB run, or given CIDs
python -m openfoodcl_ai.ingestion.pubchem --flavordb-run latest
python -m openfoodcl_ai.ingestion.pubchem --cid 702 887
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

To combine sources, build the curated DuckDB warehouse from the latest staged
run of each source:

```bash
python -m openfoodcl_ai.storage.warehouse build
```

It writes a versioned database to `data/curated/warehouse/` and switches to it
only after its checks pass. DuckDB needs no database server. Query it
read-only with `open_warehouse()` from `openfoodcl_ai.storage.warehouse`.

Each build also links records across sources. Flavor molecules are linked to
PubChem and FooDB by shared IDs in the `molecules` and `molecule_links` tables;
a link whose IDs match but whose names disagree is marked `needs_review`, not
confirmed. The build also checks whether CulinaryDB and FlavorDB use the same
entity IDs and reports a verdict, which stays "unconfirmed" until real FlavorDB
files have been imported.

The build also makes one shared ingredient list, `ingredients`, from
CulinaryDB's ingredients and compound ingredients (such as garam masala), with
IDs like `culinarydb:362` that stay the same across rebuilds. Every cleaned name
and synonym goes into `ingredient_names`. FlavorDB entities, FooDB foods and
USDA foods are linked to it in `ingredient_links` when a cleaned name matches
exactly: a name that fits one ingredient is `confirmed`, and a name that fits
several gives one `needs_review` link per candidate. CulinaryDB's recipes are
in `recipes` and `recipe_ingredients`. The build manifest counts each source's
records as confirmed, needing review, suggested, or unmatched.

Records with no exact match get up to three `suggested` links. A suggestion
comes from a similar name or from an ingredient name that appears as whole
words in the record's name, after plurals and bracketed text are set aside.
For USDA-style names the leading part counts too: "Chickpeas (garbanzo beans,
bengal gram), dry" suggests Chickpea. Suggestions are never confirmed without
a reviewer.

### Reviewing matches

Decisions on uncertain links are kept in `config/match_decisions.csv`, which is
committed to git so every decision has a history. To review:

```bash
# 1. Export links that still need a decision
python -m openfoodcl_ai.storage.warehouse review-queue
# 2. In data/curated/review_queue.csv, set decision to accept or reject
#    (leave it blank to skip) and optionally add a note
# 3. Copy the decisions into config/match_decisions.csv
python -m openfoodcl_ai.storage.warehouse record-decisions data/curated/review_queue.csv
# 4. Rebuild to apply them
python -m openfoodcl_ai.storage.warehouse build
```

An accepted link becomes `confirmed` and a rejected one `rejected`. Accepting a
pair the build didn't propose adds it as a `reviewed` link. A decision whose
record isn't in the current build is kept and counted as stale in the build
manifest.

### Data quality report

Every build writes a quality report next to its manifest
(`data/curated/warehouse/<version>.quality.json`). To read the active
version's report:

```bash
python -m openfoodcl_ai.storage.warehouse quality
```

It lists:

- **Unmatched records:** FlavorDB, FooDB and USDA records with no link, or only
  rejected links, with examples.
- **Missing values:** null or blank values in every key column of the staging
  tables.
- **Invalid values:** rule checks such as negative nutrient or content amounts,
  minimums above maximums, IDs of zero or less, PubChem records without a title,
  and recipes or contents that refer to records that aren't there.
- **Repeated keys:** keys that repeat without stopping the build, such as a
  USDA food found by two searches.

Each finding has a count and a few example keys. The report describes problems
and changes no values. Only a repeated unique key (such as a CulinaryDB recipe
ID) stops a build. For the CulinaryDB release, the report shows 23 recipes
with no ingredients, 37,714 recipe and ingredient pairs listed more than once,
and 49 names shared by more than one ingredient.

### Category and additive-role analysis

The app's "Additive roles by category" section, and this command, describe the
active Open Food Facts snapshot:

```bash
python -m openfoodcl_ai.analytics.category_roles [--output report.json]
```

For each category, and for all categories with each product counted once:

- **Share of products with each role:** for example "32% (25%–42%), 37 of
  114". The range is a 95% Wilson interval, which stays honest for small
  samples.
- **Coverage:** a product with neither additive tags nor an ingredient list has
  unknown additives, so it is left out of the shares instead of being counted
  as additive-free.
- **Evidence level:** `complete` when every product has additive data and there
  are at least 30; `partial` when at least 80% do; otherwise `limited`.
- **Tags:** the most common additive tags in each role, and those outside the
  six roles (such as E500 raising agents or E1422 modified starch).

This is descriptive only. The sample is small, limited to NOVA group 4, and
not representative of any category; a share says nothing about health effects
or why an additive is used.

[ARCHITECTURE.md](ARCHITECTURE.md) describes the components, data flow and
design decisions.

## Project layout

```text
.
├── app.py                    # Streamlit product explorer
├── config/
│   ├── data_sources.toml     # Source URLs, licenses and review status
│   └── match_decisions.csv   # Reviewers' accept/reject decisions on matches
├── data/                     # raw/, staged/, curated/ (git-ignored)
├── docs/
│   ├── PRD.md                # Product goals and MVP scope
│   ├── SRS.md                # Requirements and acceptance criteria
│   ├── DATA_SOURCES.md       # Per-source import details
│   └── DEPLOYMENT.md         # Hosting on a VPS
├── ARCHITECTURE.md           # Components and data flow
├── src/openfoodcl_ai/
│   ├── ingestion/            # One importer per source
│   ├── normalization/        # Product cleaning and additive roles
│   ├── storage/              # Curated snapshots and the DuckDB warehouse
│   ├── analytics/            # Category and additive-role analysis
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
   keeping uncertain matches reviewable. Molecule links by shared ID,
   ingredient links by exact name, suggestions, the review workflow and the
   data quality report are done.
4. Add descriptive analysis by product category and additive role. Done: it
   runs on the imported sample; run it on a larger sample before drawing
   comparisons.
5. Import real FlavorDB downloads, so the warehouse's check can confirm
   whether CulinaryDB and FlavorDB share entity IDs.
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

## Glossary

- **Additive:** a substance added to food for a technical purpose, such as
  color, texture or shelf life.
- **E-number:** the code for a food additive approved in the EU; many other
  countries use the same numbers.
- **Additive role:** the broad job an additive does. Here, one of six
  E-number ranges.
- **Whole food:** an ingredient used in a form close to how it grows, such as
  a vegetable, fruit, grain or spice, rather than a purified extract.
- **NOVA group 4:** "ultra-processed foods" in the NOVA classification used by
  Open Food Facts.
- **Provenance:** a record of where each value came from and when it was
  retrieved.
- **Raw, staged, curated:** the three data stages; see
  [How the data flows](#how-the-data-flows).

## License

The code is released under the [MIT License](LICENSE). The license covers this
repository's code and documentation only. Data you import stays under each
source's own terms: see [Data sources](#data-sources).

## Documentation

- [PRD.md](docs/PRD.md): product goals, users and MVP scope
- [SRS.md](docs/SRS.md): functional and quality requirements
- [ARCHITECTURE.md](ARCHITECTURE.md): components, data flow and decisions
- [DATA_SOURCES.md](docs/DATA_SOURCES.md): import details for each source
- [DEPLOYMENT.md](docs/DEPLOYMENT.md): hosting on a VPS and what each source's
  license allows
