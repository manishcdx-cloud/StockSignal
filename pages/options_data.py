"""
options_data.py
NSE option-chain fetcher. Tries nselib -> aynse -> returns None.
Normalised schema: strike, call_ltp, put_ltp, call_oi, put_oi.
"""
import pandas as pd
import numpy as np


def _normalise(df):
    """Map whatever column names the source used -> our schema."""
    # Normalise common variations
    rename = {
        "Strike Price": "strike", "strikePrice": "strike",
        "Call LTP": "call_ltp", "call_ltp": "call_ltp",
        "Put LTP": "put_ltp", "put_ltp": "put_ltp",
        "Call OI": "call_oi", "call_oi": "call_oi",
        "Put OI": "put_oi", "put_oi": "put_oi",
    }
    df = df.rename(columns=rename)
    for c in ("strike", "call_ltp", "put_ltp", "call_oi", "put_oi"):
        if c not in df.columns:
            return None
    df = df[["strike", "call_ltp", "put_ltp", "call_oi", "put_oi"]].copy()
    for c in ("strike", "call_ltp", "put_ltp", "call_oi", "put_oi"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    return df.dropna(subset=["strike"]).sort_values("strike").reset_index(drop=True)


def _via_nselib(symbol):
    from nselib import derivatives  # pip install nselib
    df = derivatives.option_chain(symbol=symbol)
    return _normalise(df)


def _via_aynse(symbol):
    import aynse  # pip install aynse
    # aynse exposes option-chain helpers; exact call depends on version.
    data = aynse.get_option_chain(symbol) if hasattr(aynse, "get_option_chain") else None
    if data is None:
        return None
    return _normalise(pd.DataFrame(data))


def fetch_option_chain(symbol="NIFTY"):
    """Returns normalised DataFrame or None. Never raises."""
    for fn in (_via_nselib, _via_aynse):
        try:
            df = fn(symbol)
            if df is not None and not df.empty:
                return df
        except Exception:
            continue
    return None