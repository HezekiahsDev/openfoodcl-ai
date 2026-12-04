import streamlit as st

from openfoodcl_ai.normalization.additives import FUNCTIONAL_ROLE_LABELS
from openfoodcl_ai.storage.products import CuratedDataError, load_latest_products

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

st.subheader("Imported products")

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

# Shown label -> role key (FUNCTIONAL_ROLE_LABELS maps the other way).
role_filter_labels = {
    "All roles": None,
    **{label: role for role, label in FUNCTIONAL_ROLE_LABELS.items()},
}
selected_role_label = st.selectbox("Filter by additive role", role_filter_labels)
selected_role = role_filter_labels[selected_role_label]
visible_products = (
    products
    if selected_role is None
    else [
        product
        for product in products
        if product.functional_role_counts.get(selected_role, 0) > 0
    ]
)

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
        "Sodium (mg/100 g)": (
            product.sodium_mg_per_100g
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
