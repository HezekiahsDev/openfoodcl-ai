# Product Requirements Document

## 1. Product summary

**Product name:** OpenFoodCL AI

The product helps users replace synthetic and highly processed additives in food with natural, whole-food alternatives. It identifies the additives in processed products, groups them into six broad functional roles (colorants, preservatives, antioxidants/acidity regulators, emulsifiers/thickeners, flavor enhancers, and intense sweeteners), and researches whole-food ingredients that can fill the same role. It combines public food data with transparent classification, source provenance, and evidence-gated candidate generation in an interactive web app.

The product is a research and ideation aid, not a medical, nutrition, food-safety, or commercial formulation authority. A generated blend is a starting point for testing; it is not guaranteed to taste equivalent, be healthier, or perform as a preservative.

## 2. Problem and opportunity

People interested in understanding and reformulating processed foods often lack an accessible way to:

- Identify additive tags associated with broad functional roles across food categories.
- Find candidate whole-food ingredients with relevant culinary or functional evidence.
- Compare available nutrition data and understand its limitations.
- Explore candidate formulations without confusing classification or similarity with proof of safety or equivalence.

The project provides an approachable, data-backed exploration workflow rather than making unsupported health or safety claims.

## 3. Product vision

Make food reformulation exploration more accessible by bringing product-additive, ingredient, culinary, and nutrition evidence into one transparent tool across six additive-role groups.

## 4. Target users

### Primary

- Home cooks and food hobbyists exploring lower-additive ingredient ideas across food categories.
- Data-science learners exploring an end-to-end data product.

### Secondary

- Nutrition and culinary educators exploring ingredient data.
- Small food businesses seeking early-stage ideation. They must independently validate any formulation before use or sale.

## 5. Goals and success measures

### MVP goals

1. Ingest a bounded sample of products from multiple global food categories.
2. Group additive tags into six broad E-number role ranges and explain the limits of that classification.
3. Let users explore candidate whole-food alternatives by role, with recipes only when role-specific evidence supports them.
4. Show source provenance, data coverage, estimates, and missing values.
5. Support repeatable ingestion and transformation of versioned source data.

### Initial success measures

- A user can filter products by an additive-role proxy and understand that it does not establish synthetic origin, health risk, or exact function.
- Every displayed nutrient value and ingredient fact can be traced to a source and data version.
- The system never presents a blend that violates a selected hard constraint.
- Refreshes are observable and do not silently replace a previously successful dataset with incomplete data.
- Users can report a bad match or data issue for later review.

These are product acceptance measures; they do not imply clinical or sensory efficacy.

## 6. Scope

### MVP (initial release)

- A bounded, multi-category Open Food Facts sample across seasonings, sauces, beverages, snacks, desserts, and plant-based foods, retaining only products explicitly tagged NOVA group 4 for the initial product audit.
- Six coarse E-number range groups: colorants (E100-E199), preservatives (E200-E299), antioxidants/acidity regulators (E300-E399), emulsifiers/thickeners (E400-E499), flavor enhancers (E600-E699), and intense sweeteners (E950-E969).
- Clear labeling that E-number ranges are classification proxies, not proof an additive is synthetic, unsafe, or used for only one technological function.
- Source-aware cleaning, product de-duplication, quality flags, and provenance.
- Role-based candidate generation only when relevant ingredient and functional evidence is available.
- A Streamlit web interface with:
  - Product and additive-role explorer.
  - Candidate recipe/detail view with evidence and limitations.
  - Nutrition comparison where values and serving bases are comparable.
- Preservation-role support is research discovery only: no preservative use levels, shelf-life instructions, or claims that a candidate controls microbial growth.
- Local-first deployment suitable for CPU-only hardware.
- Manual, rate-limited refresh for supported dynamic sources.

### Later releases, not MVP commitments

- Barcode scanning, user-uploaded labels, mobile app, and commercial manufacturer workflows.
- Large-scale multi-user hosting, paid APIs, or automated purchasing integrations.
- Sensory-equivalence prediction or claims of health outcomes.

External laboratory validation, regulated commercial formulation, and real-time global product coverage remain out of scope.

## 7. Product principles

- **Evidence before assertion:** show sources, dates, missingness, and uncertainty.
- **Hard constraints are hard:** never knowingly return a recipe violating the user's stated exclusions or numeric limits.
- **No blanket “chemical-free” or “healthier” claims:** all foods are chemical substances; compare defined properties such as sodium per serving.
- **Explain recommendations:** users can see why ingredients were selected and which evidence is absent.
- **Global, not one-size-fits-all:** availability, ingredient names, culinary practice, and regulations vary by region.
- **Respect source terms:** each dataset's license, attribution, and redistribution restrictions must be reviewed and recorded before use.

## 8. User experience overview

1. User explores products or chooses one of the six additive-role groups.
2. The app shows the additive tags, coarse role classification, matched product categories, and data coverage.
3. Where role-specific references support it, the app presents candidate whole-food ideas or an experimental recipe with its evidence and limitations.
4. The user reviews source-backed nutrition information and missing data.
5. The app returns an explicit no-evidence state rather than a fabricated formulation when matching evidence is insufficient.

If data is insufficient, constraints are infeasible, or no suitable candidates exist, the app explains that it cannot produce a recommendation rather than returning a success-shaped guess.

## 9. Risks and dependencies

| Risk or dependency | Product response |
|---|---|
| Inconsistent ingredient names and units across datasets | Normalize names and units, retain original values, and expose match confidence |
| Sparse flavor or nutrient coverage | Show coverage gaps; do not infer missing values as zero |
| Dataset license or access changes | Keep a source register, retrieve only permitted data, and make refresh failures visible |
| Recipe dataset availability or terms | Treat recipe-pairing data as optional until terms are verified |
| User interprets a suggestion as clinically healthier | Limit comparisons to explicit measured values and include prominent disclaimers |
| Allergens or dietary tags are incomplete | Treat exclusions conservatively; disclose metadata coverage and avoid claiming allergen safety |
| Optimization yields impractical or unpleasant ratios | Enforce practical bounds and label output as a testable starting point; collect feedback |
| “Natural” or “processed” labels vary by jurisdiction | Avoid universal classifications; show the classification source and definition |

## 10. Open product decisions

- Which minimum ingredient evidence is required for generating a recipe in each role?
- Which regions, languages, measurement units, and dietary labels are required at launch?
- Which sources can support non-flavor roles such as color and texture under compatible terms?
- What minimum evidence coverage is required before showing a nutrition comparison?
- Is user feedback stored locally only, or collected by a hosted service?

## 11. Release outline

1. **Foundation:** source/license register, schemas, multi-category Open Food Facts ingestion, bounded USDA FoodData Central nutrition searches, quality checks, and additive-role classification.
2. **Analysis:** descriptive audits by product category and additive role.
3. **Evidence catalogue:** curated role-specific candidate ingredients with provenance and limitations.
4. **Recommendation prototype:** candidate retrieval, safe role-specific constraints, and offline fixtures.
5. **MVP UI:** role explorer, evidence display, candidate generation where supported, and explicit no-evidence states.
6. **Refresh and release:** documented, rate-limited refresh and user-facing limitations.