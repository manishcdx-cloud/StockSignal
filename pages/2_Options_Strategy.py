# =========================================================
# pages/2_Options_Strategy.py
# =========================================================
import json
import os
from datetime import datetime

import pandas as pd
import plotly.graph_objects as go
import pytz
import streamlit as st

from options_engine import (
    analyse_market,
    recommend_strategy,
    credit_spread_payoff,
    debit_spread_payoff,
    iron_condor_payoff,
)
from nse_data import get_nse_option_chain

IST = pytz.timezone("Asia/Kolkata")
OPTIONS_PAPER_FILE = "options_paper_data.json"

# =========================================================
# PAPER TRADING HELPERS
# =========================================================
def load_options_paper_data():
    if not os.path.exists(OPTIONS_PAPER_FILE):
        return [], [], 0.0
    try:
        with open(OPTIONS_PAPER_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return (
            data.get("positions", []),
            data.get("closed", []),
            float(data.get("daily_pnl", 0.0)),
        )
    except Exception:
        return [], [], 0.0


def save_options_paper_data(positions, closed, daily_pnl):
    data = {
        "positions": positions,
        "closed": closed,
        "daily_pnl": daily_pnl,
    }
    try:
        with open(OPTIONS_PAPER_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, default=str)
    except Exception as e:
        st.warning(f"Could not save options paper data: {e}")


def reset_options_daily_if_needed():
    today = datetime.now(IST).strftime("%Y-%m-%d")
    if st.session_state.get("options_paper_date") != today:
        st.session_state.options_paper_date = today
        st.session_state.options_daily_pnl = 0.0
        st.session_state.options_trading_disabled = False
        save_options_paper_data(
            st.session_state.get("options_paper_positions", []),
            st.session_state.get("options_closed_trades", []),
            0.0,
        )


def show_options_paper_trading():
    st.subheader("Options Paper Trading Dashboard")

    defaults = {
        "options_paper_positions": [],
        "options_closed_trades": [],
        "options_daily_pnl": 0.0,
        "options_starting_capital": 100000.0,
        "options_trading_disabled": False,
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v

    if "options_paper_loaded" not in st.session_state:
        pos, closed, pnl = load_options_paper_data()
        st.session_state.options_paper_positions = pos
        st.session_state.options_closed_trades = closed
        st.session_state.options_daily_pnl = pnl
        st.session_state.options_paper_loaded = True

    reset_options_daily_if_needed()

    positions = st.session_state.options_paper_positions
    closed = st.session_state.options_closed_trades

    if positions:
        st.write("**Open Options Positions**")

        display_rows = []
        for idx, pos in enumerate(positions):
            strategy = pos.get("strategy", "Iron Condor")
            underlying = pos.get("underlying", "NIFTY")
            qty = pos.get("quantity", 0)
            entry_time = pos.get("entry_time", "N/A")
            legs = pos.get("legs", [])

            if legs:
                for leg in legs:
                    display_rows.append({
                        "Position #": idx + 1,
                        "Strategy": strategy,
                        "Underlying": underlying,
                        "Leg": leg.get("action"),
                        "Strike": leg.get("strike"),
                        "Type": leg.get("option_type"),
                        "Premium": f"₹{leg.get('premium', 0):.2f}",
                        "Qty": qty,
                        "Entry Time": entry_time,
                    })
            else:
                display_rows.append({
                    "Position #": idx + 1,
                    "Strategy": strategy,
                    "Underlying": underlying,
                    "Leg": "Combined",
                    "Strike": "-",
                    "Type": "-",
                    "Premium": f"₹{pos.get('entry_credit', 0):.2f}",
                    "Qty": qty,
                    "Entry Time": entry_time,
                })

        if display_rows:
            st.dataframe(pd.DataFrame(display_rows), use_container_width=True, hide_index=True)

        for i, pos in enumerate(positions):
            if st.button(f"Close Full Position #{i+1}", key=f"close_opt_{i}"):
                closed.append({
                    "Strategy": pos.get("strategy"),
                    "Underlying": pos.get("underlying"),
                    "Qty": pos.get("quantity"),
                    "Entry Credit": pos.get("entry_credit", 0),
                    "P&L": 0.0,
                    "Result": "CLOSED",
                    "Entry Time": pos.get("entry_time"),
                    "Exit Time": datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S"),
                    "Legs": pos.get("legs", []),
                })
                positions.pop(i)
                st.session_state.options_paper_positions = positions
                st.session_state.options_closed_trades = closed
                save_options_paper_data(positions, closed, st.session_state.options_daily_pnl)
                st.rerun()

    starting = float(st.session_state.options_starting_capital)
    daily_pnl = float(st.session_state.options_daily_pnl)
    daily_loss_pct = (daily_pnl / starting * 100) if starting > 0 else 0

    if daily_loss_pct <= -2.0:
        st.session_state.options_trading_disabled = True
        st.error(f"Daily Loss Limit Hit ({daily_loss_pct:.2f}%). No new options trades allowed today.")
    else:
        st.session_state.options_trading_disabled = False

    col1, col2 = st.columns(2)
    col1.metric("Daily P&L", f"₹{daily_pnl:,.2f}")
    col2.metric("Open Positions", len(positions))

    # ==================== REAL-WORLD CAPITAL REQUIRED ====================
    if positions:
        st.divider()
        st.subheader("Real-World Capital Required")

        total_estimated_margin = 0.0
        margin_details = []

        for idx, pos in enumerate(positions):
            lots = pos.get("quantity", 65) / 65 if pos.get("quantity", 0) > 0 else 1
            max_loss = abs(pos.get("max_loss", 0))

            base_margin_per_lot = 55000
            if max_loss > 0:
                risk_based = max_loss * 2.2
                est_margin_per_lot = max(base_margin_per_lot, risk_based)
            else:
                est_margin_per_lot = base_margin_per_lot

            position_margin = est_margin_per_lot * lots
            total_estimated_margin += position_margin

            margin_details.append({
                "Position": f"#{idx + 1}",
                "Strategy": pos.get("strategy", "Iron Condor"),
                "Lots": round(lots, 1),
                "Est. Margin": f"₹{position_margin:,.0f}"
            })

        st.metric(
            label="Total Amount Required (Approx.)",
            value=f"₹{total_estimated_margin:,.0f}",
            delta="Includes buffer for SPAN + Exposure"
        )

        st.caption(
            "This is an **estimated real-world margin** for NIFTY Iron Condor positions "
            "(typically ₹50,000 – ₹90,000 per lot). Actual margin varies with VIX, wing width, "
            "days to expiry, and your broker. Always verify with your broker’s margin calculator before live trading."
        )

        if margin_details:
            st.dataframe(pd.DataFrame(margin_details), use_container_width=True, hide_index=True)

    if closed:
        st.subheader("Closed Options Trades")
        st.dataframe(pd.DataFrame(closed), use_container_width=True, hide_index=True)

    save_options_paper_data(
        st.session_state.options_paper_positions,
        st.session_state.options_closed_trades,
        st.session_state.options_daily_pnl,
    )


# =========================================================
# IRON CONDOR HELPERS (keep your existing ones)
# =========================================================
def prepare_iron_condor(calls, puts, spot):
    """Auto-select Iron Condor. Returns None if not possible."""
    try:
        if spot is None or float(spot) <= 0:
            return None
        # ... (keep your existing clean_option_data + pair selection logic here)
        # Return the selected structure or None
        return None  # placeholder — replace with your original logic
    except Exception:
        return None


# =========================================================
# MAIN PAGE
# =========================================================
st.set_page_config(
    page_title="Options Strategy | StockSignal",
    page_icon="📊",
    layout="wide",
)

st.title("📊 Options Strategy Analyzer")
st.caption("Market regime analysis + defined-risk options payoff calculator")

# ---------- 1. Market Regime ----------
st.header("1. Market Regime Analysis")
index = st.selectbox("Index", ["NIFTY", "BANK NIFTY"])

if st.button("Analyse Market", type="primary"):
    with st.spinner("Analysing..."):
        snapshot = analyse_market(index)
        st.session_state.snapshot = snapshot
        st.session_state.recommendation = recommend_strategy(snapshot)

if "snapshot" in st.session_state:
    snap = st.session_state.snapshot
    st.write(f"**Bias:** {snap.bias} | **Regime:** {snap.regime}")
    st.write(snap.rationale)

# ---------- 2. Option Chain ----------
st.divider()
st.header("2. Quick Option Chain")
if st.button("Load NSE Option Chain"):
    with st.spinner("Fetching..."):
        calls, puts, expiries, spot, pcr, expiry = get_nse_option_chain(index)
        st.session_state.calls = calls
        st.session_state.puts = puts
        st.session_state.spot = spot

# ---------- 3. Payoff Calculator ----------
st.divider()
st.header("3. Payoff Calculator")
strategy_type = st.selectbox("Strategy", ["Iron Condor", "Bull Put Credit Spread", "Bear Call Credit Spread"])

# (Keep your existing manual input fields and payoff calculation logic here)

# ---------- 4. Paper Trading Dashboard ----------
st.divider()
show_options_paper_trading()

st.caption("Paper trading is simulated. Not real money. Use for practice only.")