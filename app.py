import streamlit as st
import pandas as pd
from datetime import datetime
import pytz

from scanner import scan_stocks
from paper_trading import show_paper_trading

try:
    from streamlit_autorefresh import st_autorefresh
except ImportError:
    st_autorefresh = None

try:
    from nifty500 import NIFTY500 as nifty500_tickers
except ImportError:
    st.error("Could not load nifty500.py")
    nifty500_tickers = []

# Session state initialization
if "paper_positions" not in st.session_state:
    st.session_state.paper_positions = []
if "equity_curve" not in st.session_state:
    st.session_state.equity_curve = [100000.0]
if "starting_capital" not in st.session_state:
    st.session_state.starting_capital = 100000.0

st.set_page_config(page_title="StockSignal", page_icon="📈", layout="wide")
st.title("StockSignal")
st.caption("High Probability Intra-day Stock Scanner | Nifty 500")

def is_market_open():
    ist = pytz.timezone("Asia/Kolkata")
    now = datetime.now(ist)
    if now.weekday() >= 5:
        return False
    market_open = now.replace(hour=9, minute=15, second=0, microsecond=0)
    market_close = now.replace(hour=15, minute=30, second=0, microsecond=0)
    return market_open <= now <= market_close

# Auto-refresh during market hours
if st_autorefresh and is_market_open():
    st_autorefresh(interval=45000, key="auto_refresh")

# Controls
st.subheader("Trading Guru Scanner")
col1, col2, col3 = st.columns(3)
with col1:
    min_change = st.number_input("Min % Change", value=1.8, step=0.1)
with col2:
    risk_per_trade = st.number_input("Risk per Trade (%)", value=1.0, step=0.1)
with col3:
    stop_loss_pct = st.number_input("Stop Loss (%)", value=0.8, step=0.1)

auto_paper = st.checkbox("Auto Paper Trade Top 6", value=True)
st.caption(f"Universe: {len(nifty500_tickers)} stocks")

# Run Scan
run_scan = st.button("Run Guru Scan", type="primary")
if run_scan or (st_autorefresh and is_market_open()):
    if nifty500_tickers:
        with st.spinner("Scanning Nifty 500..."):
            df = scan_stocks(nifty500_tickers, min_change)

            if not df.empty:
                st.success(f"Found {len(df)} high-probability setups")
                st.dataframe(df.drop(columns=["Score"]), use_container_width=True, hide_index=True)

                # Auto paper trading with risk management
                if auto_paper:
                    capital = st.session_state.equity_curve[-1]
                    risk_amount = capital * (risk_per_trade / 100.0)

                    for _, row in df.head(6).iterrows():
                        entry = row["LTP"]
                        sl_distance = entry * (stop_loss_pct / 100.0)
                        qty = int(risk_amount / sl_distance) if sl_distance > 0 else 1
                        qty = max(qty, 1)

                        st.session_state.paper_positions.append({
                            "Symbol": row["Symbol"],
                            "Side": row["Direction"],
                            "Entry Price": entry,
                            "Qty": qty,
                            "Status": "OPEN"
                        })

                    st.success("Top 6 risk-managed paper trades added")
            else:
                st.info("No stocks matched the filters.")

# Paper Trading Section
st.divider()
show_paper_trading()