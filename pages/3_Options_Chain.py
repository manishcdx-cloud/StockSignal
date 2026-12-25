
import streamlit as st
import pandas as pd
#import yfinance as yf
import get_nse_option_chain from nse_data

from datetime import datetime


# ---------------------------------------------------------
# PAGE CONFIGURATION
# ---------------------------------------------------------

st.set_page_config(
    page_title="NSE Options Chain | StockSignal",
    page_icon="📊",
    layout="wide",
)

st.title("📊 NSE Finance Options Chain")
st.caption("Testing Yahoo Finance option-chain availability")


# ---------------------------------------------------------
# DATA SOURCE INFORMATION
# ---------------------------------------------------------

st.warning(
    "Yahoo Finance does not reliably provide NSE index option-chain "
    "data through its Python API. This page tests availability. "
    "Missing data does not mean that no exchange contracts exist."
)


# ---------------------------------------------------------
# SYMBOL CONFIGURATION
# ---------------------------------------------------------

INDEX_SYMBOLS = {
    "NIFTY": "^NSEI",
    "BANK NIFTY": "^NSEBANK",
}


# ---------------------------------------------------------
# FETCH UNDERLYING DATA
# ---------------------------------------------------------

@st.cache_data(ttl=300, show_spinner=False)
def fetch_underlying(symbol):

    ticker = yf.Ticker(symbol)

    history = ticker.history(
        period="5d",
        interval="1d",
    )

    if history is None or history.empty:
        raise RuntimeError(
            "Yahoo Finance returned no underlying price data."
        )

    last_price = float(history["Close"].dropna().iloc[-1])

    return last_price, history


# ---------------------------------------------------------
# FETCH OPTION EXPIRIES
# ---------------------------------------------------------

@st.cache_data(ttl=300, show_spinner=False)
def fetch_expiries(symbol):

    ticker = yf.Ticker(symbol)

    expiries = ticker.options

    if not expiries:
        return []

    return list(expiries)


# ---------------------------------------------------------
# FETCH OPTION CHAIN
# ---------------------------------------------------------

@st.cache_data(ttl=300, show_spinner=False)
def fetch_option_chain(symbol, expiry):

    ticker = yf.Ticker(symbol)

    chain = ticker.option_chain(expiry)

    calls = chain.calls.copy()
    puts = chain.puts.copy()

    calls["option_type"] = "CE"
    puts["option_type"] = "PE"

    combined = pd.concat(
        [calls, puts],
        ignore_index=True,
    )

    return calls, puts, combined


# ---------------------------------------------------------
# DISPLAY HELPERS
# ---------------------------------------------------------

def display_option_table(frame):

    if frame is None or frame.empty:
        st.info("No contracts returned.")
        return

    preferred_columns = [
        "contractSymbol",
        "strike",
        "lastPrice",
        "bid",
        "ask",
        "volume",
        "openInterest",
        "impliedVolatility",
        "lastTradeDate",
    ]

    available_columns = [
        col for col in preferred_columns
        if col in frame.columns
    ]

    st.dataframe(
        frame[available_columns],
        use_container_width=True,
        hide_index=True,
    )


# ---------------------------------------------------------
# SIDEBAR
# ---------------------------------------------------------

st.sidebar.header("Data Settings")

selected_index = st.sidebar.selectbox(
    "Select Index",
    list(INDEX_SYMBOLS.keys()),
)

symbol = INDEX_SYMBOLS[selected_index]

if st.sidebar.button("Refresh Yahoo Data"):

    st.cache_data.clear()

    st.rerun()


# ---------------------------------------------------------
# UNDERLYING ANALYSIS
# ---------------------------------------------------------

st.header("1. Underlying Index")

try:

    with st.spinner("Fetching index data..."):

        last_price, history = fetch_underlying(symbol)

    st.metric(
        label=f"{selected_index} Last Available Close",
        value=f"{last_price:,.2f}",
    )

    st.caption(
        f"Latest available daily candle: "
        f"{history.index[-1]}"
    )

except Exception as error:

    st.error(
        f"Unable to fetch underlying data: {error}"
    )

    st.stop()


# ---------------------------------------------------------
# OPTION EXPIRY AVAILABILITY
# ---------------------------------------------------------

st.divider()

st.header("2. Available Option Expiries")

try:

    with st.spinner("Checking Yahoo Finance option expiries..."):

        expiries = fetch_expiries(symbol)

    if not expiries:

        st.error(
            "Yahoo Finance did not return any option expiries "
            f"for {selected_index} ({symbol})."
        )

        st.warning(
            "NSE option-chain data may not be supported by "
            "Yahoo Finance's Python API for this index."
        )

        st.info(
            "Underlying index data is available, but this does "
            "not establish that NSE option premiums, OI or volume "
            "are available."
        )

        st.stop()

    st.success(
        f"Yahoo Finance returned {len(expiries)} expiry dates."
    )

    selected_expiry = st.selectbox(
        "Select Expiry",
        expiries,
    )

    st.write(
        f"Selected expiry: **{selected_expiry}**"
    )

except Exception as error:

    st.error(
        f"Expiry lookup failed: {error}"
    )

    st.stop()


# ---------------------------------------------------------
# OPTION CHAIN
# ---------------------------------------------------------

st.divider()

st.header("3. Option Chain")

try:

    with st.spinner("Fetching calls and puts..."):

        calls, puts, combined = fetch_option_chain(
            symbol,
            selected_expiry,
        )

    if combined.empty:

        st.error(
            "Yahoo Finance returned an empty option chain."
        )

        st.stop()

    col1, col2 = st.columns(2)

    col1.metric(
        "Call Contracts",
        len(calls),
    )

    col2.metric(
        "Put Contracts",
        len(puts),
    )

    tab1, tab2, tab3 = st.tabs(
        ["Calls (CE)", "Puts (PE)", "Combined"]
    )

    with tab1:
        display_option_table(calls)

    with tab2:
        display_option_table(puts)

    with tab3:
        display_option_table(combined)

except Exception as error:

    st.error(
        f"Option-chain request failed: {error}"
    )

    st.stop()


# ---------------------------------------------------------
# PCR CALCULATION
# ---------------------------------------------------------

st.divider()

st.header("4. Put-Call Ratio")

if (
    "openInterest" in calls.columns
    and "openInterest" in puts.columns
):

    call_oi = pd.to_numeric(
        calls["openInterest"],
        errors="coerce",
    ).sum()

    put_oi = pd.to_numeric(
        puts["openInterest"],
        errors="coerce",
    ).sum()

    if call_oi > 0:

        pcr = put_oi / call_oi

        col1, col2, col3 = st.columns(3)

        col1.metric(
            "Total Call OI",
            f"{call_oi:,.0f}",
        )

        col2.metric(
            "Total Put OI",
            f"{put_oi:,.0f}",
        )

        col3.metric(
            "PCR (OI)",
            f"{pcr:.3f}",
        )

        st.caption(
            "PCR is calculated using the contracts returned "
            "by Yahoo Finance. It is not an exchange-verified "
            "complete NSE option-chain PCR."
        )

    else:

        st.warning(
            "Call OI is unavailable or zero. PCR cannot be calculated."
        )

else:

    st.warning(
        "Open Interest fields are unavailable. PCR cannot be calculated."
    )


# ---------------------------------------------------------
# DATA QUALITY
# ---------------------------------------------------------

st.divider()

st.header("5. Data Quality Check")

st.write(
    f"**Underlying:** {selected_index}"
)

st.write(
    f"**Yahoo symbol:** {symbol}"
)

st.write(
    f"**Expiry:** {selected_expiry}"
)

st.write(
    f"**Fetched at:** {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}"
)

if "lastTradeDate" in combined.columns:

    valid_trades = combined["lastTradeDate"].notna().sum()

    st.write(
        f"**Contracts with a trade timestamp:** "
        f"{valid_trades} / {len(combined)}"
    )

st.caption(
    "This timestamp indicates when StockSignal fetched the data, "
    "not when the underlying exchange last updated it."
)


# ---------------------------------------------------------
# EXPORT
# ---------------------------------------------------------

st.divider()

st.header("6. Export Data")

csv_data = combined.to_csv(
    index=False
).encode("utf-8")

st.download_button(
    label="Download Option Chain CSV",
    data=csv_data,
    file_name=(
        f"{selected_index.replace(' ', '_')}_"
        f"{selected_expiry}_options.csv"
    ),
    mime="text/csv",
)

st.caption(
    "Research and testing only. Do not use unverified or delayed "
    "data to generate live trading instructions."
)
