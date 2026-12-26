"""
NSE options chain helper for StockSignal.
Compatible with nse library v5+ (BennyThadikaran/NseIndiaApi).
"""

from datetime import datetime
from pathlib import Path
from typing import Optional, Tuple, List

import pandas as pd
import streamlit as st

try:
    from nse import NSE
except ImportError:
    NSE = None

# Persistent directory for cookies / downloads (works on Streamlit Cloud)
DOWNLOAD_DIR = Path("/tmp/stocksignal_nse")
DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)


def _symbol_to_nse(symbol: str) -> str:
    """Map UI symbol to the lowercase form expected by the nse library."""
    s = symbol.upper()
    if "BANK" in s:
        return "banknifty"
    return "nifty"


@st.cache_data(ttl=60, show_spinner=False)
def get_nse_option_chain(
    symbol: str,
    expiry: Optional[str] = None,
) -> Tuple[pd.DataFrame, pd.DataFrame, List[str], float, Optional[float], str]:
    """
    Fetch option chain for NIFTY or BANKNIFTY.

    Returns:
        calls_df, puts_df, expiries (list of str),
        underlying_price, pcr, selected_expiry (str)
    """
    if NSE is None:
        raise RuntimeError(
            "NSE package is not installed. Run: pip install nse"
        )

    nse_symbol = _symbol_to_nse(symbol)

    with NSE(download_folder=str(DOWNLOAD_DIR)) as nse:
        # Get available expiries
        try:
            expiry_strs = nse.get_futures_expiry(index=nse_symbol)
        except Exception:
            expiry_strs = nse.get_futures_expiry(
                index="banknifty" if nse_symbol == "nifty" else "nifty"
            )

        if not expiry_strs:
            raise RuntimeError(f"No expiry dates returned for {nse_symbol}")

        # Choose expiry
        if expiry and expiry in expiry_strs:
            selected_expiry_str = expiry
        else:
            selected_expiry_str = expiry_strs[0]

        selected_date = datetime.strptime(
            selected_expiry_str, "%d-%b-%Y"
        ).date()

        # Fetch compiled option chain
        compiled = nse.compile_option_chain(
            symbol=nse_symbol,
            expiry_date=selected_date,
        )

        underlying = float(compiled.get("underlying") or compiled.get("atm") or 0)
        pcr = compiled.get("pcr")

        # Build DataFrames from the chain dict
        chain = compiled.get("chain") or {}
        calls_rows = []
        puts_rows = []

        for strike_str, row in chain.items():
            try:
                strike = float(strike_str)
            except (TypeError, ValueError):
                continue

            ce = row.get("ce") or {}
            pe = row.get("pe") or {}

            calls_rows.append({
                "strikePrice": strike,
                "lastPrice": ce.get("lastPrice") or ce.get("ltp") or 0,
                "openInterest": ce.get("oi") or ce.get("openInterest") or 0,
                "changeinOpenInterest": ce.get("oi_chg") or ce.get("changeinOpenInterest") or 0,
                "impliedVolatility": ce.get("iv") or ce.get("impliedVolatility") or 0,
                "totalTradedVolume": ce.get("volume") or ce.get("totalTradedVolume") or 0,
                "bidPrice": ce.get("bid") or ce.get("bidPrice") or 0,
                "askPrice": ce.get("ask") or ce.get("askPrice") or 0,
                "optionType": "CE",
                "underlyingValue": underlying,
            })

            puts_rows.append({
                "strikePrice": strike,
                "lastPrice": pe.get("lastPrice") or pe.get("ltp") or 0,
                "openInterest": pe.get("oi") or pe.get("openInterest") or 0,
                "changeinOpenInterest": pe.get("oi_chg") or pe.get("changeinOpenInterest") or 0,
                "impliedVolatility": pe.get("iv") or pe.get("impliedVolatility") or 0,
                "totalTradedVolume": pe.get("volume") or pe.get("totalTradedVolume") or 0,
                "bidPrice": pe.get("bid") or pe.get("bidPrice") or 0,
                "askPrice": pe.get("ask") or pe.get("askPrice") or 0,
                "optionType": "PE",
                "underlyingValue": underlying,
            })

        calls_df = pd.DataFrame(calls_rows).sort_values("strikePrice").reset_index(drop=True)
        puts_df = pd.DataFrame(puts_rows).sort_values("strikePrice").reset_index(drop=True)

        return (
            calls_df,
            puts_df,
            expiry_strs,
            underlying,
            float(pcr) if pcr is not None else None,
            selected_expiry_str,
        )