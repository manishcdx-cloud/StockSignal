import streamlit as st
import pandas as pd
import yfinance as yf

def show_paper_trading():
    """
    Displays the paper trading dashboard.
    Reads positions from st.session_state.paper_positions
    """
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

        if side == "BUY":
            pnl = (current - entry) * qty
        else:
            pnl = (entry - current) * qty

        total_pnl += pnl

        rows.append({
            "Symbol": symbol,
            "Side": side,
            "Entry": round(entry, 2),
            "Current": round(current, 2),
            "Qty": qty,
            "P&L": round(pnl, 2),
            "Status": pos.get("Status", "OPEN")
        })

    # Metrics
    starting_capital = st.session_state.get("starting_capital", 100000)
    current_equity = starting_capital + total_pnl

    col1, col2, col3 = st.columns(3)
    col1.metric("Capital", f"₹{starting_capital:,.0f}")
    col2.metric("Current Equity", f"₹{current_equity:,.0f}")
    col3.metric("Unrealized P&L", f"₹{total_pnl:,.2f}")

    # Positions table
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

    # Equity curve
    if "equity_curve" in st.session_state:
        st.subheader("Equity Curve")
        equity_df = pd.DataFrame({"Equity": st.session_state.equity_curve})
        st.line_chart(equity_df)