import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import json
import os
from datetime import datetime
import pytz

from options_engine import (
    analyse_market,
    recommend_strategy,
    iron_condor_payoff,
)
from nse_data import get_nse_option_chain

IST = pytz.timezone("Asia/Kolkata")
OPTIONS_PAPER_FILE = "options_paper_data.json"

# =========================================================
# PAGE CONFIG
# =========================================================
st.set_page_config(
    page_title="Options Strategy | StockSignal",
    page_icon="📊",
    layout="wide",
)

st.title("📊 Options Strategy Analyzer")
st.caption(
    "Market regime analysis, automatic NSE option-chain loading, "
    "defined-risk payoff analysis and Paper Trading."
)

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
        rows = []
        for pos in positions:
            rows.append({
                "Strategy": pos.get("strategy", "Iron Condor"),
                "Underlying": pos.get("underlying", "NIFTY"),
                "Entry Credit": f"₹{pos.get('entry_credit', 0):,.2f}",
                "Qty": pos.get("quantity", 0),
                "Max Profit": f"₹{pos.get('max_profit', 0):,.2f}",
                "Max Loss": f"₹{pos.get('max_loss', 0):,.2f}",
                "Entry Time": pos.get("entry_time", "N/A"),
            })
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

        for i, pos in enumerate(positions):
            if st.button(f"Close Position #{i+1}", key=f"close_opt_{i}"):
                exit_credit = pos.get("entry_credit", 0)
                pnl = (pos.get("entry_credit", 0) - exit_credit) * pos.get("quantity", 1)
                closed.append({
                    "Strategy": pos.get("strategy"),
                    "Underlying": pos.get("underlying"),
                    "Entry Credit": pos.get("entry_credit"),
                    "Exit Credit": exit_credit,
                    "Qty": pos.get("quantity"),
                    "P&L": round(pnl, 2),
                    "Result": "CLOSED",
                    "Entry Time": pos.get("entry_time"),
                    "Exit Time": datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S"),
                })
                st.session_state.options_daily_pnl += pnl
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

    if closed:
        st.subheader("Closed Options Trades")
        st.dataframe(pd.DataFrame(closed), use_container_width=True, hide_index=True)

    save_options_paper_data(
        st.session_state.options_paper_positions,
        st.session_state.options_closed_trades,
        st.session_state.options_daily_pnl,
    )


# =========================================================
# OPTION DATA HELPERS
# =========================================================
def clean_option_data(df):
    if df is None or df.empty:
        return pd.DataFrame()
    data = df.copy()
    if "strikePrice" not in data.columns:
        raise ValueError("Missing option-chain column: strikePrice")
    data["strikePrice"] = pd.to_numeric(data["strikePrice"], errors="coerce")
    for col in ["lastPrice", "bidPrice", "askPrice"]:
        if col not in data.columns:
            data[col] = 0.0
        data[col] = pd.to_numeric(data[col], errors="coerce").fillna(0.0)
    data["usablePremium"] = data["lastPrice"]
    midpoint_valid = (
        (data["bidPrice"] > 0) &
        (data["askPrice"] > 0) &
        (data["askPrice"] >= data["bidPrice"])
    )
    midpoint = (data["bidPrice"] + data["askPrice"]) / 2
    data.loc[(data["usablePremium"] <= 0) & midpoint_valid, "usablePremium"] = midpoint
    data = data.dropna(subset=["strikePrice"])
    data = data[(data["strikePrice"] > 0) & (data["usablePremium"] > 0)]
    return data.sort_values("strikePrice").drop_duplicates("strikePrice").reset_index(drop=True)


def prepare_iron_condor(calls, puts, spot):
    if spot is None or float(spot) <= 0:
        raise ValueError("Invalid underlying spot price.")
    calls = clean_option_data(calls)
    puts = clean_option_data(puts)
    if calls.empty or puts.empty:
        raise ValueError("No valid option premiums found.")
    if len(calls) < 2 or len(puts) < 2:
        raise ValueError("Insufficient valid call