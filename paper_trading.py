import json
import os
from datetime import datetime

import pandas as pd
import pytz
import streamlit as st
import yfinance as yf


DATA_FILE = "paper_data.json"
IST = pytz.timezone("Asia/Kolkata")


def load_paper_data():
    if not os.path.exists(DATA_FILE):
        return [], [], 0.0

    try:
        with open(DATA_FILE, "r", encoding="utf-8") as file:
            data = json.load(file)

        return (
            data.get("paper_positions", []),
            data.get("closed_trades", []),
            float(data.get("daily_pnl", 0.0)),
        )
    except Exception:
        return [], [], 0.0


def save_paper_data(positions, closed, daily_pnl):
    data = {
        "paper_positions": positions,
        "closed_trades": closed,
        "daily_pnl": daily_pnl,
    }

    try:
        with open(DATA_FILE, "w", encoding="utf-8") as file:
            json.dump(data, file, indent=2, default=str)
    except Exception as error:
        st.warning(f"Could not save paper data: {error}")


def get_current_price(symbol):
    """Fetch the latest available 5-minute close for the symbol."""
    try:
        ticker = yf.Ticker(f"{symbol}.NS")
        history = ticker.history(period="1d", interval="5m")

        if history is None or history.empty:
            return None

        if history.index.tz is None:
            history = history.tz_localize("UTC").tz_convert(IST)
        else:
            history = history.tz_convert(IST)

        today = datetime.now(IST).date()
        today_history = history[history.index.date == today]

        if today_history.empty:
            today_history = history

        current = float(today_history["Close"].iloc[-1])
        return current if current > 0 else None
    except Exception:
        return None


def reset_daily_state_if_needed():
    today = datetime.now(IST).strftime("%Y-%m-%d")

    if st.session_state.get("paper_trading_date") != today:
        st.session_state.paper_trading_date = today
        st.session_state.daily_pnl = 0.0
        st.session_state.trading_disabled = False

        save_paper_data(
            st.session_state.paper_positions,
            st.session_state.closed_trades,
            0.0,
        )


def show_paper_trading():
    st.subheader("Paper Trading Dashboard")

    for key, default in (
        ("paper_positions", []),
        ("closed_trades", []),
        ("daily_pnl", 0.0),
        ("starting_capital", 100000.0),
        ("trading_disabled", False),
    ):
        if key not in st.session_state:
            st.session_state[key] = default

    reset_daily_state_if_needed()

    positions = st.session_state.paper_positions
    closed = st.session_state.closed_trades
    still_open = []

    for position in positions:
        symbol = position.get("Symbol", "")
        entry = float(position.get("Entry Price", 0))
        stop_price = float(position.get("Stop Price", 0))
        target_price = float(position.get("Target Price", 0))
        quantity = int(position.get("Qty", 0))
        side = position.get("Side", "BUY")

        current = get_current_price(symbol)
        if current is None:
            still_open.append(position)
            continue

        if entry <= 0 or stop_price <= 0 or target_price <= 0 or quantity <= 0:
            still_open.append(position)
            continue

        if side == "BUY":
            pnl = (current - entry) * quantity
            hit_target = current >= target_price
            hit_stop = current <= stop_price
        else:
            pnl = (entry - current) * quantity
            hit_target = current <= target_price
            hit_stop = current >= stop_price

        if hit_target or hit_stop:
            risk = (
                entry - stop_price
                if side == "BUY"
                else stop_price - entry
            )
            r_multiple = (
                pnl / (risk * quantity)
                if risk > 0 and quantity > 0
                else 0.0
            )

            closed.append({
                "Symbol": symbol,
                "Side": side,
                "Entry": round(entry, 2),
                "Exit": round(current, 2),
                "Qty": quantity,
                "P&L": round(pnl, 2),
                "R": round(r_multiple, 3),
                "Result": "WIN" if pnl > 0 else "LOSS",
                "Exit Reason": "TARGET" if hit_target else "STOP",
                "Entry Time": position.get("Entry Time", "N/A"),
                "Exit Time": datetime.now(IST).strftime(
                    "%Y-%m-%d %H:%M:%S"
                ),
            })

            st.session_state.daily_pnl += pnl
        else:
            position["Stop Price"] = round(stop_price, 2)
            position["Target Price"] = round(target_price, 2)
            still_open.append(position)

    st.session_state.paper_positions = still_open
    st.session_state.closed_trades = closed

    starting_capital = float(st.session_state.starting_capital)
    daily_pnl = float(st.session_state.daily_pnl)

    daily_loss_pct = (
        daily_pnl / starting_capital * 100
        if starting_capital > 0
        else 0.0
    )

    if daily_loss_pct <= -2.0:
        st.session_state.trading_disabled = True
        st.error(
            f"Daily Loss Limit Hit ({daily_loss_pct:.2f}%). "
            "No new trades allowed today."
        )
    else:
        st.session_state.trading_disabled = False

    save_paper_data(
        still_open,
        closed,
        st.session_state.daily_pnl,
    )

    if still_open:
        st.write("**Open Positions**")

        open_rows = []
        unrealized_pnl = 0.0
        open_risk = 0.0

        for position in still_open:
            symbol = position["Symbol"]
            current = get_current_price(symbol)

            if current is None:
                current = float(position["Entry Price"])

            entry = float(position["Entry Price"])
            stop_price = float(position["Stop Price"])
            quantity = int(position["Qty"])
            side = position["Side"]

            pnl = (
                (current - entry) * quantity
                if side == "BUY"
                else (entry - current) * quantity
            )

            risk = (
                entry - stop_price
                if side == "BUY"
                else stop_price - entry
            )

            unrealized_pnl += pnl
            open_risk += max(risk * quantity, 0.0)

            open_rows.append({
                "Symbol": symbol,
                "Side": side,
                "Entry": round(entry, 2),
                "Stop Loss": round(stop_price, 2),
                "Target": round(float(position["Target Price"]), 2),
                "Current": round(current, 2),
                "Qty": quantity,
                "P&L": round(pnl, 2),
                "Entry Time": position.get("Entry Time", "N/A"),
            })

        st.dataframe(
            pd.DataFrame(open_rows),
            width="stretch",
            hide_index=True,
        )

        column1, column2 = st.columns(2)
        column1.metric("Unrealized P&L", f"₹{unrealized_pnl:,.2f}")
        column2.metric("Open Risk", f"₹{open_risk:,.2f}")

    if closed:
        st.subheader("Performance Stats")

        closed_df = pd.DataFrame(closed)

        # Defensive: ensure required columns exist (handles old / inconsistent records)
        for col, default in (("R", 0.0), ("P&L", 0.0), ("Result", "LOSS")):
            if col not in closed_df.columns:
                closed_df[col] = default

        wins = len(closed_df[closed_df["Result"] == "WIN"])
        total = len(closed_df)

        win_rate = wins / total * 100 if total else 0.0
        avg_r = closed_df["R"].mean() if total else 0.0

        gross_profit = closed_df.loc[
            closed_df["P&L"] > 0,
            "P&L",
        ].sum()

        gross_loss = abs(closed_df.loc[
            closed_df["P&L"] < 0,
            "P&L",
        ].sum())

        if gross_loss > 0:
            profit_factor = gross_profit / gross_loss
        else:
            profit_factor = float("inf") if gross_profit > 0 else 0.0

        column1, column2, column3, column4 = st.columns(4)
        column1.metric("Total Trades", total)
        column2.metric("Win Rate", f"{win_rate:.1f}%")
        column3.metric("Avg R", f"{avg_r:.3f}")
        column4.metric(
            "Profit Factor",
            (
                f"{profit_factor:.2f}"
                if profit_factor != float("inf")
                else "Inf"
            ),
        )

        st.subheader("Historical Trade Journal")

        display_columns = [
            "Symbol",
            "Side",
            "Entry",
            "Exit",
            "Qty",
            "P&L",
            "R",
            "Result",
            "Exit Reason",
            "Entry Time",
            "Exit Time",
        ]
        available_columns = [
            column
            for column in display_columns
            if column in closed_df.columns
        ]

        st.dataframe(
            closed_df[available_columns].iloc[::-1],
            width="stretch",
            hide_index=True,
        )

    if not still_open and not closed:
        st.info("No trades yet.")