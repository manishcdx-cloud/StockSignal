"""NSE options chain helper using the unofficial nse library."""

from datetime import datetime
from typing import Optional

import pandas as pd

try:
    from nse import NSE
except ImportError:
    NSE = None


@st.cache_data(ttl=60, show_spinner=False)
def get_nse_option_chain(symbol: str, expiry: Optional[str] = None):
    """
    Fetch option chain for NIFTY or BANKNIFTY.
    symbol: "NIFTY" or "BANKNIFTY"
    Returns (calls_df, puts_df, expiries, underlying_price, pcr)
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


def suggest_credit_spread(
    calls_or_puts: pd.DataFrame,
    spot: float,
    side: str,          # "PUT" or "CALL"
    otm_strikes: int = 1,
    width: int = 100
):
    """
    Suggest a simple OTM credit spread.
    Returns dict with short_strike, long_strike, short_premium, long_premium, width
    """
    if calls_or_puts.empty:
        return None

    df = calls_or_puts.copy()
    df["strike"] = pd.to_numeric(df["strikePrice"], errors="coerce")
    df["ltp"] = pd.to_numeric(df["lastPrice"], errors="coerce")
    df = df.dropna(subset=["strike", "ltp"]).sort_values("strike")

    if side == "PUT":
        # OTM puts are below spot
        candidates = df[df["strike"] < spot].sort_values("strike", ascending=False)
    else:
        # OTM calls are above spot
        candidates = df[df["strike"] > spot].sort_values("strike")

    if len(candidates) < otm_strikes + 1:
        return None

    short_row = candidates.iloc[otm_strikes - 1]
    long_strike = short_row["strike"] - width if side == "PUT" else short_row["strike"] + width

    long_row = df[df["strike"] == long_strike]
    if long_row.empty:
        # Find nearest available
        long_row = df.iloc[(df["strike"] - long_strike).abs().argsort()[:1]]

    return {
        "short_strike": float(short_row["strike"]),
        "long_strike": float(long_row["strike"].iloc[0]),
        "short_premium": float(short_row["ltp"]),
        "long_premium": float(long_row["ltp"].iloc[0]),
        "width": abs(float(short_row["strike"]) - float(long_row["strike"].iloc[0])),
    }