import streamlit as st
import pandas as pd
import yfinance as yf
from datetime import datetime
import json
import os

DATA_FILE = "paper_data.json"

def load_paper_data():
    if os.path.exists(DATA_FILE):
        try:
            with open(DATA_FILE, "r") as f:
                data = json.load(f)
                return (
                    data.get("paper_positions", []),
                    data.get("closed_trades", []),
                    data.get("daily_pnl", 0.0)
                )
        except Exception:
            pass
    return [], [], 0.0

def save_paper_data(positions, closed, daily_pnl):
    data = {
        "paper_positions": positions,
        "closed_trades": closed,
        "daily_pnl": daily_pnl
    }
    try:
        with open(DATA_FILE, "w") as f:
            json.dump(data, f, indent=2, default=str)
    except Exception as e:
        st.warning(f"Could not save paper data: {e}")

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
        target_r = pos.get("Target R", 2.0)

        # Prefer stored ATR+Structure stop price
        if "Stop Price" in pos and pos["Stop Price"]:
            stop_price = float(pos["Stop Price"])
        else:
            # Fallback
            stop_pct = 1.2
            stop_price = entry * (1 - stop_pct / 100) if side == "BUY" else entry * (1 + stop_pct / 100)

        if side == "BUY":
            risk = entry - stop_price
            target_price = entry + risk * target_r if risk > 0 else entry * 1.02
            pnl = (current - entry) * qty
            hit_target = current >= target_price
            hit_stop = current <= stop_price
        else:
            risk = stop_price - entry
            target_price = entry - risk * target_r if risk > 0 else entry * 0.98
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
                "Entry Time": pos.get("Entry Time", "N/A"),
                "Exit Time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            })
            st.session_state.daily_pnl += pnl
        else:
            pos["Stop Price"] = round(stop_price, 2)
            pos["Target Price"] = round(target_price, 2)
            still_open.append(pos)

    st.session_state.paper_positions = still_open
    st.session_state.closed_trades = closed

    save_paper_data(still_open, closed, st.session_state.daily_pnl)

    starting = st.session_state.get("starting_capital", 100000)
    daily_loss_pct = (st.session_state.daily_pnl / starting) * 100
    if daily_loss_pct <= -2.0:
        st.error(f"Daily Loss Limit Hit ({daily_loss_pct:.2f}%). No new trades allowed today.")
        st.session_state.trading_disabled = True
    else:
        st.session_state.trading_disabled = False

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
                "P&L": round(pnl, 2),
                "Entry Time": pos.get("Entry Time", "N/A")
            })
        st.dataframe(pd.DataFrame(open_rows), use_container_width=True, hide_index=True)
        st.metric("Unrealized P&L", f"₹{unrealized:,.2f}")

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

        st.subheader("Historical Trade Journal")
        display_cols = ["Symbol", "Side", "Entry", "Exit", "Qty", "P&L", "R", "Result", "Entry Time", "Exit Time"]
        available = [c for c in display_cols if c in df_closed.columns]
        st.dataframe(df_closed[available].iloc[::-1], use_container_width=True, hide_index=True)

    if not still_open and not closed:
        st.info("No trades yet.")