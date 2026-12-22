import streamlit as st
import pandas as pd
import yfinance as yf
from datetime import datetime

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

    # Process open positions for exits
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
            r_multiple = (pnl / (risk * qty)) if risk > 0 else 0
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
            pos["Stop Price"] = round(stop_price, 2)
            pos["Target Price"] = round(target_price, 2)
            still_open.append(pos)

    st.session_state.paper_positions = still_open

    # Daily Loss Limit Check
    starting = st.session_state.get("starting_capital", 100000)
    daily_loss_pct = (st.session_state.daily_pnl / starting) * 100
    if daily_loss_pct <= -2.0:
        st.error(f"Daily Loss Limit Hit ({daily_loss_pct:.2f}%). No new trades allowed today.")
        st.session_state.trading_disabled = True
    else:
        st.session_state.trading_disabled = False

    # Open Positions Display
    if still_open:
        st.write("**Open Positions**")
        open_rows = []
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
            open_rows.append({
                "Symbol": pos["Symbol"],
                "Side": side,
                "Entry": round(entry, 2),
                "Stop Loss": pos.get("Stop Price", "-"),
                "Target": pos.get("Target Price", "-"),
                "Current": round(current, 2),
                "Qty": qty,
                "P&L": round(pnl, 2)
            })
        st.dataframe(pd.DataFrame(open_rows), use_container_width=True, hide_index=True)
        st.metric("Unrealized P&L", f"₹{unrealized:,.2f}")

    # Performance Stats
    if closed:
        st.subheader("Performance Stats")
        df_closed = pd.DataFrame(closed)
        wins = len(df_closed[df_closed["Result"] == "WIN"])
        total = len(df_closed)
        win_rate = (wins / total * 100) if total > 0 else 0
        avg_r = df_closed["R"].mean() if total > 0 else 0

        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Total Trades", total)
        c2.metric("Win Rate", f"{win_rate:.1f}%")
        c3.metric("Avg R", f"{avg_r:.2f}")
        c4.metric("Daily P&L", f"₹{st.session_state.daily_pnl:,.2f}")

        st.subheader("Trade Journal")
        st.dataframe(df_closed.tail(20), use_container_width=True, hide_index=True)

    if not still_open and not closed:
        st.info("No trades yet.")