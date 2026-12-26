
"""
NSE options chain helper for StockSignal.
Uses the NSE Python library with an explicit download directory.
"""

from pathlib import Path
from typing import Optional

import pandas as pd
import streamlit as st

try:
    from nse import NSE
except ImportError:
    NSE = None


# Persistent directory for NSE downloads and cookies.
DOWNLOAD_DIR = Path("/tmp/stocksignal_nse")
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)


@st.cache_data(ttl=60, show_spinner=False)
def get_nse_option_chain(
    symbol: str,
    expiry: Optional[str] = None
):
    """
    Fetch option chain for NIFTY or BANKNIFTY.

    Returns:
        calls_df, puts_df, expiries,
        underlying_price, pcr, selected_expiry
    """

    if NSE is None:
        raise RuntimeError(
            "NSE package is not installed. "
            "Install it using pip install nse."
        )

    sym = (
        "BANKNIFTY"
        if "BANK" in symbol.upper()
        else "NIFTY"
    )

    with NSE(download_folder=str(DOWNLOAD_DIR)) as nse:

        # Get available expiry dates
        expiries = nse.options.expiry_dates(sym)

        if not expiries:
            raise RuntimeError(
                f"No expiry dates returned for {sym}."
            )

        selected_expiry = expiry or expiries[0]

        # Fetch option chain
        chain_df, _, underlying = (
            nse.options.option_chain(
                sym,
                expiry_date=selected_expiry
            )
        )

        if chain_df is None or chain_df.empty:
            raise RuntimeError(
                "NSE returned an empty option chain."
            )

        if "optionType" not in chain_df.columns:
            raise RuntimeError(
                "Unexpected NSE response: optionType missing."
            )

        calls = chain_df[
            chain_df["optionType"] == "CE"
        ].copy()

        puts = chain_df[
            chain_df["optionType"] == "PE"
        ].copy()

        call_oi = (
            pd.to_numeric(
                calls["openInterest"],
                errors="coerce"
            ).fillna(0).sum()
            if "openInterest" in calls.columns
            else 0
        )

        put_oi = (
            pd.to_numeric(
                puts["openInterest"],
                errors="coerce"
            ).fillna(0).sum()
            if "openInterest" in puts.columns
            else 0
        )

        pcr = (
            float(put_oi / call_oi)
            if call_oi > 0
            else None
        )

        return (
            calls,
            puts,
            expiries,
            float(underlying),
            pcr,
            selected_expiry
        )
