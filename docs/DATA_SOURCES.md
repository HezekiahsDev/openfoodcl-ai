# Data sources

How each source is acquired, what its importer does, and what is still
unverified. For how staged data moves to curated data, see
[ARCHITECTURE.md](../ARCHITECTURE.md). Source URLs, licenses and review status
are also recorded in [`config/data_sources.toml`](../config/data_sources.toml).

Use the smallest relevant datasets. Availability, licensing, attribution, API
requirements and permitted redistribution must be checked for each source and
intended deployment. Publicly accessible does not mean unrestricted.

## Implemented sources

| Source | Intended use | Initial acquisition approach | Refresh profile |
|---|---|---|---|
| Open Food Facts | Inspect products, nutrition, ingredients, NOVA tags, and additive tags across food categories | One bounded category-filtered API request per configured category; keep source product IDs | Dynamic; refresh manually and respect the search rate limit |
| USDA FoodData Central | Nutrition reference for candidate ingredients | Bounded API searches limited to Foundation and SR Legacy records; keep FDC IDs and original nutrient fields | Reference data; refresh manually or periodically |
| FooDB | Food constituents and food-compound relationships | Food-table importer uses the supplied Food report route; API key required; license and download contents remain unverified | Food-table staging only |
| FlavorDB | Ingredient-to-flavor-molecule associations and pairing evidence | Manually download selected entity and molecule JSON exports; the local importer makes no network requests | Offline entity and molecule staging only; CC BY-NC-SA 3.0 |
| CulinaryDB | Recipe ingredient co-occurrence across regional cuisines, for culinary plausibility | Manually download the release zip; the local importer makes no network requests | Static release (last modified 2022-02-04); CC BY-NC-SA 3.0 |
| PubChem | Structures and computed properties for the PubChem IDs FlavorDB uses as its molecule key | Batched PUG-REST property lookups for staged FlavorDB molecules or given CIDs; at most one request per second | On demand; NCBI places no restrictions on its molecular data |

All importers write raw inputs and run manifests to `data/raw/` and validated,
source-shaped records to `data/staged/`. These folders are git-ignored; never
commit datasets, API keys or `.env` files.

## Open Food Facts

The default run queries six categories (seasonings, sauces, beverages, snacks,
desserts and plant-based foods), keeps products tagged NOVA group 4,
deduplicates products across categories, and classifies recognized additive
tags by coarse E-number ranges. This bounded sample is not a representative
census of global products.

Before making a live API request, read the
[Open Food Facts API documentation](https://openfoodfacts.github.io/openfoodfacts-server/api/)
and [terms of use](https://world.openfoodfacts.org/terms-of-use), and complete
the API usage form requested by Open Food Facts. The importer uses
[Search-a-licious](https://openfoodfacts.github.io/search-a-licious/), Open
Food Facts' search service, at `https://search.openfoodfacts.org/search`. The
older v2 search API now answers anonymous clients with HTTP 503 and a sign-in
page, citing abuse by scrapers; single-product lookups still work there.

Each category request asks for NOVA group 4 products in that category, sorted
by how often they have been scanned, with only the fields the app uses:
`categories:"en:<category>" AND nova_group:4`. The index has no
`en:seasonings` tag, so seasonings are condiments that aren't sauces
(`categories:"en:condiments" AND NOT categories:"en:sauces"`): bouillon cubes,
spices, salts, vinegars and flavourings. The run manifest records each query.
Search-a-licious calls two fields `additives` and `categories`; they are
renamed to `additives_tags` and `categories_tags` when normalized, and raw
responses are kept as received.

The default run makes one request for each of six categories, at up to 20
products per category. Results are checked again for NOVA group 4 and
deduplicated by product code. The importer persists a local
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

The E-number range mapping does **not** prove that an additive is synthetic,
unsafe, or used for exactly one technological function. For example, E300-E399
includes more than antioxidants. The UI presents these as role proxies, not
scientific or regulatory determinations.

## USDA FoodData Central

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

## FooDB

### API (Food table only)

The adapter uses the supplied Food report endpoint and JSON request shape. Set
`FOODB_API_KEY` in the project-root `.env` file. It accepts up to five
food-name queries per run and imports only page 1. Raw responses and validated
source-shaped records are written to `data/raw/` and `data/staged/foodb/`; the
API key is not stored.

**Do not run this against the live service until FooDB's data license and
retention terms have been verified.** The Compound and Content API tables are
not implemented because their endpoint routes have not been confirmed.

```bash
python -m openfoodcl_ai.ingestion.foodb --food-name chickpeas mushrooms
```

### Saved API responses

For a locally saved FooDB API response in the documented
`{"status": 200, "value": [...]}` shape:

```bash
python -m openfoodcl_ai.ingestion.foodb --input-json /path/to/foodb-response.json
```

This mode needs no API key and makes no network requests. It preserves the
input JSON and stages validated Food-table records. The response's `licence`
field (for example, `DEMO`) is not proof of data reuse rights. For FooDB's bulk
downloads, use the release importer below.

### Bulk CSV and JSON releases

To stage compound-content data from the FooDB bulk CSV release
(`foodb_2020_4_7_csv.tar.gz`, about 950 MB, from the
[downloads page](https://foodb.ca/downloads)), extract the archive and point the
release importer at the extracted folder. Select compounds by FooDB public ID,
directly or from a text file with one ID per line (at most 200 per run):

```bash
python -m openfoodcl_ai.ingestion.foodb_csv \
  --csv-dir /path/to/foodb_2020_04_07_csv \
  --compound-id FDB000004 --compound-list /path/to/compounds.txt
```

It makes no network requests and does not copy the source files; the manifest
records their checksums instead. It stages the selected compounds, their
compound-type Content rows and the referenced foods under
`data/staged/foodb_csv/`, keeping every value as original text and blank amounts
as null. The manifest includes a quality summary: missing compound IDs, blank
amounts and units, duplicate food-compound pairs, and unit and citation-type
counts. The required columns come from public code that reads the 2020 release
and have not yet been checked against a local copy; an unexpected schema stops
the run.

The same importer reads FooDB's JSON release with `--json-dir`, pointed at a
folder holding `Compound.json`, `Content.json` and `Food.json`. Each file may be
a JSON array or one object per line, with the CSV column names as keys. JSON
records are staged unchanged under `data/staged/foodb_json/`, so numbers stay
numbers, and the quality summary is the same as for the CSV release. These file
names and the layout have not been checked against a real download; a missing
file or key stops the run.

```bash
python -m openfoodcl_ai.ingestion.foodb_csv \
  --json-dir /path/to/foodb_json --compound-id FDB000004
```

FooDB is reported as free for non-commercial use with attribution, but
commercial use or redistribution needs the authors' permission. Verify the
terms at <https://foodb.ca/about> before publishing anything derived from it.

## FlavorDB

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

## CulinaryDB

[CulinaryDB](https://cosylab.iiitd.edu.in/culinarydb/) is published by the same
IIIT-Delhi lab as FlavorDB, as one zip of four CSV files. Download
`CulinaryDB.zip` (5.3 MB) from its page and pass it to the importer, or pass a
folder holding the extracted CSV files:

```bash
python -m openfoodcl_ai.ingestion.culinarydb /path/to/CulinaryDB.zip
```

The importer reads the zip in memory (it never extracts it), makes no network
requests, and stages every table in about ten seconds. The release checked on
2026-12-03 (last modified 2022-02-04) contains:

| File | Staged as | Rows | Contents |
|---|---|---|---|
| `01_Recipe_Details.csv` | `recipes.jsonl` | 45,772 | Recipe ID, title, source website and cuisine (26 cuisines) |
| `02_Ingredients.csv` | `ingredients.jsonl` | 930 | Ingredient name, synonyms, entity ID (0–1002) and category |
| `03_Compound_Ingredients.csv` | `compound_ingredients.jsonl` | 103 | Mixtures such as garam masala, with entity ID (2000–2102) and constituent ingredients |
| `04_Recipe-Ingredients_Aliases.csv` | `recipe_ingredients.jsonl` | 456,279 | Each recipe's ingredients: original name, aliased name and entity ID |

Raw CSV copies and the manifest go to `data/raw/culinarydb/`; staged tables go
to `data/staged/culinarydb/` as JSON Lines (one record per line), with the
license and attribution in `source.json` and the manifest. Values are kept as
the original text, including trailing spaces in aliased names, and the
release's own column names are kept, including the compound table's lowercase
`entity_id` and its "Contituent Ingredients" spelling. Synonyms use `=` inside
multi-word names (for example `corn=flour`).

The run fails on a missing file or column, a malformed row, a non-numeric ID, a
repeated recipe or entity ID, or an entity ID used by both ingredients and
compound ingredients. Gaps that don't stop the run are counted in the
manifest's quality report. In the checked release, every recipe-ingredient row
resolves to a known recipe and entity, 23 recipes have no ingredients, and
37,714 recipe–entity pairs appear more than once (for example "capsicum" and
"green bell pepper" in the same recipe both map to bell pepper). The manifest
also records the zip's checksum and whether it matches the checked release.

Recipes come from four websites (Allrecipes, Food Network, Epicurious and
Tarla Dalal); the release has titles and ingredient lists, not instructions.
Its ingredient categories include `Additive`, with entries such as monosodium
glutamate, citric acid, pectin and food coloring, which makes it useful for
seeing how recipes use additives alongside whole ingredients.

CulinaryDB's page says its aliased ingredient names come "from FlavorDB or
Compound Ingredient", but it doesn't say that its entity IDs equal FlavorDB's.
Staged records therefore make no FlavorDB link, and the manifest marks the
equivalence as unconfirmed until it is checked against FlavorDB exports. The
warehouse build runs that check automatically: once FlavorDB entity files are
staged, it compares the names behind every shared ID and reports whether the
IDs can be treated as the same.

In the warehouse, CulinaryDB's 930 ingredients and 103 compound ingredients
form the shared ingredient list that other sources link to by name. In the
checked release, 49 cleaned names belong to more than one entry, mostly an
ingredient and a compound ingredient of the same name (Anchovy 720 and the
compound Anchovy 2073, which groups European anchovy and anchovy; recipes use
the compound). A food with one of those names is linked to every candidate for
review rather than confirmed. A few compound rows look wrong in the source,
such as compound "Cider Vinegar" whose synonym is "soy cream", which is another
reason those links are held for review.

CulinaryDB is licensed CC BY-NC-SA 3.0: non-commercial use only, with
attribution, and adaptations shared under the same license.

## PubChem

FlavorDB identifies each molecule by its PubChem compound ID (CID). The PubChem
lookup collects the CIDs from staged FlavorDB runs, or takes CIDs directly, and
fetches a fixed set of properties from PubChem's
[PUG-REST](https://pubchem.ncbi.nlm.nih.gov/docs/pug-rest) service:

```bash
python -m openfoodcl_ai.ingestion.pubchem --flavordb-run latest
python -m openfoodcl_ai.ingestion.pubchem --flavordb-run data/staged/flavordb/<run_id>
python -m openfoodcl_ai.ingestion.pubchem --cid 702 887
```

It requests `Title`, `IUPACName`, `MolecularFormula`, `MolecularWeight`,
`ExactMass`, `SMILES`, `ConnectivitySMILES`, `InChI`, `InChIKey`, `XLogP`,
`TPSA`, `HBondDonorCount` and `HBondAcceptorCount`. Raw responses and the
manifest go to `data/raw/pubchem/`; staged records go to
`data/staged/pubchem/<run_id>/compounds.json`. Each staged record keeps the
CID, a link to its PubChem page, the properties exactly as returned (PubChem
returns some numbers as text, such as `"MolecularWeight": "46.07"`), and the
FlavorDB entity IDs and molecule names it came from. A CID PubChem doesn't
know comes back with no properties and is listed as missing. The manifest also
counts molecules whose PubChem title differs from FlavorDB's name, a quick
check that FlavorDB's IDs point at the molecules it names.

**Request limits.** PubChem's
[usage policy](https://pubchem.ncbi.nlm.nih.gov/docs/programmatic-access) asks
for no more than 5 requests per second and blocks clients that keep exceeding
its limits; it offers no API keys. This lookup:

- sends 100 CIDs per request and at most 1,000 CIDs (10 requests) per run;
- waits at least one second between requests;
- reads PubChem's `X-Throttling-Control` header after every request, waits 10
  seconds before the next batch when PubChem reports heavy load (Red or
  Black), and stops the run if PubChem reports this client over its limit;
- retries a busy server (HTTP 503) twice, after 10 and 30 seconds.

Each raw file records the throttling header PubChem sent with it. During
testing on 2026-12-03, PubChem reported its service as overloaded (Black)
while this client's own usage stayed at 1–2% of its limit.

NCBI's [policies](https://www.ncbi.nlm.nih.gov/home/about/policies/) say NCBI
places no restrictions on the molecular data it holds, but some deposited
material carries its submitter's terms, which still apply.

## Planned sources (not implemented)

These candidates fill gaps the current sources leave. None has an importer yet,
and each still needs its access terms checked before any data is downloaded.
"Unconfirmed" means the source's own pages did not state it when checked on
2026-12-03.

| Source | Gap it fills | What is known | Still to check |
|---|---|---|---|
| [Pyrfume](https://pyrfume.org/) data (GoodScents, Leffingwell) | Human odor descriptors that FlavorDB lacks | Public GitHub repository; the MIT license covers the code, not the datasets. The GoodScents folder is a 2022 web scrape of The Good Scents Company site | Each dataset's upstream terms; Leffingwell's terms (in its readme PDF, not yet read) |
| [Recipe1M+](http://im2recipe.csail.mit.edu/) (MIT) | Large-scale recipe co-occurrence; about 50,000 recipes carry nutrition data | Project page says "code, data and models are publicly available" and gives citations | Dataset access page and terms of use (not linked from the project page); download size |
| [Food.com Recipes and Interactions](https://www.kaggle.com/datasets/shuyangli94/food-com-recipes-and-user-interactions) (Kaggle) | User ratings for preference models | Hosted on Kaggle | License, files and account requirements (the page did not render) |
| [Google Patents Public Data](https://github.com/google/patents-public-data) (BigQuery) | Evidence of whole-food replacements companies have patented for each additive role, such as natural colorants or clean-label emulsifiers | BigQuery dataset `patents-public-data.patents`, which Google's 2017 announcement described as "more than 90 million patent publications from 17 countries and US full text", provided by IFI CLAIMS Patent Services. That announcement credits it under CC BY 4.0. Public datasets can be queried without billing; "the first 1 TB per month is free". The example repository was archived on 2026-04-18 and says it is "not an official Google product" | The current data license (the CC BY 4.0 credit dates from 2017); table and field names; how much each query scans, since queries are paid for beyond the free tier |
| [Google Knowledge Graph Search API](https://developers.google.com/knowledge-graph) | Matching ingredient names across sources (for example "capsicum" and "bell pepper") during entity resolution | Read-only API returning schema.org entities with descriptions and a match score; needs an API key; governed by the Google APIs Terms of Service. Google warns it is "not suitable for use as a production-critical service" and is migrating it to Cloud Enterprise Knowledge Graph, which it tells new users to use instead | Quota and cost; caching and storage terms; the replacement product's terms. Some descriptions carry Wikipedia's CC BY-SA license |

Recipe1M+ and Food.com are large and their terms unconfirmed; Pyrfume's
datasets need per-dataset license review before use. Google Patents is the
most useful of the Google sources: query it narrowly (by classification code
and keywords) to stay within BigQuery's free tier. Because Google is moving
the Knowledge Graph Search API to a different product, entity resolution should
not depend on it; an open alternative such as Wikidata may suit better.
