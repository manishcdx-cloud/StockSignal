
import streamlit as st
import pandas as pd
from datetime import datetime
import pytz

from options_data import (
    SYMBOL_MAP,
    get_expiry_dates,
    fetch_option_chain,
)

st.set_page_config(
    page_title="Options Data | StockSignal",
    page_icon="📊",
    layout="wide"
)

st.title("📊 Options Market Data")
st.caption("NSE options data dashboard")

IST = pytz.timezone("Asia/Kolkata")

# Sidebar
st.sidebar.header("Settings")

symbol = st.sidebar.selectbox(
    "Select Symbol",
    list(SYMBOL_MAP.keys()),
    index=0
)

if st.sidebar.button("Refresh Data"):
    st.cache_data.clear()
    st.rerun()

# Expiry selection
st.subheader("1. Contract Expiry")

expiries = get_expiry_dates(symbol)

if expiries:
    expiry = st.selectbox(
        "Select Expiry",
        expiries
    )
else:
    expiry = None
    st.warning(
        "Expiry dates could not be retrieved. "
        "Trying the default available contract."
    )

# Fetch option chain
st.divider()
st.subheader("2. Options Chain")

if st.button("Load Options Data", type="primary"):

    with st.spinner("Fetching options data..."):

        try:
            df = fetch_option_chain(
                symbol=symbol,
                expiry=expiry
            )

            if df is None or df.empty:

                st.error(
                    "No options data received from the data providers."
                )

                st.info(
                    "Possible reasons: NSE access restrictions, "
                    "provider downtime, or unsupported response format."
                )

            else:

                st.session_state["options_data_result"] = df
                st.session_state["options_data_symbol"] = symbol

        except Exception as e:
            st.error(f"Data fetch failed: {e}")

# Display previously fetched data
df = st.session_state.get("options_data_result")

if (
    df is not None
    and st.session_state.get("options_data_symbol") == symbol
):

    st.success(f"Loaded {len(df)} option contracts")

    col1, col2, col3 = st.columns(3)

    col1.metric("Total Contracts", len(df))

    col2.metric(
        "Call OI",
        f"{df['call_oi'].sum():,.0f}"
    )

    col3.metric(
        "Put OI",
        f"{df['put_oi'].sum():,.0f}"
    )

    st.subheader("3. Option Chain Data")

    st.dataframe(
        df,
        use_container_width=True,
        hide_index=True
    )

    st.subheader("4. Options Analytics")

    total_call_oi = df["call_oi"].sum()
    total_put_oi = df["put_oi"].sum()

    pcr = (
        total_put_oi / total_call_oi
        if total_call_oi > 0 else 0
    )

    c1, c2 = st.columns(2)

    c1.metric("Put Call Ratio", f"{pcr:.3f}")

    max_call_oi = df.loc[
        df["call_oi"].idxmax(), "strike"
    ]

    max_put_oi = df.loc[
        df["put_oi"].idxmax(), "strike"
    ]

    c2.metric("Highest OI Strike (Call)", max_call_oi)

    st.write(
        f"**Highest OI Strike (Put):** {max_put_oi}"
    )

    st.subheader("5. Open Interest Chart")

    chart_df = df.set_index("strike")[
        ["call_oi", "put_oi"]
    ]

    st.bar_chart(chart_df)

    st.download_button(
        "Download Options Data CSV",
        df.to_csv(index=False),
        file_name=f"{symbol}_options_data.csv",
        mime="text/csv"
    )

else:
    st.info(
        "Select a symbol and click Load Options Data "
        "to retrieve the option chain."
    )

st.divider()

st.caption(
    f"Last page refresh: "
    f"{datetime.now(IST).strftime('%d-%m-%Y %H:%M:%S')} IST"
)

st.caption(
    "Data is for research purposes. "
    "Verify market data before making trading decisions."
)
