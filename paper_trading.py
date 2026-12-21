import streamlit as st
import pandas as pd
import yfinance as yf

def show_paper_trading():
    st.subheader("Paper Trading Dashboard")

    if "paper_positions" not in st.session_state or not st.session_state.paper_positions:
        st.info("No open paper trades yet.")
        return

    positions = st.session_state.paper_positions
    rows = []
    total_pnl = 0.0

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

        # Calculate stop and target prices
        if side == "BUY":
            stop_price = entry * (1 - stop_pct / 100)
            risk_per_share = entry - stop_price
            target_price = entry + (risk_per_share * target_r)
            pnl = (current - entry) * qty
        else:
            stop_price = entry * (1 + stop_pct / 100)
            risk_per_share = stop_price - entry
            target_price = entry - (risk_per_share * target_r)
            pnl = (entry - current) * qty

        total_pnl += pnl

        # Check if target or stop hit (for display)
        status = pos.get("Status", "OPEN")
        if side == "BUY":
            if current >= target_price:
                status = "TARGET HIT"
            elif current <= stop_price:
                status = "STOP HIT"
        else:
            if current <= target_price:
                status = "TARGET HIT"
            elif current >= stop_price:
                status = "STOP HIT"

        rows.append({
            "Symbol": symbol,
            "Side": side,
            "Entry": round(entry, 2),
            "Current": round(current, 2),
            "Stop": round(stop_price, 2),
            "Target (2R)": round(target_price, 2),
            "Qty": qty,
            "P&L": round(pnl, 2),
            "Status": status
        })

    starting_capital = st.session_state.get("starting_capital", 100000)
    current_equity = starting_capital + total_pnl

    col1, col2, col3 = st.columns(3)
    col1.metric("Capital", f"₹{starting_capital:,.0f}")
    col2.metric("Current Equity", f"₹{current_equity:,.0f}")
    col3.metric("Unrealized P&L", f"₹{total_pnl:,.2f}")

    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    if "equity_curve" in st.session_state:
        st.subheader("Equity Curve")
        st.line_chart(pd.DataFrame({"Equity": st.session_state.equity_curve}))