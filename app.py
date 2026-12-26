import os
import pandas as pd
import streamlit as st
from nse import NSE

st.set_page_config(page_title="NSE Options Chain", page_icon="📊", layout="wide")

st.title("📊 NSE Options Chain")
st.caption("Live option chain data via NSE")

# Writable folder required by NSE.__init__ (especially on Streamlit Cloud)
DOWNLOAD_FOLDER = "/tmp/nse_downloads"
os.makedirs(DOWNLOAD_FOLDER, exist_ok=True)


@st.cache_data(ttl=60, show_spinner=False)
def fetch_option_chain(symbol: str = "NIFTY", indices: bool = True) -> dict:
    nse = None
    try:
        # FIX: pass download_folder to NSE.__init__()
        nse = NSE(download_folder=DOWNLOAD_FOLDER)

        # Support both snake_case and camelCase across nse versions
        if hasattr(nse, "option_chain"):
            try:
                return nse.option_chain(symbol=symbol, indices=indices)
            except TypeError:
                return nse.option_chain(symbol)
        elif hasattr(nse, "optionChain"):
            return nse.optionChain(symbol=symbol, indices=indices)
        else:
            raise AttributeError("No option_chain method found in NSE client")
    finally:
        if nse is not None:
            if hasattr(nse, "exit"):
                nse.exit()
            elif hasattr(nse, "close"):
                nse.close()


def extract_chain_df(raw: dict) -> pd.DataFrame:
    # Handle different NSE/nse-library JSON structures
    records = raw.get("records") or raw.get("filtered") or raw
    rows_data = records.get("data", []) if isinstance(records, dict) else []

    rows = []
    for item in rows_data:
        ce = item.get("CE") or {}
        pe = item.get("PE") or {}
        rows.append({
            "CE OI": ce.get("openInterest"),
            "CE Chg OI": ce.get("changeinOpenInterest"),
            "CE Volume": ce.get("totalTradedVolume"),
            "CE IV": ce.get("impliedVolatility"),
            "CE LTP": ce.get("lastPrice"),
            "CE Chg": ce.get("change"),
            "CE Bid": ce.get("bidprice"),
            "CE Ask": ce.get("askPrice"),
            "Strike": item.get("strikePrice"),
            "PE Bid": pe.get("bidprice"),
            "PE Ask": pe.get("askPrice"),
            "PE Chg": pe.get("change"),
            "PE LTP": pe.get("lastPrice"),
            "PE IV": pe.get("impliedVolatility"),
            "PE Volume": pe.get("totalTradedVolume"),
            "PE Chg OI": pe.get("changeinOpenInterest"),
            "PE OI": pe.get("openInterest"),
        })
    return pd.DataFrame(rows)


st.header("1. Option Chain Data")

try:
    with st.spinner("Loading option chain..."):
        data = fetch_option_chain(symbol="NIFTY", indices=True)

    records = data.get("records") or data.get("filtered") or data
    underlying = records.get("underlyingValue")
    if underlying is not None:
        st.metric("NIFTY Spot", f"{underlying:,.2f}")

    df = extract_chain_df(data)
    if df.empty:
        st.warning("No option chain data returned from NSE.")
    else:
        st.dataframe(df, use_container_width=True, hide_index=True)

except Exception as e:
    st.error(f"Failed to fetch option chain: {e}")