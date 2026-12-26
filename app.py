import os
import streamlit as st
import pandas as pd
from nse import NSE

# Page configuration
st.set_page_config(
    page_title="NSE Options Chain",
    page_icon="📊",
    layout="wide"
)

# Title and subtitle (matches your UI)
st.title("📊 NSE Options Chain")
st.caption("Live option chain data via NSE")


# Initialize NSE once per session with a writable download folder
@st.cache_resource
def init_nse():
    download_folder = "/tmp/nse_downloads"
    os.makedirs(download_folder, exist_ok=True)
    NSE.init(download_folder)
    return download_folder


# Initialize before fetching data
try:
    init_nse()
except Exception as e:
    st.error(f"Failed to initialize NSE client: {e}")
    st.stop()


def fetch_option_chain(symbol: str, expiry: str = None):
    """Fetch option chain data from NSE."""
    try:
        # Adjust method name if your NSE wrapper uses a different fetch call
        if hasattr(NSE, "get_option_chain"):
            data = NSE.get_option_chain(symbol)
        elif hasattr(NSE, "fetch_option_chain"):
            data = NSE.fetch_option_chain(symbol)
        elif hasattr(NSE, "option_chain"):
            data = NSE.option_chain(symbol)
        else:
            raise AttributeError(
                "NSE class does not have a recognized option chain fetch method."
            )
        return data
    except Exception as e:
        st.error(f"Failed to fetch option chain: {e}")
        return None


st.header("1. Option Chain Data")

# Inputs
col1, col2 = st.columns(2)
with col1:
    symbol = st.selectbox(
        "Select Symbol",
        ["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "RELIANCE", "TCS"]
    )
with col2:
    expiry = st.text_input("Expiry (optional, e.g., 26-Dec-2024)", value="")

if st.button("Fetch Option Chain", type="primary"):
    with st.spinner("Fetching live option chain data..."):
        data = fetch_option_chain(symbol, expiry)

        if data is not None:
            st.success(f"Option chain loaded for {symbol}")
            if isinstance(data, pd.DataFrame):
                st.dataframe(data, use_container_width=True)
            elif isinstance(data, dict):
                # Handle nested dict/list responses commonly returned by NSE
                if "records" in data and "data" in data["records"]:
                    df = pd.DataFrame(data["records"]["data"])
                    st.dataframe(df, use_container_width=True)
                else:
                    st.json(data)
            else:
                st.write(data)