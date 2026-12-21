import streamlit as st
from nifty500 import NIFTY500
import pandas as pd

def load_nifty500(kite):
    """Fetch instruments and return a filtered DataFrame."""
    with st.spinner("Fetching instruments from Zerodha..."):
        try:
            instruments = kite.instruments("NSE")
            df = pd.DataFrame(instruments)
            # Simple filter for now (you can improve this later)
            nifty500 = df[
                (df["name"].str.contains("NIFTY", case=False, na=False)) |
                (df["tradingsymbol"].isin(["RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK", "SBIN", "BHARTIARTL"]))
            ]
            return nifty500
        except Exception as e:
            st.error(f"Failed to fetch instruments: {e}")
            return pd.DataFrame()

def show_scanner(kite):
    """Display the scanner section."""
    st.subheader("Scanner")

    if st.button("Load Nifty 500 Instruments"):
        df = load_nifty500(kite)
        if not df.empty:
            st.session_state.nifty500 = df
            st.success(f"Loaded {len(df)} instruments")

    if "nifty500" in st.session_state and not st.session_state.nifty500.empty:
        st.write("Sample instruments:")
        st.dataframe(
            st.session_state.nifty500[["tradingsymbol", "name", "instrument_token"]].head(10),
            use_container_width=True
        )
        st.info("Next: add signal logic and stock cards.")