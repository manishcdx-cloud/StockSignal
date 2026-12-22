import streamlit as st
import pandas as pd
from datetime import datetime
import pytz

from scanner import scan_stocks
from paper_trading import show_paper_trading, save_paper_data, load_paper_data

try:
    from nifty500 import NIFTY500 as nifty500_tickers
except ImportError:
    st.error("Could not load nifty500.py")
    nifty500_tickers = []

# Session state
if "paper_positions" not in st.session_state:
    st.session_state.paper_positions = []
if "closed_trades" not in st.session_state:
    st.session_state.closed_trades = []
if "equity_curve" not in st.session_state:
    st.session_state.equity_curve = [100000.0]
if "starting_capital" not in st.session_state:
    st.session_state.starting_capital = 100000.0
if "daily_pnl" not in st.session_state:
    st.session_state.daily_pnl = 0.0
if "trading_disabled" not in st.session_state:
    st.session_state.trading_disabled = False

# Load persisted data on startup
if not st.session_state.paper_positions and not st.session_state.closed_trades:
    positions, closed, daily_pnl = load_paper_data()
    st.session_state.paper_positions = positions
    st.session_state.closed_trades = closed
    st.session_state.daily_pnl = daily_pnl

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

# Controls
st.subheader("Trading Guru Scanner")

strategy = st.selectbox(
    "Select Strategy",
    [
        "Trade Guru Confluence",
        "Momentum + VWAP",
        "ORB 15min",
        "ORB 30min + VWAP",
        "Previous Day High/Low Breakout",
        "Narrow CPR Breakout",
        "Gap & Go",
        "RSI Divergence + BB Squeeze",
        "EMA Crossover (20/50)"
    ]
)

col1, col2, col3 = st.columns(3)
with col1:
    min_change = st.number_input("Min % Change", value=1.8, step=0.1)
with col2:
    risk_per_trade = st.number_input("Risk per Trade (%)", value=1.0, step=0.1)
with col3:
    stop_loss_pct = st.number_input("Stop Loss (%)", value=0.8, step=0.1)

auto_paper = st.checkbox("Auto Paper Trade Top 6 on Scan", value=True)
st.caption(f"Universe: {len(nifty500_tickers)} stocks | Strategy: {strategy} | Daily Loss Limit: 2%")

# Scan only on button click
run_scan = st.button("Run Guru Scan", type="primary")

if run_scan and not st.session_state.trading_disabled:
    if nifty500_tickers:
        with st.spinner("Scanning..."):
            df = scan_stocks(nifty500_tickers, strategy=strategy, min_change=min_change)
            if not df.empty:
                st.success(f"Found {len(df)} high-probability setups")

                def calc_levels(row):
                    entry = row["LTP"]
                    side = row.get("Direction", "BUY")
                    if side == "BUY":
                        stop = entry * (1 - stop_loss_pct / 100)
                        risk = entry - stop
                        target = entry + risk * 2.0
                    else:
                        stop = entry * (1 + stop_loss_pct / 100)
                        risk = stop - entry
                        target = entry - risk * 2.0
                    return pd.Series({
                        "Entry": round(entry, 2),
                        "Stop Loss": round(stop, 2),
                        "Target": round(target, 2)
                    })

                levels = df.apply(calc_levels, axis=1)
                df = pd.concat([df, levels], axis=1)

                display_cols = [
                    "Symbol", "Entry", "Stop Loss", "Target",
                    "Change %", "Rel Volume", "VWAP", "Signal", "Direction"
                ]
                available_cols = [c for c in display_cols if c in df.columns]
                st.dataframe(df[available_cols], use_container_width=True, hide_index=True)

                if auto_paper:
                    capital = st.session_state.equity_curve[-1]
                    risk_amount = capital * (risk_per_trade / 100.0)
                    existing_symbols = {p["Symbol"] for p in st.session_state.paper_positions}
                    added = 0

                    for _, row in df.head(6).iterrows():
                        symbol = row["Symbol"]
                        if symbol in existing_symbols:
                            continue

                        entry = row["LTP"]
                        sl_distance = entry * (stop_loss_pct / 100.0)
                        qty = int(risk_amount / sl_distance) if sl_distance > 0 else 1
                        qty = max(qty, 1)

                        st.session_state.paper_positions.append({
                            "Symbol": symbol,
                            "Side": row["Direction"],
                            "Entry Price": entry,
                            "Qty": qty,
                            "Stop Loss %": stop_loss_pct,
                            "Target R": 2.0,
                            "Status": "OPEN",
                            "Entry Time": datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                        })
                        added += 1

                    save_paper_data(
                        st.session_state.paper_positions,
                        st.session_state.closed_trades,
                        st.session_state.daily_pnl
                    )

                    if added:
                        st.success(f"{added} new paper trades added")
                    else:
                        st.info("No new trades added (already holding these or none selected)")
            else:
                st.info("No stocks matched the filters.")
elif st.session_state.trading_disabled:
    st.warning("Trading disabled for today due to daily loss limit.")

st.divider()
if st.button("Clear All Open Paper Trades"):
    st.session_state.paper_positions = []
    save_paper_data([], st.session_state.closed_trades, st.session_state.daily_pnl)
    st.success("All open paper trades cleared.")
    st.rerun()

show_paper_trading()

st.divider()
st.subheader("Backtesting Engine")

bt_days = st.slider("Backtest Period (Days)", 10, 90, 30)
if st.button("Run Backtest"):
    with st.spinner("Running backtest (this may take 1–2 minutes)..."):
        try:
            from backtester import backtest_strategy
            summary, trades_df, equity = backtest_strategy(
                nifty500_tickers,
                days=bt_days,
                min_change=min_change,
                stop_pct=stop_loss_pct,
                target_r=2.0,
                risk_pct=risk_per_trade
            )

            if "error" in summary:
                st.error(summary["error"])
            else:
                st.success("Backtest Complete")
                col1, col2, col3, col4 = st.columns(4)
                col1.metric("Total Trades", summary["Total Trades"])
                col2.metric("Win Rate", summary["Win Rate"])
                col3.metric("Avg R", summary["Average R"])
                col4.metric("Total P&L", f"₹{summary['Total P&L']:,.0f}")

                st.subheader("Equity Curve (Backtest)")
                st.line_chart(pd.DataFrame({"Equity": equity}))

                st.subheader("Recent Trades")
                st.dataframe(trades_df.tail(30), use_container_width=True, hide_index=True)
        except Exception as e:
            st.error(f"Backtest failed: {e}")