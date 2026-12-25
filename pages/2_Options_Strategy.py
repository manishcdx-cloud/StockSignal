"""
Options Strategy — complete page.
Features:
  • NSE option chain (nselib / aynse) with Yahoo fallback
  • Market-regime analysis (EMA / RSI / ATR / BB-width)
  • Greeks + Implied Volatility per strike
  • Max Pain & Open-Interest analysis
  • Payoff simulator with P&L chart
  • Strategy recommendations driven by regime
"""
import numpy as np
import pandas as pd
import streamlit as st
import yfinance as yf
import plotly.graph_objects as go
from datetime import datetime

from options_analytics import (
    enrich_chain, max_pain, oi_analysis,
    payoff_at_expiry, STRATEGY_TEMPLATES,
)
from options_data import fetch_option_chain, get_expiry_dates, SYMBOL_MAP


st.set_page_config(page_title="Options Strategy Analyzer", layout="wide")
st.title("📈 Options Strategy Analyzer")


# ==========================================================================
# SIDEBAR
# ==========================================================================
with st.sidebar:
    st.header("Configuration")
    symbol = st.selectbox("Symbol", list(SYMBOL_MAP.keys()), index=0)

    expiries = get_expiry_dates(symbol)
    if expiries:
        expiry = st.selectbox("Expiry", expiries, index=0)
    else:
        expiry = st.text_input("Expiry (DD-MM-YYYY)", value="")

    risk_budget = st.number_input("Risk budget (₹)", min_value=1000,
                                  value=100000, step=5000)
    rate = st.slider("Risk-free rate (%)", 0.0, 12.0, 6.5, 0.1) / 100.0

    st.divider()
    st.caption("Data via nselib / aynse (NSE). "
               "Underlying OHLC via Yahoo Finance.")


# ==========================================================================
# HELPERS
# ==========================================================================
@st.cache_data(ttl=300, show_spinner=False)
def load_ohlc(yf_symbol: str) -> pd.DataFrame:
    try:
        df = yf.download(yf_symbol, period="6mo", interval="1d", progress=False)
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        return df.dropna()
    except Exception:
        return pd.DataFrame()


def rsi(series, period=14):
    delta = series.diff()
    gain = delta.clip(lower=0).rolling(period).mean()
    loss = (-delta.clip(upper=0)).rolling(period).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def atr(df, period=14):
    hl = df["High"] - df["Low"]
    hc = (df["High"] - df["Close"].shift()).abs()
    lc = (df["Low"] - df["Close"].shift()).abs()
    tr = pd.concat([hl, hc, lc], axis=1).max(axis=1)
    return tr.rolling(period).mean()


def bb_width(series, period=20):
    ma = series.rolling(period).mean()
    sd = series.rolling(period).std()
    return (4 * sd) / ma  # normalized width


def compute_regime(df: pd.DataFrame) -> dict:
    if df.empty or len(df) < 60:
        return dict(bias="unknown", vol="unknown", notes="Insufficient data")

    close = df["Close"]
    ema20 = close.ewm(span=20, adjust=False).mean()
    ema50 = close.ewm(span=50, adjust=False).mean()
    r = rsi(close).iloc[-1]
    a = atr(df).iloc[-1]
    bw = bb_width(close).iloc[-1]
    spot = float(close.iloc[-1])

    atr_pct = (a / spot) * 100

    # Bias
    if ema20.iloc[-1] > ema50.iloc[-1] and r > 50:
        bias = "bullish"
    elif ema20.iloc[-1] < ema50.iloc[-1] and r < 50:
        bias = "bearish"
    else:
        bias = "sideways"

    # Volatility
    if atr_pct > 1.5:
        vol = "high"
    elif atr_pct < 0.8:
        vol = "low"
    else:
        vol = "normal"

    return dict(
        bias=bias, vol=vol,
        spot=spot,
        rsi=float(r),
        atr_pct=float(atr_pct),
        bb_width=float(bw),
        ema20=float(ema20.iloc[-1]),
        ema50=float(ema50.iloc[-1]),
    )


def recommend_strategies(regime: dict) -> list:
    bias, vol = regime.get("bias"), regime.get("vol")
    if bias == "unknown":
        return ["No trade — insufficient regime data"]

    if bias == "bullish" and vol == "high":
        return ["Bull Call Spread (Debit)",
                "Long Call", "Bull Put Spread (Credit) — wider strikes"]
    if bias == "bullish" and vol == "low":
        return ["Bull Put Spread (Credit)", "Bull Call Spread (Debit)"]
    if bias == "bullish":
        return ["Bull Call Spread (Debit)", "Bull Put Spread (Credit)"]

    if bias == "bearish" and vol == "high":
        return ["Bear Call Spread (Credit)", "Long Put"]
    if bias == "bearish" and vol == "low":
        return ["Bear Call Spread (Credit)"]
    if bias == "bearish":
        return ["Bear Call Spread (Credit)", "Bear Put Spread (Debit)"]

    # sideways
    if vol == "high":
        return ["Iron Condor", "Short Strangle (undefined risk)"]
    if vol == "low":
        return ["Long Straddle", "Long Strangle", "Call Butterfly"]
    return ["Iron Condor", "Call Butterfly"]


# ==========================================================================
# LOAD DATA
# ==========================================================================
ohlc = load_ohlc(SYMBOL_MAP[symbol]["yf"])
regime = compute_regime(ohlc)

with st.spinner("Loading option chain…"):
    chain = fetch_option_chain(symbol=symbol, expiry=expiry)

if chain is None or chain.empty:
    st.error(
        "⚠️ NSE option chain unavailable. Check `nselib` / `aynse` installation "
        "and NSE connectivity. Falling back to demo data."
    )
    # Demo data so the UI is still testable
    spot_demo = regime.get("spot", 22000.0)
    strikes = np.arange(spot_demo - 500, spot_demo + 501, 50)
    chain = pd.DataFrame({
        "strike":     strikes,
        "call_ltp":   np.linspace(200, 20, len(strikes)),
        "put_ltp":    np.linspace(20, 200, len(strikes)),
        "call_oi":    np.random.randint(1000, 50000, len(strikes)),
        "put_oi":     np.random.randint(1000, 50000, len(strikes)),
    })
    using_demo = True
else:
    using_demo = False
    if using_demo:
        st.warning("Showing DEMO data — not for trading decisions.")


# ==========================================================================
# SPOT & DTE
# ==========================================================================
spot = regime.get("spot") or float(chain["strike"].median())

# Estimate DTE from expiry string
def _dte_from_expiry(exp_str: str) -> int:
    try:
        exp = datetime.strptime(exp_str, "%d-%m-%Y").date()
        return max((exp - datetime.now().date()).days, 1)
    except Exception:
        return 7

dte = _dte_from_expiry(expiry) if expiry else 7


# ==========================================================================
# TOP ROW — REGIME BANNER
# ==========================================================================
st.subheader("Market Regime")
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Spot", f"{spot:,.0f}")
c2.metric("Bias", regime.get("bias", "—").title())
c3.metric("Volatility", regime.get("vol", "—").title())
c4.metric("RSI(14)", f"{regime.get('rsi', 0):.1f}" if regime.get("rsi") else "—")
c5.metric("ATR %", f"{regime.get('atr_pct', 0):.2f}%" if regime.get("atr_pct") else "—")

st.info("**Suggested strategies:** " +
        " • ".join(recommend_strategies(regime)))


# ==========================================================================
# TABS
# ==========================================================================
tab_chain, tab_greeks, tab_oi, tab_payoff = st.tabs(
    ["📋 Option Chain", "🔢 Greeks & IV", "📊 Max Pain & OI", "💰 Payoff Simulator"]
)


# --------------------------------------------------------------------------
# TAB 1 — OPTION CHAIN
# --------------------------------------------------------------------------
with tab_chain:
    st.subheader(f"{symbol} Option Chain — {expiry or 'nearest'}")
    display = chain.copy()
    display["moneyness"] = display["strike"] - spot
    st.dataframe(
        display.style.format({
            "strike": "{:,.0f}",
            "call_ltp": "{:,.2f}", "put_ltp": "{:,.2f}",
            "call_oi": "{:,.0f}",  "put_oi": "{:,.0f}",
            "moneyness": "{:+,.0f}",
        }).background_gradient(subset=["call_oi", "put_oi"], cmap="Blues"),
        use_container_width=True, hide_index=True,
        height=500,
    )


# --------------------------------------------------------------------------
# TAB 2 — GREEKS & IV
# --------------------------------------------------------------------------
with tab_greeks:
    st.subheader("Greeks & Implied Volatility")
    chain_g = enrich_chain(chain.copy(), spot, rate, dte)

    cols = [
        "strike",
        "call_ltp", "call_iv", "call_delta", "call_gamma", "call_theta", "call_vega",
        "put_ltp",  "put_iv",  "put_delta",  "put_gamma",  "put_theta",  "put_vega",
    ]
    st.dataframe(
        chain_g[cols].round(3),
        use_container_width=True, hide_index=True, height=500,
    )
    st.caption(
        "Theta = ₹/day per unit. Vega = ₹ per 1% IV change. "
        "Deep-ITM IVs are NaN (price ≈ intrinsic)."
    )

    # IV smile chart
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=chain_g["strike"], y=chain_g["call_iv"] * 100,
                             mode="lines+markers", name="Call IV",
                             line=dict(color="royalblue")))
    fig.add_trace(go.Scatter(x=chain_g["strike"], y=chain_g["put_iv"] * 100,
                             mode="lines+markers", name="Put IV",
                             line=dict(color="crimson")))
    fig.add_vline(x=spot, line_dash="dash", line_color="black",
                  annotation_text="Spot")
    fig.update_layout(height=350, xaxis_title="Strike", yaxis_title="IV (%)",
                      legend=dict(orientation="h", y=1.05))
    st.plotly_chart(fig, use_container_width=True)


# --------------------------------------------------------------------------
# TAB 3 — MAX PAIN & OI
# --------------------------------------------------------------------------
with tab_oi:
    st.subheader("Max Pain & Open-Interest Analysis")
    mp = max_pain(chain["strike"], chain["call_oi"], chain["put_oi"])
    oi = oi_analysis(chain)

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Max Pain", f"{mp:,.0f}")
    c2.metric("PCR", f"{oi['pcr']:.2f}" if not np.isnan(oi["pcr"]) else "—")
    c3.metric("Call Resistance (max OI)",
              f"{oi['call_resistance']:,.0f}" if not np.isnan(oi["call_resistance"]) else "—")
    c4.metric("Put Support (max OI)",
              f"{oi['put_support']:,.0f}" if not np.isnan(oi["put_support"]) else "—")

    fig = go.Figure()
    fig.add_bar(x=chain["strike"], y=chain["call_oi"], name="Call OI",
                marker_color="crimson")
    fig.add_bar(x=chain["strike"], y=chain["put_oi"], name="Put OI",
                marker_color="seagreen")
    fig.add_vline(x=mp, line_dash="dash", line_color="orange",
                  annotation_text=f"Max Pain {mp:,.0f}",
                  annotation_position="top")
    fig.add_vline(x=spot, line_dash="dot", line_color="black",
                  annotation_text="Spot", annotation_position="bottom")
    fig.update_layout(
        barmode="group", height=450,
        xaxis_title="Strike", yaxis_title="Contracts",
        legend=dict(orientation="h", y=1.05),
        margin=dict(l=10, r=10, t=40, b=10),
    )
    st.plotly_chart(fig, use_container_width=True)

    # PCR interpretation
    if not np.isnan(oi["pcr"]):
        if oi["pcr"] > 1.2:
            st.success(f"PCR = {oi['pcr']:.2f} → put-heavy, often bullish contrarian.")
        elif oi["pcr"] < 0.7:
            st.warning(f"PCR = {oi['pcr']:.2f} → call-heavy, often bearish contrarian.")
        else:
            st.info(f"PCR = {oi['pcr']:.2f} → balanced.")


# --------------------------------------------------------------------------
# TAB 4 — PAYOFF SIMULATOR
# --------------------------------------------------------------------------
with tab_payoff:
    st.subheader("Payoff Simulator")

    strat = st.selectbox("Strategy template", list(STRATEGY_TEMPLATES.keys()))
    template = STRATEGY_TEMPLATES[strat]

    def nearest_strike(chain_df, target):
        return float(chain_df["strike"].iloc[(chain_df["strike"] - target).abs().argmin()])

    legs = []
    for leg in template:
        target = spot + leg["offset"]
        k = nearest_strike(chain, target)
        row = chain.loc[(chain["strike"] - k).abs().idxmin()]
        prem = row["call_ltp"] if leg["type"] == "call" else row["put_ltp"]
        if pd.isna(prem) or prem <= 0:
            prem = 0.0
        legs.append({
            "type": leg["type"],
            "position": leg["position"],
            "strike": k,
            "premium": float(prem),
            "qty": 1,
        })

    legs_df = pd.DataFrame(legs)
    st.dataframe(legs_df, use_container_width=True, hide_index=True)

    # Simulate
    lo, hi = spot * 0.85, spot * 1.15
    grid = np.linspace(lo, hi, 400)
    pnl = payoff_at_expiry(legs, grid)

    fig = go.Figure()
    fig.add_trace(go.Scatter(x=grid, y=pnl, mode="lines",
                             line=dict(color="royalblue", width=3),
                             name="P&L at expiry",
                             fill="tozeroy",
                             fillcolor="rgba(65,105,225,0.15)"))
    fig.add_hline(y=0, line_color="grey", line_dash="dot")
    fig.add_vline(x=spot, line_color="black", line_dash="dash",
                  annotation_text=f"Spot {spot:,.0f}")
    fig.update_layout(
        height=430,
        xaxis_title="Underlying at expiry",
        yaxis_title="P&L (₹ per unit)",
        margin=dict(l=10, r=10, t=30, b=10),
    )
    st.plotly_chart(fig, use_container_width=True)

    # Metrics
    max_loss = float(pnl.min())
    max_profit = float(pnl.max())

    # Breakevens — sign-change points
    sign_change = np.where(np.diff(np.sign(pnl)))[0]
    bes = grid[sign_change] if len(sign_change) else []

    m1, m2, m3 = st.columns(3)
    m1.metric("Max Profit (per unit)", f"₹{max_profit:,.1f}")
    m2.metric("Max Loss (per unit)",   f"₹{max_loss:,.1f}")
    m3.metric("Break-even(s)",
              ", ".join(f"{b:,.0f}" for b in bes) if len(bes) else "—")

    # Position sizing vs risk budget
    st.divider()
    st.subheader("Position Sizing")
    if max_loss < 0:
        affordable_units = int(risk_budget // abs(max_loss))
        st.write(
            f"At a max loss of **₹{abs(max_loss):,.1f}/unit** and a risk "
            f"budget of **₹{risk_budget:,.0f}**, you can trade up to "
            f"**{affordable_units} unit(s)**."
        )
    else:
        st.info("This template has no loss at expiry — sizing not applicable.")


# ==========================================================================
# FOOTER
# ==========================================================================
st.divider()
st.caption(
    "⚠️ Educational tool only. Greeks from Black-Scholes (European approximation). "
    "Verify prices with your broker before trading."
)