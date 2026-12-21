import streamlit as st
import pandas as pd
import yfinance as yf
from datetime import datetime

def execute_top_trades(setups, max_trades=3, risk_pct=0.005):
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
        entry = float(setup[3])
        stop = float(setup[4])
        risk_per_share = abs(entry - stop)
        if risk_per_share <= 0:
            continue
        qty = max(1, int(risk_amount / risk_per_share))
        position = {
            "Symbol": symbol,
            "Side": direction,
            "Entry Price": round(entry, 2),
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

    positions = list(st.session_state.paper_positions)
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
            hit = current >= target_price or current <= stop_price
        else:
            stop_price = entry * (1 + stop_pct / 100)
            risk = stop_price - entry
            target_price = entry - risk * target_r
            pnl = (entry - current) * qty
            hit = current <= target_price or current >= stop_price

        if hit:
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

    if still_open:
        st.write("**Open Positions**")
        rows = []
        unrealized = 0.0
        for pos in still_open:
            try:
                current = float(yf.Ticker(f"{pos['Symbol']}.NS").history(period="1d")["Close"].iloc[-1])
            except Exception:
                current = pos["Entry Price"]
            entry = pos["Entry Price"]
            qty = pos["Qty"]
            side = pos["Side"]
            pnl = (current - entry) * qty if side == "BUY" else (entry - current) * qty
            unrealized += pnl
            rows.append({
                "Symbol": pos["Symbol"],
                "Side": side,
                "Entry": round(entry, 2),
                "Current": round(current, 2),
                "Qty": qty,
                "P&L": round(pnl, 2)
            })
        st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
        st.metric("Unrealized P&L", f"₹{unrealized:,.2f}")

    if closed:
        st.subheader("Performance Stats")
        df = pd.DataFrame(closed)
        wins = len(df[df["Result"] == "WIN"])
        total = len(df)
        win_rate = (wins / total * 100) if total > 0 else 0
        avg_r = df["R"].mean() if total > 0 else 0
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Total Trades", total)
        c2.metric("Win Rate", f"{win_rate:.1f}%")
        c3.metric("Avg R", f"{avg_r:.2f}")
        c4.metric("Daily P&L", f"₹{st.session_state.daily_pnl:,.2f}")
        st.dataframe(df.tail(20), use_container_width=True, hide_index=True)

    if not still_open and not closed:
        st.info("No trades yet.")