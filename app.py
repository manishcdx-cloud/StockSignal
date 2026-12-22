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
if "show_all_strategies" not in st.session_state:
    st.session_state.show_all_strategies = False

st.set_page_config(page_title="StockSignal", page_icon="StockSignal", layout="wide")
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

if st_autorefresh and is_market_open():
    st_autorefresh(interval=45000, key="auto_refresh")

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

auto_paper = st.checkbox("Auto Paper Trade Top 6", value=True)
st.caption(f"Universe: {len(nifty500_tickers)} stocks | Strategy: {strategy} | Daily Loss Limit: 2%")

# Run Scan
run_scan = st.button("Run Guru Scan", type="primary")
if (run_scan or (st_autorefresh and is_market_open())) and not st.session_state.trading_disabled:
    if nifty500_tickers:
        with st.spinner("Scanning..."):
            df = scan_stocks(nifty500_tickers, strategy=strategy, min_change=min_change)
            if not df.empty:
                st.success(f"Found {len(df)} high-probability setups")
                display_cols = ["Symbol", "LTP", "Change %", "Rel Volume", "VWAP", "Signal", "Direction"]
                available_cols = [c for c in display_cols if c in df.columns]
                st.dataframe(df[available_cols], use_container_width=True, hide_index=True)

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
                            "Stop Loss %": stop_loss_pct,
                            "Target R": 2.0,
                            "Status": "OPEN"
                        })
                    st.success("Top 6 risk-managed paper trades added")
            else:
                st.info("No stocks matched the filters.")

            # ==================== MULTI-STRATEGY TOP-2 ====================
            ALL_STRATEGIES = [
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

            col_toggle, _ = st.columns([1, 4])
            with col_toggle:
                if st.button("Show / Hide Top 2 per Strategy", key="toggle_multi"):
                    st.session_state.show_all_strategies = not st.session_state.show_all_strategies

            if st.session_state.show_all_strategies:
                st.subheader("Top 2 Stocks per Strategy")
                st.caption("Independent of the dropdown selection above.")

                multi_results = {}
                progress = st.progress(0)

                for idx, strat in enumerate(ALL_STRATEGIES):
                    df_strat = scan_stocks(
                        nifty500_tickers,
                        strategy=strat,
                        min_change=min_change
                    )
                    if not df_strat.empty:
                        multi_results[strat] = df_strat.head(2)
                    else:
                        multi_results[strat] = pd.DataFrame()

                    progress.progress((idx + 1) / len(ALL_STRATEGIES))

                progress.empty()

                for strat, df_top in multi_results.items():
                    with st.expander(f"**{strat}**  ({len(df_top)} matches)", expanded=False):
                        if df_top.empty:
                            st.info("No stocks matched.")
                        else:
                            display_cols = ["Symbol", "LTP", "Change %", "Rel Volume", "VWAP", "Signal", "Direction"]
                            available = [c for c in display_cols if c in df_top.columns]
                            st.dataframe(df_top[available], use_container_width=True, hide_index=True)
            # ================================================================

elif st.session_state.trading_disabled:
    st.warning("Trading disabled for today due to daily loss limit.")

# Paper Trading
st.divider()
show_paper_trading()

# Backtesting Engine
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
                col4.metric("Total P&L", f"Rs{summary['Total P&L']:,.0f}")

                st.subheader("Equity Curve (Backtest)")
                st.line_chart(pd.DataFrame({"Equity": equity}))

                st.subheader("Recent Trades")
                st.dataframe(trades_df.tail(30), use_container_width=True, hide_index=True)
        except Exception as e:
            st.error(f"Backtest failed: {e}")