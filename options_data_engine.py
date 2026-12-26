
"""
StockSignal - Options Data Engine

Fetches NSE option-chain data using nselib and aynse
with fallback support.

Normalized output:
strike, call_ltp, put_ltp, call_oi, put_oi
"""

import pandas as pd


# ==================================================
# SYMBOL CONFIGURATION
# ==================================================

SYMBOL_MAP = {
    "NIFTY": {
        "nse": "NIFTY",
        "yf": "^NSEI",
        "instrument": "OPTIDX"
    },
    "BANKNIFTY": {
        "nse": "BANKNIFTY",
        "yf": "^NSEBANK",
        "instrument": "OPTIDX"
    },
    "FINNIFTY": {
        "nse": "FINNIFTY",
        "yf": "NIFTY_FIN_SERVICE.NS",
        "instrument": "OPTIDX"
    },
    "RELIANCE": {
        "nse": "RELIANCE",
        "yf": "RELIANCE.NS",
        "instrument": "OPTSTK"
    },
    "TCS": {
        "nse": "TCS",
        "yf": "TCS.NS",
        "instrument": "OPTSTK"
    },
    "INFY": {
        "nse": "INFY",
        "yf": "INFY.NS",
        "instrument": "OPTSTK"
    },
    "HDFCBANK": {
        "nse": "HDFCBANK",
        "yf": "HDFCBANK.NS",
        "instrument": "OPTSTK"
    },
    "ICICIBANK": {
        "nse": "ICICIBANK",
        "yf": "ICICIBANK.NS",
        "instrument": "OPTSTK"
    },
    "SBIN": {
        "nse": "SBIN",
        "yf": "SBIN.NS",
        "instrument": "OPTSTK"
    },
}


# ==================================================
# EXPIRY DATES
# ==================================================

def get_expiry_dates(symbol="NIFTY"):
    """
    Returns available expiry dates.

    Returns:
        List of expiry date strings or empty list.
    """

    meta = SYMBOL_MAP.get(
        symbol,
        SYMBOL_MAP["NIFTY"]
    )

    try:
        from nselib import derivatives

        dates = derivatives.expiry_date_list(
            symbol=meta["nse"],
            instrument=meta["instrument"]
        )

        if dates:
            return [str(date) for date in dates]

    except Exception:
        pass

    return []


# ==================================================
# DATA NORMALIZATION
# ==================================================

def _normalise(df):
    """
    Converts different provider column names
    into a common option-chain schema.
    """

    if df is None:
        return None

    if hasattr(df, "empty") and df.empty:
        return None

    rename = {
        "Strike Price": "strike",
        "Strike": "strike",
        "strikePrice": "strike",

        "CE LTP": "call_ltp",
        "Call LTP": "call_ltp",
        "CALL LTP": "call_ltp",

        "PE LTP": "put_ltp",
        "Put LTP": "put_ltp",
        "PUT LTP": "put_ltp",

        "CE OI": "call_oi",
        "Call OI": "call_oi",
        "CALL OI": "call_oi",

        "PE OI": "put_oi",
        "Put OI": "put_oi",
        "PUT OI": "put_oi",
    }

    df = df.copy()
    df = df.rename(columns=rename)

    required = [
        "strike",
        "call_ltp",
        "put_ltp",
        "call_oi",
        "put_oi",
    ]

    if not all(column in df.columns for column in required):
        return None

    df = df[required].copy()

    for column in required:
        df[column] = pd.to_numeric(
            df[column],
            errors="coerce"
        )

    df = df.dropna(
        subset=["strike"]
    )

    df = df.sort_values(
        "strike"
    ).reset_index(drop=True)

    return df if not df.empty else None


# ==================================================
# NSELIB DATA SOURCE
# ==================================================

def _via_nselib(symbol, expiry=None):
    """
    Fetch option-chain data using nselib.
    """

    from nselib import derivatives

    meta = SYMBOL_MAP.get(
        symbol,
        SYMBOL_MAP["NIFTY"]
    )

    # Current nselib API
    try:
        df = derivatives.option_price_volume_data(
            symbol=meta["nse"],
            instrument=meta["instrument"],
            expiry_date=expiry or ""
        )

        result = _normalise(df)

        if result is not None:
            return result

    except Exception:
        pass

    # Alternate / legacy API
    try:
        if hasattr(derivatives, "option_chain"):

            df = derivatives.option_chain(
                symbol=meta["nse"]
            )

            result = _normalise(df)

            if result is not None:
                return result

    except Exception:
        pass

    return None


# ==================================================
# AYNSE DATA SOURCE
# ==================================================

def _via_aynse(symbol, expiry=None):
    """
    Fetch option-chain data using aynse.
    """

    try:
        import aynse

    except ImportError:
        return None

    meta = SYMBOL_MAP.get(
        symbol,
        SYMBOL_MAP["NIFTY"]
    )

    for function_name in (
        "get_option_chain",
        "option_chain"
    ):

        if not hasattr(aynse, function_name):
            continue

        function = getattr(
            aynse,
            function_name
        )

        try:
            data = function(meta["nse"])

            df = (
                data
                if isinstance(data, pd.DataFrame)
                else pd.DataFrame(data)
            )

            result = _normalise(df)

            if result is not None:
                return result

        except Exception:
            continue

    return None


# ==================================================
# MAIN OPTION CHAIN FUNCTION
# ==================================================

def fetch_option_chain(symbol="NIFTY", expiry=None):
    """
    Attempts data sources in sequence:

    1. nselib
    2. aynse

    Returns:
        Normalized pandas DataFrame or None.
    """

    for function in (
        _via_nselib,
        _via_aynse
    ):

        try:
            df = function(
                symbol,
                expiry
            )

            if df is not None and not df.empty:
                return df

        except Exception:
            continue

    return None
