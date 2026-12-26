from pathlib import Path
import pandas as pd
import streamlit as st
from nse import NSE

# Page config
st.set_page_config(page_title="NSE Options Chain", page_icon="📊", layout="wide")

st.title("📊 NSE Options Chain")
st.caption("Live option chain data via NSE")


def get_download_folder() -> str:
    """Create and return a writable folder for NSE cookies/files."""
    folder = Path("nse_downloads")
    folder.mkdir(parents=True, exist_ok=True)
    return str(folder)


@st.cache_data(ttl=60, show_spinner=False)
def fetch_option_chain(symbol: str, indices: bool, expiry_date: str | None = None) -> dict:
    """
    Fetch option chain from NSE.
    NOTE: NSE requires download_folder as a positional/keyword argument.
    """
    download_folder = get_download_folder()

    # Correct initialization: pass download_folder
    with NSE(download_folder=download_folder) as nse:
        data = nse.optionChain(
            symbol=symbol,
            indices=indices,
            expiry_date=expiry_date,
        )
        return data


def build_option_chain_df(chain_data: dict) -> pd.DataFrame:
    """Flatten NSE option chain JSON into a DataFrame (CE | Strike | PE)."""
    rows = []
    for item in chain_data.get("data", []):
        ce = item.get("CE", {}) or {}
        pe = item.get("PE", {}) or {}

        rows.append(
            {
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
            }
        )
    return pd.DataFrame(rows)


# Sidebar controls
with st.sidebar:
    st.header("Filters")
    symbol = st.selectbox(
        "Select Symbol",
        ["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "RELIANCE", "TCS"],
        index=0,
    )
    is_index = st.checkbox("Index Option", value=symbol in ["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY"])

st.subheader("1. Option Chain Data")

try:
    # First fetch (nearest expiry) to get available expiry dates
    with st.spinner("Fetching option chain..."):
        initial_chain = fetch_option_chain(symbol=symbol, indices=is_index)

    expiry_dates = initial_chain.get("expiryDates", [])
    underlying = initial_chain.get("underlyingValue")

    if underlying:
        st.metric("Underlying Value", f"{underlying:,.2f}")

    selected_expiry = st.selectbox("Select Expiry Date", expiry_dates, index=0)

    # Fetch for selected expiry
    if selected_expiry:
        chain_data = fetch_option_chain(symbol=symbol, indices=is_index, expiry_date=selected_expiry)
    else:
        chain_data = initial_chain

    df = build_option_chain_df(chain_data)

    if df.empty:
        st.warning("No option chain rows returned.")
    else:
        st.dataframe(df, use_container_width=True, hide_index=True)

    with st.expander("Raw JSON Response"):
        st.json(chain_data)

except Exception as e:
    st.error(f"Failed to fetch option chain: {e}")