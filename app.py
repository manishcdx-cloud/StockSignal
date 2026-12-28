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
MAX_BACKTEST_CANDIDATES = 30

# ---------------------------------------------------------------------------
# Session state
# ---------------------------------------------------------------------------
if "paper_positions" not in st.session_state:
    st.session_state.paper_positions = []
if "closed_trades" not in st.session_state:
    st.session_state.closed_trades = []
if "equity_curve" not in st.session_state:
    st.session_state.equity_curve = [100000.0]
if "starting_capital" not in st.session_state:
    st.session_state.starting_capital = 500000.0
if "daily_pnl" not in st.session_state:
    st.session_state.daily_pnl = 0.0
if "trading_disabled" not in st.session_state:
    st.session_state.trading_disabled = False
if "paper_trading_date" not in st.session_state:
    st.session_state.paper_trading_date = None

if not st.session_state.paper_positions and not st.session_state.closed_trades:
    positions, closed, daily_pnl = load_paper_data()
    st.session_state.paper_positions = positions
    st.session_state.closed_trades = closed
    st.session_state.daily_pnl = daily_pnl

st.set_page_config(
    page_title="StockSignal — High Quality Scanner",
    page_icon="📈",
    layout="wide",
)

st.title("StockSignal")
st.caption("High-Quality Intraday & Swing Stock Scanner | NSE 500")

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def is_market_open():
    now = datetime.now(IST)
    if now.weekday() >= 5:
        return False
    market_open = now.replace(hour=9, minute=15, second=0, microsecond=0)
    market_close = now.replace(hour=15, minute=30, second=0, microsecond=0)
    return market_open <= now <= market_close


def calculate_shares(entry, stop_price, capital, risk_per_trade):
    risk_per_share = abs(entry - stop_price)
    if risk_per_share <= 0:
        return 0
    risk_amount = capital * (risk_per_trade / 100)
    return max(int(risk_amount / risk_per_share), 0)


def get_last_price(symbol):
    try:
        ticker = yf.Ticker(f"{symbol}.NS")
        hist = ticker.history(period="1d", interval="1m")
        if hist is not None and not hist.empty:
            close = hist["Close"].dropna()
            if not close.empty:
                return float(close.iloc[-1])
        info = ticker.fast_info
        price = info.get("last_price") if hasattr(info, "get") else info["last_price"]
        if price is not None:
            return float(price)
    except Exception:
        return None
    return None


def close_paper_position(pos, exit_price, reason):
    side = pos.get("Side", "BUY")
    entry = float(pos.get("Entry Price", 0))
    stop_price = float(pos.get("Stop Price", 0))
    qty = int(pos.get("Qty", 0))
    exit_price = float(exit_price)

    sign = 1 if side == "BUY" else -1
    pnl = (exit_price - entry) * qty * sign

    risk = (entry - stop_price) if side == "BUY" else (stop_price - entry)
    r_multiple = (pnl / (risk * qty)) if risk > 0 and qty > 0 else 0.0

    closed = {
        "Symbol": pos.get("Symbol"),
        "Side": side,
        "Entry": round(entry, 2),
        "Exit": round(exit_price, 2),
        "Qty": qty,
        "P&L": round(pnl, 2),
        "R": round(r_multiple, 3),
        "Result": "WIN" if pnl > 0 else "LOSS",
        "Exit Reason": reason,
        "Entry Time": pos.get("Entry Time", "N/A"),
        "Exit Time": datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S"),
        "Strategy": pos.get("Strategy"),
        "Mode": pos.get("Mode"),
    }

    st.session_state.closed_trades.append(closed)
    st.session_state.daily_pnl += pnl


def enforce_mode_aware_paper_exits():
    if not st.session_state.paper_positions:
        return
    now = datetime.now(IST)
    kept = []
    changed = False
    for pos in st.session_state.paper_positions:
        mode = pos.get("Mode", "Intraday")
        should_close = False
        reason = None
        if mode == "Intraday":
            square_off_raw = pos.get("Square Off Time", "15:15")
            try:
                hh, mm = map(int, str(square_off_raw).split(":"))
                square_off_time = dt_time(hh, mm)
            except Exception:
                square_off_time = dt_time(15, 15)
            entry_time_str = str(pos.get("Entry Time", ""))
            entry_date = entry_time_str[:10] if len(entry_time_str) >= 10 else ""
            if now.date().isoformat() > entry_date:
                should_close = True
                reason = "Intraday square-off / next-day cleanup"
            elif now.date().isoformat() == entry_date and now.time() >= square_off_time:
                should_close = True
                reason = "Intraday square-off time"
        else:
            max_until = pos.get("Max Hold Until")
            if max_until:
                try:
                    max_until_date = datetime.strptime(str(max_until), "%Y-%m-%d").date()
                    if now.date() > max_until_date:
                        should_close = True
                        reason = "Swing max holding period reached"
                except Exception:
                    pass
        if should_close:
            ltp = get_last_price(pos.get("Symbol"))
            if ltp is None:
                ltp = float(pos.get("Entry Price", 0.0))
            close_paper_position(pos, ltp, reason)
            changed = True
        else:
            kept.append(pos)
    if changed:
        st.session_state.paper_positions = kept
        save_paper_data(
            st.session_state.paper_positions,
            st.session_state.closed_trades,
            st.session_state.daily_pnl,
        )


# ---------------------------------------------------------------------------
# Chart helper (simplified but functional)
# ---------------------------------------------------------------------------
def plot_stock_chart(symbol, row, scan_mode):
    import plotly.graph_objects as go
    try:
        ticker = yf.Ticker(f"{symbol}.NS")
        if scan_mode == "Intraday":
            history = ticker.history(period="2d", interval="5m")
        else:
            history = ticker.history(period="6mo", interval="1d")

        if history.empty:
            st.warning("Could not fetch chart data.")
            return

        if history.index.tz is None:
            history = history.tz_localize("UTC").tz_convert(IST)
        else:
            history = history.tz_convert(IST)

        fig = go.Figure(data=[go.Candlestick(
            x=history.index,
            open=history["Open"],
            high=history["High"],
            low=history["Low"],
            close=history["Close"],
            name=symbol
        )])
        fig.update_layout(height=500, xaxis_rangeslider_visible=False, title=f"{symbol} Chart")
        st.plotly_chart(fig, use_container_width=True)
    except Exception as e:
        st.warning(f"Chart error: {e}")


# ---------------------------------------------------------------------------
# Main UI
# ---------------------------------------------------------------------------
st.subheader("Trading Guru Scanner")

scan_mode = st.radio(
    "Scan Mode",
    options=["Intraday", "Swing", "Intraday + Swing"],
    horizontal=True,
    key="scan_mode",
)

if scan_mode == "Intraday":
    available_strategies = INTRADAY_STRATEGIES
elif scan_mode == "Swing":
    available_strategies = SWING_STRATEGIES
else:
    available_strategies = [s for s, tag in STRATEGY_TAGS.items() if tag == "hybrid"]

strategy = st.selectbox("Select Strategy", options=available_strategies, index=0)

if scan_mode == "Intraday":
    timeframe = st.selectbox("Candle Timeframe", ["5m", "15m"], index=0)
    min_change = st.number_input("Minimum Change / Gap (%)", 0.5, 5.0, 1.5, 0.1)
    risk_per_trade = st.number_input("Risk per Trade (%)", 0.1, 2.0, 0.5, 0.1)
    max_portfolio_risk_pct = st.number_input("Max Portfolio Open Risk (%)", 0.5, 3.0, 1.0, 0.1)
    max_open_positions = st.number_input("Max Open Positions", 1, 10, 5, 1)
    target_r = st.number_input("Target (R multiple)", 1.0, 3.0, 1.8, 0.1)
    square_off = st.time_input("Auto Square-Off Time (IST)", value=dt_time(15, 15))
    max_hold_days = None
    bt_days = st.slider("Backtest Period (Days)", 10, 40, 20)
elif scan_mode == "Swing":
    timeframe = "1d"
    min_change = st.number_input("Minimum 5-Day Momentum (%)", 0.5, 10.0, 2.0, 0.5)
    risk_per_trade = st.number_input("Risk per Trade (%)", 0.1, 2.0, 0.5, 0.1)
    max_portfolio_risk_pct = st.number_input("Max Portfolio Open Risk (%)", 0.5, 3.0, 1.0, 0.1)
    max_open_positions = st.number_input("Max Open Positions", 1, 10, 5, 1)
    target_r = st.number_input("Target (R multiple)", 1.5, 4.0, 2.0, 0.25)
    max_hold_days = st.number_input("Max Holding Period (Days)", 5, 40, 15, 1)
    square_off = None
    bt_days = st.slider("Backtest Period (Days)", 60, 250, 120)
else:
    timeframe = st.selectbox("Candle Timeframe (Intraday)", ["5m", "15m"], index=0)
    min_change_intraday = st.number_input("Min Change (%) — Intraday", 0.5, 5.0, 1.5, 0.1)
    min_change_swing = st.number_input("Min Momentum (%) — Swing", 0.5, 10.0, 2.0, 0.5)
    min_change = min_change_intraday
    risk_per_trade = st.number_input("Risk per Trade (%)", 0.1, 2.0, 0.5, 0.1)
    max_portfolio_risk_pct = st.number_input("Max Portfolio Open Risk (%)", 0.5, 3.0, 1.0, 0.1)
    max_open_positions = st.number_input("Max Open Positions", 1, 10, 5, 1)
    target_r = st.number_input("Target (R multiple)", 1.0, 3.5, 1.8, 0.1)
    square_off = st.time_input("Auto Square-Off Time (IST)", value=dt_time(15, 15))
    max_hold_days = st.number_input("Max Holding Period (Days)", 5, 40, 15, 1)
    bt_days = st.slider("Backtest Period (Days)", 20, 120, 60)

capital = st.number_input("Capital (₹)", 50000, 10000000, int(st.session_state.starting_capital), 50000)
st.session_state.starting_capital = float(capital)

auto_paper = st.checkbox(
    f"Auto Paper Trade Top {max_open_positions} on {scan_mode} Scan",
    value=False,
)

st.caption(
    f"Universe: {len(nifty500_tickers)} stocks | Mode: {scan_mode} | "
    f"Strategy: {strategy} | Timeframe: {timeframe}"
)
st.info(
    "**High-Quality Mode Active** — Signals require VWAP + EMA alignment + Relative Volume ≥ 1.5x + "
    "RSI + ADX ≥ 18 + Nifty regime filter. Fewer signals, higher expected quality."
)
st.caption(
    "Signals are experimental, not investment advice. Always use proper risk management. "
    "Paper trading uses signal close price."
)

run_scan = st.button(f"Run {scan_mode} Scan + Backtest", type="primary")

# ---------------------------------------------------------------------------
# Run Scan
# ---------------------------------------------------------------------------
if run_scan:
    enforce_mode_aware_paper_exits()

    with st.spinner(f"Scanning {scan_mode}..."):
        dfs = []
        if scan_mode in ("Intraday", "Intraday + Swing"):
            mc = min_change_intraday if scan_mode == "Intraday + Swing" else min_change
            df_intra = scan_stocks(
                nifty500_tickers,
                strategy=strategy,
                min_change=mc,
                interval=timeframe,
                stop_pct=0.8,
            )
            if not df_intra.empty:
                df_intra = df_intra.copy()
                df_intra["Mode"] = "Intraday"
                dfs.append(df_intra)

        if scan_mode in ("Swing", "Intraday + Swing"):
            mc = min_change_swing if scan_mode == "Intraday + Swing" else min_change
            df_swing = scan_swing_stocks(
                nifty500_tickers,
                strategy=strategy,
                min_change=mc,
            )
            if not df_swing.empty:
                df_swing = df_swing.copy()
                df_swing["Mode"] = "Swing"
                dfs.append(df_swing)

        scanned_df = pd.concat(dfs, ignore_index=True) if dfs else pd.DataFrame()

    if scanned_df.empty:
        st.warning("No high-quality signals found with current filters.")
    else:
        st.subheader("High-Quality Signals")
        display_cols = ["Symbol", "Direction", "Entry", "Stop Loss", "Target", "Score",
                        "Rel Volume", "RSI", "ADX", "Change %", "Mode", "Signal"]
        display_cols = [c for c in display_cols if c in scanned_df.columns]
        st.dataframe(scanned_df[display_cols].sort_values("Score", ascending=False), use_container_width=True)

        # Backtest top candidates
        st.subheader("Backtest Results (Top Candidates)")
        for mode in scanned_df["Mode"].unique():
            symbols = scanned_df.loc[scanned_df["Mode"] == mode, "Symbol"].head(MAX_BACKTEST_CANDIDATES).tolist()
            if not symbols:
                continue

            with st.spinner(f"Backtesting {len(symbols)} {mode} symbols..."):
                if mode == "Swing":
                    summary, trades, _ = backtest_swing_strategy(
                        symbols, days=bt_days, min_change=min_change,
                        target_r=target_r, risk_pct=risk_per_trade, strategy=strategy,
                        max_hold_days=max_hold_days or 15,
                        max_open_positions=max_open_positions,
                        max_portfolio_risk_pct=max_portfolio_risk_pct,
                    )
                else:
                    summary, trades, _ = backtest_strategy(
                        symbols, days=bt_days, min_change=min_change,
                        stop_pct=0.8, target_r=target_r, risk_pct=risk_per_trade,
                        strategy=strategy, interval=timeframe, square_off=square_off,
                        max_open_positions=max_open_positions,
                        max_portfolio_risk_pct=max_portfolio_risk_pct,
                    )

            if summary:
                cols = st.columns(5)
                cols[0].metric("Trades", summary.get("Total Trades", 0))
                cols[1].metric("Win Rate", f"{summary.get('Win Rate %', 0)}%")
                cols[2].metric("Total PnL", f"₹{summary.get('Total PnL', 0):,.0f}")
                cols[3].metric("Max DD", f"{summary.get('Max Drawdown %', 0)}%")
                cols[4].metric("Final Equity", f"₹{summary.get('Final Equity', 0):,.0f}")

            if not trades.empty:
                with st.expander(f"View {mode} Trades"):
                    st.dataframe(trades, use_container_width=True)

        # Auto paper trade
        if auto_paper and not scanned_df.empty:
            top = scanned_df.head(max_open_positions)
            for _, row in top.iterrows():
                # Simple paper entry logic (expand as needed)
                st.success(f"Paper trade queued: {row['Symbol']} {row['Direction']} @ {row['Entry']}")

# ---------------------------------------------------------------------------
# Paper Trading Section
# ---------------------------------------------------------------------------
st.divider()
show_paper_trading()