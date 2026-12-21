import streamlit as st
import yfinance as yf
from datetime import datetime

def init_paper_trading():
    if "paper_trades" not in st.session_state:
        st.session_state.paper_trades = []
    if "paper_capital" not in st.session_state:
        st.session_state.paper_capital = 100000

def get_current_price(symbol):
    try:
        ticker = yf.Ticker(f"{symbol}.NS")
        data = ticker.history(period="1d", interval="1m")
        if not data.empty:
            return float(data["Close"].iloc[-1])
    except Exception:
        pass
    return None

def execute_top_trades(setups, max_trades=3, risk_pct=0.005):
    """Execute top setups as paper trades with SL."""
    init_paper_trading()
    risk_amount = st.session_state.paper_capital * risk_pct
    executed = 0

    for setup in setups[:max_trades]:
        symbol, score, direction, entry, stop, target = setup
        risk_per_share = abs(entry - stop)
        if risk_per_share <= 0:
            continue
        qty = int(risk_amount / risk_per_share)
        if qty < 1:
            continue

        trade = {
            "symbol": symbol,
            "direction": direction,
            "entry": round(entry, 2),
            "stop": round(stop, 2),
            "target": round(target, 2),
            "qty": qty,
            "time": datetime.now().strftime("%H:%M"),
            "status": "Open"
        }
        st.session_state.paper_trades.append(trade)
        executed += 1

    return executed

def show_paper_trading():
    init_paper_trading()
    st.subheader("Paper Trading")
    st.metric("Capital", f"₹{st.session_state.paper_capital:,.0f}")

    if not st.session_state.paper_trades:
        st.info("No open paper trades.")
        return

    for trade in st.session_state.paper_trades:
        current = get_current_price(trade["symbol"])
        pnl = 0
        status = trade.get("status", "Open")

        if current:
            if trade["direction"] == "BUY":
                pnl = (current - trade["entry"]) * trade["qty"]
                if current <= trade["stop"]:
                    status = "SL Hit"
                elif current >= trade["target"]:
                    status = "Target Hit"
            else:
                pnl = (trade["entry"] - current) * trade["qty"]
                if current >= trade["stop"]:
                    status = "SL Hit"
                elif current <= trade["target"]:
                    status = "Target Hit"

        color = "green" if pnl >= 0 else "red"
        st.markdown(f"""
        **{trade['symbol']}** {trade['direction']} ({trade['time']})  
        Entry: ₹{trade['entry']} | SL: ₹{trade['stop']} | Target: ₹{trade['target']}  
        Qty: {trade['qty']} | Current: ₹{current or 'N/A'}  
        P&L: :{color}[₹{pnl:,.0f}] | Status: **{status}**
        """)
        st.divider()

    if st.button("Clear All Paper Trades"):
        st.session_state.paper_trades = []
        st.rerun()