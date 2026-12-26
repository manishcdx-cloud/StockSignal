
import streamlit as st
import pandas as pd
import pytz
from datetime import datetime

from options_data_engine import (
    SYMBOL_MAP,
    get_expiry_dates,
    fetch_option_chain,
)

# ==================================================
# PAGE CONFIGURATION
# ==================================================

st.set_page_config(
    page_title="Options Data | StockSignal",
    page_icon="📊",
    layout="wide"
)

IST = pytz.timezone("Asia/Kolkata")

st.title("📊 Options Market Data")
st.caption("Options Chain | Open Interest | Market Analytics")

# ==================================================
# HELPER FUNCTIONS
# ==================================================

def format_number(value):
    try:
        return f"{float(value):,.0f}"
    except (ValueError, TypeError):
        return "N/A"


def get_max_oi_strike(df, column):
    valid_df = df.dropna(subset=[column])

    if valid_df.empty:
        return None

    row = valid_df.loc[valid_df[column].idxmax()]
    return row["strike"]


# ==================================================
# SIDEBAR
# ==================================================

st.sidebar.header("Market Settings")

symbols = list(SYMBOL_MAP.keys())

if not symbols:
    st.error("No symbols are configured in options_data_engine.py")
    st.stop()

symbol = st.sidebar.selectbox(
    "Select Underlying",
    symbols,
    index=0
)

if st.sidebar.button("🔄 Refresh Data", use_container_width=True):
    st.cache_data.clear()
    st.session_state.pop("options_data_result", None)
    st.session_state.pop("options_data_symbol", None)
    st.rerun()

# ==================================================
# EXPIRY SELECTION
# ==================================================

st.subheader("1. Select Contract Expiry")

try:
    expiries = get_expiry_dates(symbol)

    if expiries:
        expiry = st.selectbox(
            "Expiry Date",
            expiries
        )
    else:
        expiry = None
        st.warning(
            "Expiry dates are currently unavailable. "
            "The backend will attempt to use its default expiry."
        )

except Exception as e:
    expiry = None
    st.warning(f"Could not retrieve expiry dates: {e}")

st.divider()

# ==================================================
# FETCH OPTION CHAIN
# ==================================================

st.subheader("2. Fetch Options Chain")

if st.button(
    "📥 Load Options Data",
    type="primary",
    use_container_width=True
):

    with st.spinner(f"Fetching {symbol} options data..."):

        try:
            df = fetch_option_chain(
                symbol=symbol,
                expiry=expiry
            )

            if df is None or df.empty:

                st.session_state.pop("options_data_result", None)
                st.session_state.pop("options_data_symbol", None)

                st.error("No options data received from the data providers.")

                st.info(
                    "Possible reasons:\n"
                    "- Data provider is temporarily unavailable.\n"
                    "- NSE access is restricted.\n"
                    "- Selected expiry is unavailable.\n"
                    "- Provider response format has changed."
                )

            else:

                required_columns = [
                    "strike",
                    "call_ltp",
                    "put_ltp",
                    "call_oi",
                    "put_oi",
                ]

                missing_columns = [
                    col for col in required_columns
                    if col not in df.columns
                ]

                if missing_columns:

                    st.error(
                        f"Required columns missing: {missing_columns}"
                    )

                    st.session_state.pop("options_data_result", None)
                    st.session_state.pop("options_data_symbol", None)

                else:

                    df = df.copy()

                    for col in required_columns:
                        df[col] = pd.to_numeric(
                            df[col],
                            errors="coerce"
                        )

                    df = df.dropna(
                        subset=["strike"]
                    )

                    df = df.sort_values(
                        "strike"
                    ).reset_index(drop=True)

                    if df.empty:
                        st.error("No valid option contracts found.")
                        st.session_state.pop("options_data_result", None)
                        st.session_state.pop("options_data_symbol", None)

                    else:
                        st.session_state["options_data_result"] = df
                        st.session_state["options_data_symbol"] = symbol
                        st.session_state["options_data_expiry"] = expiry

                        st.success(
                            f"Successfully loaded {len(df)} option contracts."
                        )

        except Exception as e:

            st.error(f"Options data fetch failed: {e}")

# ==================================================
# DISPLAY LOADED DATA
# ==================================================

df = st.session_state.get("options_data_result")

loaded_symbol = st.session_state.get("options_data_symbol")

if (
    df is not None
    and not df.empty
    and loaded_symbol == symbol
):

    st.divider()

    st.subheader("3. Market Overview")

    total_call_oi = df["call_oi"].sum()
    total_put_oi = df["put_oi"].sum()

    total_call_volume = (
        df["call_volume"].sum()
        if "call_volume" in df.columns
        else None
    )

    total_put_volume = (
        df["put_volume"].sum()
        if "put_volume" in df.columns
        else None
    )

    col1, col2, col3 = st.columns(3)

    col1.metric(
        "Total Contracts",
        format_number(len(df))
    )

    col2.metric(
        "Total Call OI",
        format_number(total_call_oi)
    )

    col3.metric(
        "Total Put OI",
        format_number(total_put_oi)
    )

    # ==================================================
    # OPTIONS ANALYTICS
    # ==================================================

    st.subheader("4. Options Analytics")

    pcr = (
        total_put_oi / total_call_oi
        if total_call_oi > 0
        else 0
    )

    max_call_strike = get_max_oi_strike(
        df,
        "call_oi"
    )

    max_put_strike = get_max_oi_strike(
        df,
        "put_oi"
    )

    col1, col2, col3 = st.columns(3)

    col1.metric(
        "Put Call Ratio (PCR)",
        f"{pcr:.3f}"
    )

    col2.metric(
        "Highest Call OI Strike",
        format_number(max_call_strike)
        if max_call_strike is not None
        else "N/A"
    )

    col3.metric(
        "Highest Put OI Strike",
        format_number(max_put_strike)
        if max_put_strike is not None
        else "N/A"
    )

    # ==================================================
    # OPEN INTEREST INTERPRETATION
    # ==================================================

    st.subheader("5. Open Interest Analysis")

    if pcr > 1.2:
        st.info(
            "PCR is relatively high. Put Open Interest is greater "
            "than Call Open Interest."
        )

    elif 0 < pcr < 0.8:
        st.info(
            "PCR is relatively low. Call Open Interest is greater "
            "than Put Open Interest."
        )

    elif pcr > 0:
        st.info(
            "PCR is within a moderate range. "
            "Confirm market direction using price action."
        )

    else:
        st.warning("PCR cannot be calculated from the available data.")

    # ==================================================
    # OPEN INTEREST CHART
    # ==================================================

    st.subheader("6. Open Interest Chart")

    chart_df = df.set_index("strike")[
        ["call_oi", "put_oi"]
    ]

    chart_df = chart_df.dropna(how="all")

    if not chart_df.empty:
        st.bar_chart(chart_df)
    else:
        st.info("Open Interest chart is unavailable.")

    # ==================================================
    # LTP CHART
    # ==================================================

    st.subheader("7. Option Premium Chart")

    premium_df = df.set_index("strike")[
        ["call_ltp", "put_ltp"]
    ]

    premium_df = premium_df.dropna(how="all")

    if not premium_df.empty:
        st.line_chart(premium_df)
    else:
        st.info("Option premium chart is unavailable.")

    # ==================================================
    # OPTION CHAIN TABLE
    # ==================================================

    st.subheader("8. Complete Option Chain")

    display_df = df.copy()

    display_df = display_df.rename(
        columns={
            "strike": "Strike Price",
            "call_ltp": "Call LTP",
            "put_ltp": "Put LTP",
            "call_oi": "Call OI",
            "put_oi": "Put OI",
            "call_volume": "Call Volume",
            "put_volume": "Put Volume",
        }
    )

    st.dataframe(
        display_df,
        use_container_width=True,
        hide_index=True
    )

    # ==================================================
    # DOWNLOAD CSV
    # ==================================================

    st.subheader("9. Download Data")

    csv_data = df.to_csv(index=False).encode("utf-8")

    st.download_button(
        label="⬇️ Download Options Chain CSV",
        data=csv_data,
        file_name=f"{symbol}_options_chain.csv",
        mime="text/csv",
        use_container_width=True
    )

    st.caption(
        f"Underlying: {symbol} | "
        f"Expiry: {st.session_state.get('options_data_expiry') or 'Default'}"
    )

else:

    st.info(
        "Select an underlying and expiry, then click "
        "'Load Options Data' to retrieve the option chain."
    )

# ==================================================
# FOOTER
# ==================================================

st.divider()

st.caption(
    "Last page refresh: "
    f"{datetime.now(IST).strftime('%d-%m-%Y %H:%M:%S')} IST"
)

st.caption(
    "StockSignal | Market data is for research and educational purposes. "
    "Verify data accuracy before making trading decisions."
)
