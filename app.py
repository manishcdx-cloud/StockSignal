import streamlit as st
import pandas as pd
import yfinance as yf

# Load full Nifty 500 list from your file
try:
    from nifty500 import nifty500_tickers   # preferred name
except ImportError:
    try:
        from nifty500 import NIFTY_500      # alternate common name
        nifty500_tickers = NIFTY_500
    except ImportError:
        try:
            from nifty500 import tickers
            nifty500_tickers = tickers
        except ImportError:
            st.error("Could not import ticker list from nifty500.py")
            nifty500_tickers = []

# Optional paper trading
try:
    from paper_trading import show_paper_trading
except ImportError:
    show_paper_trading = None

if "paper_positions" not in st.session_state:
    st.session_state.paper_positions = []

st.set_page_config(page_title="StockSignal", page_icon="📈", layout="wide")
st.title("StockSignal")
st.caption("High Probability Intra-day Stock Scanner | Nifty 500")

# =========================================================
# Scanner
# =========================================================
st.subheader("Trading Guru Scanner (Max 10 → Auto Top 6 Paper Trades)")

col1, col2 = st.columns(2)
with col1:
    min_change = st.number_input("Min Absolute % Change", value=1.5, step=0.1)
with col2:
    auto_paper = st.checkbox("Auto Paper Trade Top 6", value=True)

st.caption(f"Scanning **{len(nifty500_tickers)}** stocks from nifty500.py")

if st.button("Run Guru Scan", type="primary"):
    if not nifty500_tickers:
        st.error("No tickers loaded from nifty500.py")
    else:
        with st.spinner(f"Scanning {len(nifty500_tickers)} stocks..."):
            candidates = []

            for ticker in nifty500_tickers:
                try:
                    # Ensure .NS suffix
                    yf_ticker = ticker if ticker.endswith(".NS") else ticker + ".NS"

                    hist = yf.Ticker(yf_ticker).history(period="1d", interval="1m")
                    if hist.empty:
                        continue

                    open_p = float(hist["Open"].iloc[0])
                    ltp = float(hist["Close"].iloc[-1])
                    vol = int(hist["Volume"].sum())

                    if open_p <= 0:
                        continue

                    chg = ((ltp - open_p) / open_p) * 100

                    if abs(chg) >= min_change and vol > 50000:
                        candidates.append({
                            "Symbol": ticker