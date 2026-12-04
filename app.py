import streamlit as st

from openfoodcl_ai.analytics.category_roles import analyze
from openfoodcl_ai.ingestion.open_food_facts import DEFAULT_CATEGORIES
from openfoodcl_ai.normalization.additives import FUNCTIONAL_ROLE_LABELS
from openfoodcl_ai.storage.products import CuratedDataError, load_latest_products
from openfoodcl_ai.ui.analysis import (
    category_label,
    evidence_rows,
    role_share_rows,
    top_tag_rows,
)

st.set_page_config(page_title="OpenFoodCL AI", layout="wide")

st.title("OpenFoodCL AI")
st.caption(
    "Find natural, whole-food alternatives to the additives in processed foods."
)

st.info(
    "This MVP currently supports browsing imported products and coarse additive "
    "role classifications. Replacement formulation generation is not implemented yet."
)

st.warning(
    "E-number ranges are only broad classification proxies; they do not prove an "
    "additive is synthetic, unsafe, or has one exact technological function. "
    "Any future generated formulation will require role-specific evidence and "
    "validation. Do not treat this explorer as food-safety guidance."
)

st.subheader("Imported sample")

try:
    products, manifest = load_latest_products()
except FileNotFoundError:
    st.info(
        "No Open Food Facts dataset has been imported yet. Review the source terms "
        "and follow the data import instructions in the project README."
    )
    st.stop()
except CuratedDataError as error:
    st.error(f"Could not load the curated product dataset: {error}")
    st.stop()

available_sodium = sum(product.sodium_mg_per_100g is not None for product in products)
metric_columns = st.columns(2)
metric_columns[0].metric("Products", len(products))
metric_columns[1].metric("With sodium data", available_sodium)

st.caption(
    f"Dataset refreshed: {manifest.get('fetched_at', 'unknown')} · "
    "Sodium is shown in mg per 100 g when reported by the source."
)

st.subheader("Additive roles by category")
st.caption(
    "Descriptive counts for this imported sample only. The sample is small, "
    "limited to NOVA group 4 products, and not representative of each category. "
    "A share says how many sampled products list an additive in that E-number "
    "range; it says nothing about health effects or why the additive is used. "
    "Products with neither additive tags nor an ingredient list are left out of "
    "the shares, because their additives are unknown. Ranges in brackets are "
    "95% intervals."
)
report = analyze(products, DEFAULT_CATEGORIES)
st.dataframe(evidence_rows(report), hide_index=True)
st.dataframe(role_share_rows(report), hide_index=True)
with st.expander("Most common additive tags in each role"):
    st.dataframe(top_tag_rows(report), hide_index=True)

st.subheader("Products")

category_options = {"All categories": None}
category_options.update(
    {
        category_label(summary.category): summary.category
        for summary in report.categories[1:]
    }
)
filter_columns = st.columns(2)
selected_category = category_options[
    filter_columns[0].selectbox("Filter by category", category_options)
]
# Shown label -> role key (FUNCTIONAL_ROLE_LABELS maps the other way).
role_filter_labels = {
    "All roles": None,
    **{label: role for role, label in FUNCTIONAL_ROLE_LABELS.items()},
}
selected_role_label = filter_columns[1].selectbox(
    "Filter by additive role", role_filter_labels
)
selected_role = role_filter_labels[selected_role_label]
visible_products = [
    product
    for product in products
    if (selected_category is None or selected_category in product.target_categories)
    and (
        selected_role is None or product.functional_role_counts.get(selected_role, 0) > 0
    )
]

rows = [
    {
        "Product": product.product_name,
        "Brand": product.brands or "Not available",
        "Matched categories": ", ".join(product.target_categories) or "Not available",
        "NOVA group": product.nova_group or "Not available",
        "Functional roles": ", ".join(
            f"{FUNCTIONAL_ROLE_LABELS[role]}: {count}"
            for role, count in product.functional_role_counts.items()
            if count > 0
        )
        or "No recognized E-number ranges",
        # Text throughout, so the column can mix amounts and "Not available".
        "Sodium (mg/100 g)": (
            f"{product.sodium_mg_per_100g:g}"
            if product.sodium_mg_per_100g is not None
            else "Not available"
        ),
        "Sodium data status": product.sodium_status,
        "Additives": ", ".join(product.additives_tags) or "Not available",
        "Ingredients": product.ingredients_text or "Not available",
        "Product data": product.source_url,
    }
    for product in visible_products
]
st.dataframe(rows, hide_index=True)

st.markdown(
    "Product data provided by [Open Food Facts](https://world.openfoodfacts.org/). "
    "The database is available under the "
    "[ODbL](https://opendatacommons.org/licenses/odbl/1-0/); individual contents "
    "are available under the "
    "[Database Contents License](https://opendatacommons.org/licenses/dbcl/1-0/). "
    "Data may be incomplete or inaccurate."
)
