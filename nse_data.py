"""NSE options chain helper using the unofficial nse library."""

from datetime import datetime
from typing import Optional

import pandas as pd
import streamlit as st   # ← this line was missing

try:
    from nse import NSE
except ImportError:
    NSE = None


@st.cache_data(ttl=60, show_spinner=False)
def get_nse_option_chain(symbol: str, expiry: Optional[str] = None):
    """
    Fetch option chain for NIFTY or BANKNIFTY.
    symbol: "NIFTY" or "BANKNIFTY"
    Returns (calls_df, puts_df, expiries, underlying_price, pcr, selected_expiry)
    """
    if NSE is None:
        raise RuntimeError("Install the 'nse' package: pip install nse")

    with NSE() as nse:
        # Normalize symbol
        sym = "NIFTY" if "NIFTY" in symbol.upper() and "BANK" not in symbol.upper() else "BANKNIFTY"

        # Get expiries
        expiries = nse.options.expiry_dates(sym)
        if not expiries:
            raise RuntimeError("No expiries returned from NSE")

        selected_expiry = expiry or expiries[0]

        # Fetch chain
        chain_df, _, underlying = nse.options.option_chain(sym, expiry_date=selected_expiry)

        if chain_df is None or chain_df.empty:
            raise RuntimeError("Empty option chain")

        # Separate calls & puts
        calls = chain_df[chain_df["optionType"] == "CE"].copy()
        puts = chain_df[chain_df["optionType"] == "PE"].copy()

        # PCR
        call_oi = calls["openInterest"].sum() if "openInterest" in calls.columns else 0
        put_oi = puts["openInterest"].sum() if "openInterest" in puts.columns else 0
        pcr = put_oi / call_oi if call_oi > 0 else None

        return calls, puts, expiries, float(underlying), pcr, selected_expiry