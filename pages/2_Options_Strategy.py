import streamlit as st
import pandas as pd
import plotly.graph_objects as go
from datetime import datetime

from options_engine import (
    analyse_market,
    recommend_strategy,
    credit_spread_payoff,
    debit_spread_payoff,
    iron_condor_payoff,
)
from nse_data import get_nse_option_chain

# ---------------------------------------------------------
# PAGE CONFIG
# ---------------------------------------------------------
st.set_page_config(
    page_title="Options Strategy | StockSignal",
    page_icon="📊",
    layout="wide",
)

st.title("📊 Options Strategy Analyzer")
st.caption("Market regime analysis + defined-risk options payoff calculator")

# ---------------------------------------------------------
# SIDEBAR
# ---------------------------------------------------------
with st.sidebar:
    st.header("Settings")
    index = st.selectbox("Index", ["NIFTY", "BANK NIFTY"])
    st.divider()
    st.caption("Data source: Yahoo Finance (underlying) + NSE option chain")

# ---------------------------------------------------------
# 1. MARKET REGIME
# ---------------------------------------------------------
st.header("1. Market Regime Analysis")

if st.button("Analyse Market", type="primary"):
    try:
        with st.spinner("Fetching data and analysing market…"):
            snapshot = analyse_market(index)

        col1, col2, col3, col4 = st.columns(4)
        col1.metric("Last Price", f"{snapshot.last:,.2f}")
        col2.metric("Bias", snapshot.bias)
        col3.metric("Regime", snapshot.regime)
        col4.metric("RSI", f"{snapshot.rsi:.1f}")

        st.info(snapshot.rationale)

        # Strategy recommendation
        rec = recommend_strategy(snapshot)
        st.subheader("Recommended Strategy")
        st.write(f"**{rec['strategy']}**")
        st.write(rec.get("structure", ""))
        st.caption(rec.get("reason", ""))

    except Exception as e:
        st.error(f"Analysis failed: {e}")

# ---------------------------------------------------------
# 2. OPTION CHAIN (optional quick view)
# ---------------------------------------------------------
st.divider()
st.header("2. Quick Option Chain")

if st.button("Load NSE Option Chain"):
    try:
        with st.spinner("Fetching option chain…"):
            calls, puts, expiries, spot, pcr, expiry = get_nse_option_chain(index)

        st.metric("Spot", f"{spot:,.2f}")
        st.metric("PCR (OI)", f"{pcr:.3f}" if pcr else "N/A")
        st.write(f"**Expiry:** {expiry}")

        tab1, tab2 = st.tabs(["Calls", "Puts"])
        with tab1:
            st.dataframe(calls.head(20), use_container_width=True)
        with tab2:
            st.dataframe(puts.head(20), use_container_width=True)

    except Exception as e:
        st.error(f"Could not load option chain: {e}")

# ---------------------------------------------------------
# 3. PAYOFF CALCULATOR
# ---------------------------------------------------------
st.divider()
st.header("3. Payoff Calculator")

st.caption("Manual payoff calculation (premiums & strike distances entered by user).")

strategy_type = st.selectbox(
    "Strategy",
    ["Bull Put Credit Spread", "Bear Call Credit Spread", "Iron Condor", "Bull Call Debit Spread"]
)

spot = st.number_input("Current Spot", value=22000.0, step=50.0)
width = st.number_input("Spread Width", value=100.0, step=50.0)
short_premium = st.number_input("Short Premium", value=50.0, step=1.0)
long_premium = st.number_input("Long Premium", value=20.0, step=1.0)

if st.button("Calculate Payoff"):
    try:
        if "Credit" in strategy_type and "Bull Put" in strategy_type:
            payoff = credit_spread_payoff(spot, width, short_premium, long_premium)
        elif "Credit" in strategy_type and "Bear Call" in strategy_type:
            payoff = credit_spread_payoff(spot, width, short_premium, long_premium)
        elif "Iron Condor" in strategy_type:
            payoff = iron_condor_payoff(spot, width, short_premium, long_premium)
        else:
            payoff = debit_spread_payoff(spot, width, short_premium, long_premium)

        st.success(f"Max Profit / Loss result: {payoff}")

        # Simple visual
        prices = list(range(int(spot - 500), int(spot + 500), 25))
        # Note: real payoff functions may need adjustment based on exact implementation in options_engine.py
        st.line_chart(pd.DataFrame({"Price": prices, "P&L": [0]*len(prices)}))  # placeholder

    except Exception as e:
        st.error(f"Payoff calculation error: {e}")

st.divider()
st.caption(
    "Experimental research tool. Not financial advice. "
    "Always verify data and calculations before taking any trade."
)