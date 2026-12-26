import os
import pandas as pd
import streamlit as st

# ---------------- Page Config ----------------
st.set_page_config(
    page_title="NSE Options Chain",
    page_icon="📊",
    layout="wide"
)

st.title("📊 NSE Options Chain")
st.caption("Live option chain data via NSE")

# ---------------- NSE Initialization ----------------
DOWNLOAD_FOLDER = "/tmp/nse_downloads"
os.makedirs(DOWNLOAD_FOLDER, exist_ok=True)


@st.cache_resource
def init_nse():
    try:
        from nse import NSE
    except ImportError:
        st.error("Python package 'nse' is not installed. Add `nse` to requirements.txt.")
        st.stop()

    # FIX: pass required positional argument download_folder
    NSE.init(DOWNLOAD_FOLDER)
    return NSE


try:
    NSE = init_nse()
except Exception as e:
    st.error(f"Failed to initialize NSE: {e}")
    st.stop()


# ---------------- Data Fetcher ----------------
def get_option_chain(symbol: str):
    try:
        # Try common NSE library methods
        if hasattr(NSE, "option_chain"):
            data = NSE.option_chain(symbol)
        elif hasattr(NSE, "get_option_chain"):
            data = NSE.get_option_chain(symbol)
        elif hasattr(NSE, "fetch_option_chain"):
            data = NSE.fetch_option_chain(symbol)
        else:
            raise AttributeError(
                "No option_chain / get_option_chain / fetch_option_chain method found on NSE."
            )
        return data
    except Exception as e:
        st.error(f"Failed to fetch option chain: {e}")
        return None


def normalize_chain(data):
    """Convert NSE response dict/DataFrame into a clean DataFrame."""
    if isinstance(data, pd.DataFrame):
        return data

    if isinstance(data, dict):
        records = data.get("records", data)
        rows = records.get("data", []) if isinstance(records, dict) else records

        if not rows:
            return pd.DataFrame()

        parsed = []
        for item in rows:
            ce = item.get("CE", {}) or {}
            pe = item.get("PE", {}) or {}
            parsed.append({
                "Strike": item.get("strikePrice"),
                "Expiry": item.get("expiryDate"),
                "CE OI": ce.get("openInterest"),
                "CE Change OI": ce.get("changeinOpenInterest"),
                "CE Volume": ce.get("totalTradedVolume"),
                "CE LTP": ce.get("lastPrice"),
                "CE IV": ce.get("impliedVolatility"),
                "PE OI": pe.get("openInterest"),
                "PE Change OI": pe.get("changeinOpenInterest"),
                "PE Volume": pe.get("totalTradedVolume"),
                "PE LTP": pe.get("lastPrice"),
                "PE IV": pe.get("impliedVolatility"),
            })
        return pd.DataFrame(parsed)

    return pd.DataFrame()


# ---------------- UI ----------------
st.header("1. Option Chain Data")

c1, c2, c3 = st.columns(3)
with c1:
    symbol = st.selectbox(
        "Symbol",
        ["NIFTY", "BANKNIFTY", "FINNIFTY", "MIDCPNIFTY", "RELIANCE", "TCS", "HDFCBANK", "INFY"]
    )
with c2:
    expiry_filter = st.text_input("Expiry filter (optional, e.g., 26-Dec-2024)", "")
with c3:
    auto_refresh = st.checkbox("Auto refresh every 30s", value=False)

if auto_refresh:
    st.markdown(
        """<meta http-equiv="refresh" content="30">""",
        unsafe_allow_html=True
    )

data = get_option_chain(symbol)
df = normalize_chain(data)

if df.empty:
    st.warning("No option chain rows returned for this symbol.")
else:
    if expiry_filter and "Expiry" in df.columns:
        df = df[df["Expiry"].astype(str).str.contains(expiry_filter, case=False, na=False)]

    # ---------------- Scanner Metrics ----------------
    st.subheader("Scanner Summary")
    total_ce_oi = df["CE OI"].fillna(0).sum()
    total_pe_oi = df["PE OI"].fillna(0).sum()
    pcr = round(total_pe_oi / total_ce_oi, 2) if total_ce_oi else 0

    m1, m2, m3 = st.columns(3)
    m1.metric("Total CE OI", f"{int(total_ce_oi):,}")
    m2.metric("Total PE OI", f"{int(total_pe_oi):,}")
    m3.metric("PCR (PE/CE)", pcr)

    # Highlight highest OI strikes
    st.subheader("Option Chain Table")
    st.dataframe(df, use_container_width=True)

    # ---------------- Download ----------------
    csv = df.to_csv(index=False).encode("utf-8")
    st.download_button(
        "Download Option Chain CSV",
        data=csv,
        file_name=f"{symbol}_option_chain.csv",
        mime="text/csv"
    )