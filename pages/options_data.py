"""
options_data.py
NSE option-chain fetcher with multi-source fallback.
Normalised schema: strike, call_ltp, put_ltp, call_oi, put_oi.
Never raises — returns None on failure.
"""
import pandas as pd
import numpy as np

SYMBOL_MAP = {
    "NIFTY":     {"nse": "NIFTY",     "yf": "^NSEI",                 "instrument": "OPTIDX"},
    "BANKNIFTY": {"nse": "BANKNIFTY", "yf": "^NSEBANK",              "instrument": "OPTIDX"},
    "FINNIFTY":  {"nse": "FINNIFTY",  "yf": "NIFTY_FIN_SERVICE.NS",  "instrument": "OPTIDX"},
    "RELIANCE":  {"nse": "RELIANCE",  "yf": "RELIANCE.NS",           "instrument": "OPTSTK"},
    "TCS":       {"nse": "TCS",       "yf": "TCS.NS",                "instrument": "OPTSTK"},
    "INFY":      {"nse": "INFY",      "yf": "INFY.NS",               "instrument": "OPTSTK"},
    "HDFCBANK":  {"nse": "HDFCBANK",  "yf": "HDFCBANK.NS",           "instrument": "OPTSTK"},
    "ICICIBANK": {"nse": "ICICIBANK", "yf": "ICICIBANK.NS",          "instrument": "OPTSTK"},
    "SBIN":      {"nse": "SBIN",      "yf": "SBIN.NS",               "instrument": "OPTSTK"},
}


def get_expiry_dates(symbol="NIFTY"):
    """Returns list of expiry date strings (DD-MM-YYYY) or []."""
    meta = SYMBOL_MAP.get(symbol, SYMBOL_MAP["NIFTY"])
    try:
        from nselib import derivatives
        dates = derivatives.expiry_date_list(
            symbol=meta["nse"], instrument=meta["instrument"]
        )
        if dates:
            return [str(d) for d in dates]
    except Exception:
        pass
    return []


def _normalise(df):
    """Map whatever column names the source used -> our schema."""
    if df is None or (hasattr(df, "empty") and df.empty):
        return None

    rename = {
        "Strike Price": "strike", "Strike": "strike", "strikePrice": "strike",
        "CE LTP": "call_ltp", "Call LTP": "call_ltp", "CALL LTP": "call_ltp",
        "PE LTP": "put_ltp",  "Put LTP": "put_ltp",  "PUT LTP": "put_ltp",
        "CE OI": "call_oi",   "Call OI": "call_oi",  "CALL OI": "call_oi",
        "PE OI": "put_oi",    "Put OI": "put_oi",    "PUT OI": "put_oi",
    }
    df = df.rename(columns=rename)

    required = ["strike", "call_ltp", "put_ltp", "call_oi", "put_oi"]
    if not all(c in df.columns for c in required):
        return None

    df = df[required].copy()
    for c in required:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df.dropna(subset=["strike"]).sort_values("strike").reset_index(drop=True)
    return df if not df.empty else None


def _via_nselib(symbol, expiry=None):
    from nselib import derivatives
    meta = SYMBOL_MAP.get(symbol, SYMBOL_MAP["NIFTY"])
    # Try the current nselib API (varies by version)
    try:
        df = derivatives.option_price_volume_data(
            symbol=meta["nse"],
            instrument=meta["instrument"],
            expiry_date=expiry or "",
        )
        result = _normalise(df)
        if result is not None:
            return result
    except Exception:
        pass

    # Legacy / alternate API
    try:
        if hasattr(derivatives, "option_chain"):
            df = derivatives.option_chain(symbol=meta["nse"])
            result = _normalise(df)
            if result is not None:
                return result
    except Exception:
        pass

    return None


def _via_aynse(symbol, expiry=None):
    try:
        import aynse
    except ImportError:
        return None

    meta = SYMBOL_MAP.get(symbol, SYMBOL_MAP["NIFTY"])
    for fn_name in ("get_option_chain", "option_chain"):
        if not hasattr(aynse, fn_name):
            continue
        fn = getattr(aynse, fn_name)
        try:
            data = fn(meta["nse"])
            df = pd.DataFrame(data) if not isinstance(data, pd.DataFrame) else data
            result = _normalise(df)
            if result is not None:
                return result
        except Exception:
            continue
    return None


def fetch_option_chain(symbol="NIFTY", expiry=None):
    """
    Attempts nselib -> aynse. Returns normalised DataFrame or None.
    Never raises.
    """
    for fn in (_via_nselib, _via_aynse):
        try:
            df = fn(symbol, expiry)
            if df is not None and not df.empty:
                return df
        except Exception:
            continue
    return None