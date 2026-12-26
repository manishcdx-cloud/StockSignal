import streamlit as st
import pandas as pd
from datetime import datetime
from nse_data import get_nse_option_chain

# ---------------------------------------------------------
# PAGE CONFIGURATION
# ---------------------------------------------------------
st.set_page_config(
    page_title="NSE Options Chain | StockSignal",
    page_icon="📊",
    layout="wide",
)

st.title("📊 NSE Options Chain")
st.caption("Live option chain data via NSE")

# ---------------------------------------------------------
# SIDEBAR
# ---------------------------------------------------------
st.sidebar.header("Settings")

selected_index = st.sidebar.selectbox(
    "Select Index",
    ["NIFTY", "BANKNIFTY"],
)

if st.sidebar.button("Refresh Data"):
    st.cache_data.clear()
    st.rerun()

# ---------------------------------------------------------
# FETCH DATA
# ---------------------------------------------------------
st.header("1. Option Chain Data")

try:
    with st.spinner(f"Fetching {selected_index} option chain..."):
        calls, puts, expiries, spot, pcr, selected_expiry = get_nse_option_chain(selected_index)

    # Spot & PCR
    col1, col2, col3 = st.columns(3)
    col1.metric("Spot Price", f"{spot:,.2f}")
    col2.metric("PCR (OI)", f"{pcr:.3f}" if pcr else "N/A")
    col3.metric("Expiry", selected_expiry)

    st.caption(f"Fetched at: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

except Exception as e:
    st.error(f"Failed to fetch option chain: {e}")
    st.stop()

# ---------------------------------------------------------
# EXPIRY SELECTION (optional re-fetch)
# ---------------------------------------------------------
if expiries:
    st.subheader("Available Expiries")
    chosen_expiry = st.selectbox("Select Expiry", expiries, index=0)

    if chosen_expiry != selected_expiry:
        try:
            with st.spinner("Loading selected expiry..."):
                calls, puts, _, spot, pcr, selected_expiry = get_nse_option_chain(
                    selected_index, expiry=chosen_expiry
                )
            st.success(f"Loaded expiry: {selected_expiry}")
        except Exception as e:
            st.warning(f"Could not load selected expiry: {e}")

# ---------------------------------------------------------
# CALLS & PUTS TABS
# ---------------------------------------------------------
st.divider()
st.header("2. Option Chain")

tab1, tab2, tab3 = st.tabs(["Calls (CE)", "Puts (PE)", "Combined Summary"])

def clean_display(df):
    if df is None or df.empty:
        return pd.DataFrame()
    # Keep useful columns if they exist
    preferred = [
        "strikePrice", "lastPrice", "bidPrice", "askPrice",
        "openInterest", "changeinOpenInterest", "impliedVolatility",
        "totalTradedVolume", "underlyingValue"
    ]
    cols = [c for c in preferred if c in df.columns]
    return df[cols] if cols else df

with tab1:
    st.subheader("Calls")
    st.dataframe(clean_display(calls), use_container_width=True, hide_index=True)

with tab2:
    st.subheader("Puts")
    st.dataframe(clean_display(puts), use_container_width=True, hide_index=True)

with tab3:
    st.subheader("Summary")
    if not calls.empty and not puts.empty:
        summary = pd.DataFrame({
            "Metric": ["Total Call OI", "Total Put OI", "PCR"],
            "Value": [
                int(calls["openInterest"].sum()) if "openInterest" in calls.columns else 0,
                int(puts["openInterest"].sum()) if "openInterest" in puts.columns else 0,
                f"{pcr:.3f}" if pcr else "N/A"
            ]
        })
        st.dataframe(summary, use_container_width=True, hide_index=True)
    else:
        st.info("No data available for summary.")

# ---------------------------------------------------------
# EXPORT
# ---------------------------------------------------------
st.divider()
st.header("3. Export")

if not calls.empty or not puts.empty:
    combined = pd.concat([
        calls.assign(option_type="CE"),
        puts.assign(option_type="PE")
    ], ignore_index=True)

    csv = combined.to_csv(index=False).encode("utf-8")
    st.download_button(
        label="Download Option Chain (CSV)",
        data=csv,
        file_name=f"{selected_index}_{selected_expiry}_option_chain.csv",
        mime="text/csv",
    )
else:
    st.info("No data to export.")

st.divider()
st.caption(
    "Data sourced from NSE via the unofficial `nse` library. "
    "Use for research and analysis only. Not financial advice."
)