import streamlit as st
import pandas as pd
from datetime import datetime, time as dt_time
import pytz
import yfinance as yf

from backtester import backtest_strategy, backtest_swing_strategy
from scanner import (
    scan_stocks,
    scan_swing_stocks,
    INTRADAY_STRATEGIES,
    SWING_STRATEGIES,
    STRATEGY_TAGS,
)
from paper_trading import show_paper_trading, save_paper_data, load_paper_data

try:
    from nifty500 import NIFTY500 as nifty500_tickers
except ImportError:
    st.error("Could not load nifty500.py")
    nifty500_tickers = []

IST = pytz.timezone("Asia/Kolkata")
MAX_BACKTEST_CANDIDATES = 15

# ---------------------------------------------------------------------------
# Session state
# ---------------------------------------------------------------------------
if "paper_positions" not in st.session_state:
    st.session_state.paper_positions = []
if "closed_trades" not in st.session_state:
    st.session_state.closed_trades = []
if "starting_capital" not in st.session_state:
    st.session_state.starting_capital = 500000.0
if "daily_pnl" not in st.session_state:
    st.session_state.daily_pnl = 0.0

if not st.session_state.paper_positions and not st.session_state.closed_trades:
    positions, closed, daily_pnl = load_paper_data()
    st.session_state.paper_positions = positions
    st.session_state.closed_trades = closed
    st.session_state.daily_pnl = daily_pnl

st.set_page_config(
    page_title="StockSignal — High Win Rate Scanner",
    page_icon="📈",
    layout="wide",
)

st.title("StockSignal")
st.caption("High Win Rate Intraday Scanner | NSE 500")

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def is_market_open():
    now = datetime.now(IST)
    if now.weekday() >= 5:
        return False
    return dt_time(9, 15) <= now.time() <= dt_time(15, 30)


def get_last_price(symbol):
    try:
        ticker = yf.Ticker(f"{symbol}.NS")
        hist = ticker.history(period="1d", interval="1m")
        if hist is not None and not hist.empty:
            return float(hist["Close"].iloc[-1])
    except Exception:
        pass
    return None


# ---------------------------------------------------------------------------
# Main UI
# ---------------------------------------------------------------------------
st.subheader("High Win Rate Scanner")

scan_mode = st.radio(
    "Scan Mode",
    options=["Intraday", "Swing"],
    horizontal=True,
    key="scan_mode",
)

if scan_mode == "Intraday":
    available_strategies = INTRADAY_STRATEGIES
else:
    available_strategies = SWING_STRATEGIES if SWING_STRATEGIES else ["Swing EMA Stack + Momentum"]

strategy = st.selectbox("Select Strategy", options=available_strategies, index=0)

if scan_mode == "Intraday":
    timeframe = st.selectbox("Candle Timeframe", ["5m", "15m"], index=0)
    min_change = st.number_input("Minimum Change (%)", 0.8, 4.0, 1.5, 0.1)
    risk_per_trade = st.number_input("Risk per Trade (%)", 0.2, 1.5, 0.5, 0.1)
    max_open_positions = st.number_input("Max Open Positions", 1, 5, 3, 1)
    target_r = st.number_input("Target (R multiple)", 1.0, 2.0, 1.3, 0.1)
    square_off = st.time_input("Square-Off Time", value=dt_time(15, 15))
    bt_days = st.slider("Backtest Period (Days)", 10, 40, 20)
else:
    timeframe = "1d"
    min_change = st.number_input("Minimum Momentum (%)", 1.0, 8.0, 2.0, 0.5)
    risk_per_trade = st.number_input("Risk per Trade (%)", 0.2, 1.5, 0.5, 0.1)
    max_open_positions = st.number_input("Max Open Positions", 1, 5, 3, 1)
    target_r = st.number_input("Target (R multiple)", 1.2, 2.5, 1.5, 0.1)
    square_off = None
    bt_days = st.slider("Backtest Period (Days)", 60, 200, 100)

capital = st.number_input("Capital (₹)", 100000, 10000000, int(st.session_state.starting_capital), 100000)
st.session_state.starting_capital = float(capital)

st.caption(f"Universe: {len(nifty500_tickers)} stocks | Strategy: {strategy} | Timeframe: {timeframe}")

st.info(
    "**High Win Rate Mode** — Strict filters active:\n"
    "- Higher timeframe confirmation required\n"
    "- Relative strength vs Nifty\n"
    "- Relative Volume ≥ 1.8x\n"
    "- Strong candle body (≥ 55%)\n"
    "- Best trading hours only\n"
    "- Only top 5 signals shown\n"
    "- Default target: 1.3R + Breakeven after 0.8R"
)

run_scan = st.button("Run Scan + Backtest", type="primary")

# ---------------------------------------------------------------------------
# Run Scan
# ---------------------------------------------------------------------------
if run_scan:
    with st.spinner("Scanning for high-quality signals..."):
        if scan_mode == "Intraday":
            scanned_df = scan_stocks(
                nifty500_tickers,
                strategy=strategy,
                min_change=min_change,
                interval=timeframe,
                stop_pct=0.7,
            )
        else:
            scanned_df = scan_swing_stocks(nifty500_tickers, strategy=strategy, min_change=min_change)

    if scanned_df.empty:
        st.warning("No high-quality signals found. Filters are very strict.")
    else:
        st.subheader("Top Signals (Max 5)")
        display_cols = [c for c in ["Symbol", "Direction", "Entry", "Stop Loss", "Target", 
                                    "Score", "Rel Volume", "RSI", "ADX", "Change %", "Signal"] 
                        if c in scanned_df.columns]
        st.dataframe(scanned_df[display_cols], use_container_width=True)

        # Backtest
        st.subheader("Backtest Results")
        symbols = scanned_df["Symbol"].head(MAX_BACKTEST_CANDIDATES).tolist()

        with st.spinner(f"Backtesting {len(symbols)} symbols..."):
            if scan_mode == "Intraday":
                summary, trades, _ = backtest_strategy(
                    symbols,
                    days=bt_days,
                    min_change=min_change,
                    stop_pct=0.7,
                    target_r=target_r,
                    risk_pct=risk_per_trade,
                    strategy=strategy,
                    interval=timeframe,
                    square_off=square_off,
                    max_open_positions=max_open_positions,
                )
            else:
                summary, trades, _ = backtest_swing_strategy(
                    symbols, days=bt_days, target_r=target_r, risk_pct=risk_per_trade
                )

        if summary and summary.get("Total Trades", 0) > 0:
            cols = st.columns(5)
            cols[0].metric("Trades", summary.get("Total Trades", 0))
            cols[1].metric("Win Rate", f"{summary.get('Win Rate %', 0)}%")
            cols[2].metric("Total PnL", f"₹{summary.get('Total PnL', 0):,.0f}")
            cols[3].metric("Max DD", f"{summary.get('Max Drawdown %', 0)}%")
            cols[4].metric("Final Equity", f"₹{summary.get('Final Equity', 0):,.0f}")

            if not trades.empty:
                with st.expander("View Trades"):
                    st.dataframe(trades, use_container_width=True)
        else:
            st.info("No trades generated in the backtest period with current filters.")

# ---------------------------------------------------------------------------
# Paper Trading
# ---------------------------------------------------------------------------
st.divider()
show_paper_trading()