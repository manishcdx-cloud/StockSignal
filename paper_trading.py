import streamlit as st
import pandas as pd
import yfinance as yf
from datetime import datetime

def execute_top_trades(setups, max_trades=3, risk_pct=0.005):
    """Execute top setups as paper trades with SL."""
    if "paper_positions" not in st.session_state:
        st.session_state.paper_positions = []
    if "paper_capital" not in st.session_state:
        st.session_state.paper_capital = 100000

    risk_amount = st.session_state.paper_capital * risk_pct
    executed = 0

    for setup in setups[:max_trades]:
        if len(setup) < 5:
            continue
        symbol = setup[0]
        direction = setup[2]
        entry = setup[3]
        stop = setup[4]
        target = setup[5] if len(setup) > 5 else entry + (entry - stop) * 1.8

        risk_per_share = abs(entry - stop)
        if risk_per_share <= 0:
            continue
        qty = max(1, int(risk_amount / risk_per_share))

        position = {
            "Symbol": symbol,
            "Side": direction,
            "Entry Price": round(float(entry), 2),
            "Qty": qty,
            "Stop Loss %": round(abs((stop - entry) / entry * 100), 2),
            "Target R": 1.8,
            "Time": datetime.now().strftime("%H:%M")
        }
        st.session_state.paper_positions.append(position)
        executed += 1

    return executed

def show_paper_trading():
    st.subheader("Paper Trading Dashboard")

    if "paper_positions" not in st.session_state:
        st.session_state.paper_positions = []
    if "closed_trades" not in st.session_state:
        st.session_state.closed_trades = []
    if "daily_pnl" not in st.session_state:
        st.session_state.daily_pnl = 0.0

    positions = st.session_state.paper_positions
    closed = st.session_state.closed_trades

    still_open = []
    for pos in positions:
        symbol = pos.get("Symbol", "")
        try:
            current = float(yf.Ticker(f"{symbol}.NS").history(period="1d")["Close"].iloc[-1])
        except Exception:
            current = pos.get("Entry Price", 0)

        entry = pos.get("Entry Price", 0)
        qty = pos.get("Qty", 0)
        side = pos.get("Side", "BUY")
        stop_pct = pos.get("Stop Loss %", 0.8)
        target_r = pos.get("Target R", 2.0)

        if side == "BUY":
            stop_price = entry * (1 - stop_pct / 100)
            risk = entry - stop_price
            target_price = entry + risk * target_r
            pnl = (current - entry) * qty
            hit_target = current >= target_price
            hit_stop = current <= stop_price
        else:
            stop_price = entry * (1 + stop_pct / 100)
            risk = stop_price - entry
            target_price = entry - risk * target_r
            pnl = (entry - current) * qty
            hit_target = current <= target_price
            hit_stop = current >= stop_price

        if hit_target or hit_stop:
            r_multiple = (pnl / (risk * qty)) if risk > 0 and qty > 0 else 0
            closed.append({
                "Symbol": symbol,
                "Side": side,
                "Entry": round(entry, 2),
                "Exit": round(current, 2),
                "Qty": qty,
                "P&L": round(pnl, 2),
                "R": round(r_multiple, 2),
                "Result": "WIN" if pnl > 0 else "LOSS",
                "Time": datetime.now().strftime("%H:%M")
            })
            st.session_state.daily_pnl += pnl
        else:
            still_open.append(pos)

    st.session_state.paper_positions = still_open

    starting = st.session_state.get("starting_capital", 100000)
    daily_loss_pct = (st.session_state.daily_pnl / starting) * 100 if starting else 0
    if daily_loss_pct <= -2.0:
        st.error(f"Daily Loss Limit Hit ({daily_loss_pct:.2f}%). No new trades allowed today.")
        st.session_state.trading_disabled = True
    else