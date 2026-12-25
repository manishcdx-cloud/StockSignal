"""
options_analytics.py
Analytics engine for the Options Strategy page.
Pure-math helpers (no Streamlit imports) so they're testable and reusable.
"""
import numpy as np
import pandas as pd
from scipy.stats import norm
from scipy.optimize import brentq


# --------------------------------------------------------------------------
# Black-Scholes: price + Greeks
# --------------------------------------------------------------------------
def bs_price(S, K, T, r, sigma, option_type="call"):
    """Black-Scholes theoretical price. T in years, r as decimal (0.065)."""
    if T <= 0 or sigma <= 0:
        return max(S - K, 0) if option_type == "call" else max(K - S, 0)
    d1 = (np.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * np.sqrt(T))
    d2 = d1 - sigma * np.sqrt(T)
    if option_type == "call":
        return S * norm.cdf(d1) - K * np.exp(-r * T) * norm.cdf(d2)
    return K * np.exp(-r * T) * norm.cdf(-d2) - S * norm.cdf(-d1)


def bs_greeks(S, K, T, r, sigma, option_type="call"):
    """Returns dict with delta, gamma, theta (per day), vega (per 1% IV), rho (per 1% rate)."""
    if T <= 0 or sigma <= 0:
        return dict(delta=0.0, gamma=0.0, theta=0.0, vega=0.0, rho=0.0)

    d1 = (np.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * np.sqrt(T))
    d2 = d1 - sigma * np.sqrt(T)
    pdf_d1 = norm.pdf(d1)

    if option_type == "call":
        delta = norm.cdf(d1)
        theta = (-S * pdf_d1 * sigma / (2 * np.sqrt(T))
                 - r * K * np.exp(-r * T) * norm.cdf(d2)) / 365
        rho = K * T * np.exp(-r * T) * norm.cdf(d2) / 100
    else:
        delta = -norm.cdf(-d1)
        theta = (-S * pdf_d1 * sigma / (2 * np.sqrt(T))
                 + r * K * np.exp(-r * T) * norm.cdf(-d2)) / 365
        rho = -K * T * np.exp(-r * T) * norm.cdf(-d2) / 100

    gamma = pdf_d1 / (S * sigma * np.sqrt(T))
    vega = S * pdf_d1 * np.sqrt(T) / 100
    return dict(delta=delta, gamma=gamma, theta=theta, vega=vega, rho=rho)


# --------------------------------------------------------------------------
# Implied volatility (Brent root-find on BS price)
# --------------------------------------------------------------------------
def implied_vol(market_price, S, K, T, r, option_type="call"):
    if market_price is None or market_price <= 0 or T <= 0:
        return np.nan
    intrinsic = max(S - K, 0) if option_type == "call" else max(K - S, 0)
    if market_price <= intrinsic + 1e-6:
        return np.nan  # at/below intrinsic -> IV undefined
    try:
        f = lambda s: bs_price(S, K, T, r, s, option_type) - market_price
        return brentq(f, 1e-4, 5.0, maxiter=200)
    except (ValueError, RuntimeError):
        return np.nan


# --------------------------------------------------------------------------
# Enrich an option chain DataFrame with Greeks + IV
# --------------------------------------------------------------------------
def enrich_chain(chain_df, spot, r, days_to_expiry):
    """
    Expected input columns: strike, call_ltp, put_ltp, call_oi, put_oi
    Appends call_iv, put_iv and {call,put}_{delta,gamma,theta,vega,rho}.
    """
    T = max(days_to_expiry, 1) / 365.0

    call_iv = chain_df.apply(
        lambda row: implied_vol(row["call_ltp"], spot, row["strike"], T, r, "call"), axis=1)
    put_iv = chain_df.apply(
        lambda row: implied_vol(row["put_ltp"], spot, row["strike"], T, r, "put"), axis=1)

    chain_df["call_iv"] = call_iv
    chain_df["put_iv"] = put_iv

    def _greeks(row, col_iv, opt_type):
        iv = row[col_iv]
        if pd.isna(iv):
            return dict(delta=0.0, gamma=0.0, theta=0.0, vega=0.0, rho=0.0)
        return bs_greeks(spot, row["strike"], T, r, iv, opt_type)

    call_g = chain_df.apply(lambda r_: _greeks(r_, "call_iv", "call"), axis=1)
    put_g = chain_df.apply(lambda r_: _greeks(r_, "put_iv", "put"), axis=1)

    for k in ("delta", "gamma", "theta", "vega", "rho"):
        chain_df[f"call_{k}"] = [g[k] for g in call_g]
        chain_df[f"put_{k}"] = [g[k] for g in put_g]

    return chain_df


# --------------------------------------------------------------------------
# Max Pain
# --------------------------------------------------------------------------
def max_pain(strikes, call_oi, put_oi):
    """Strike at which total option-buyer payout is minimised (writer max profit)."""
    strikes = np.asarray(strikes, dtype=float)
    call_oi = np.asarray(call_oi, dtype=float)
    put_oi = np.asarray(put_oi, dtype=float)
    losses = []
    for expiry in strikes:
        call_loss = np.sum(np.maximum(expiry - strikes, 0) * call_oi)
        put_loss = np.sum(np.maximum(strikes - expiry, 0) * put_oi)
        losses.append(call_loss + put_loss)
    return float(strikes[int(np.argmin(losses))])


# --------------------------------------------------------------------------
# Open-interest analysis
# --------------------------------------------------------------------------
def oi_analysis(chain_df):
    total_call = chain_df["call_oi"].sum()
    total_put = chain_df["put_oi"].sum()
    pcr = float(total_put / total_call) if total_call > 0 else np.nan
    call_res = float(chain_df.loc[chain_df["call_oi"].idxmax(), "strike"]) if total_call > 0 else np.nan
    put_sup = float(chain_df.loc[chain_df["put_oi"].idxmax(), "strike"]) if total_put > 0 else np.nan
    return dict(pcr=pcr, call_resistance=call_res, put_support=put_sup)


# --------------------------------------------------------------------------
# Payoff simulation
# --------------------------------------------------------------------------
def payoff_at_expiry(legs, spot_range):
    """
    legs: list of dicts {type: 'call'|'put', strike: float,
                         position: 'long'|'short', premium: float (per unit)}
    Returns np.array of net P&L across spot_range.
    """
    total = np.zeros_like(spot_range, dtype=float)
    for leg in legs:
        sign = 1.0 if leg["position"] == "long" else -1.0
        if leg["type"] == "call":
            intrinsic = np.maximum(spot_range - leg["strike"], 0)
        else:
            intrinsic = np.maximum(leg["strike"] - spot_range, 0)
        total += sign * (intrinsic - leg["premium"])
    return total


# --------------------------------------------------------------------------
# Expanded strategy templates
# Each leg has an 'offset' (points from ATM) — resolve to a real strike
# using the nearest available strike in the chain.
# --------------------------------------------------------------------------
STRATEGY_TEMPLATES = {
    "Bull Put Spread (Credit)": [
        {"type": "put", "position": "short", "offset": 0},
        {"type": "put", "position": "long",  "offset": -100},
    ],
    "Bull Call Spread (Debit)": [
        {"type": "call", "position": "long",  "offset": 0},
        {"type": "call", "position": "short", "offset": 100},
    ],
    "Bear Call Spread (Credit)": [
        {"type": "call", "position": "short", "offset": 0},
        {"type": "call", "position": "long",  "offset": 100},
    ],
    "Iron Condor": [
        {"type": "put",  "position": "long",  "offset": -200},
        {"type": "put",  "position": "short", "offset": -100},
        {"type": "call", "position": "short", "offset": 100},
        {"type": "call", "position": "long",  "offset": 200},
    ],
    "Long Straddle": [
        {"type": "call", "position": "long", "offset": 0},
        {"type": "put",  "position": "long", "offset": 0},
    ],
    "Long Strangle": [
        {"type": "call", "position": "long", "offset": 100},
        {"type": "put",  "position": "long", "offset": -100},
    ],
    "Call Butterfly": [
        {"type": "call", "position": "long",  "offset": -100},
        {"type": "call", "position": "short", "offset": 0},
        {"type": "call", "position": "long",  "offset": 100},
    ],
}