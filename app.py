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
    page_title="StockSignal — Intraday & Swing Scanner",
    page_icon="📈",
    layout="wide",
)

st.title("StockSignal")
st.caption("Intraday & Swing Stock Scanner | NSE 500")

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

    # Calculate R-multiple (consistent with paper_trading.py)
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
# Chart helper
# ---------------------------------------------------------------------------
def plot_stock_chart(symbol, row, scan_mode):
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots
    try:
        ticker = yf.Ticker(f"{symbol}.NS")
        mode = row.get("Mode", scan_mode) if isinstance(row, pd.Series) else scan_mode
        if mode == "Intraday" or scan_mode == "Intraday":
            history = ticker.history(period="2d", interval="5m")
            if history.empty:
                st.warning("Could not fetch chart data.")
                return
            if history.index.tz is None:
                history = history.tz_localize("UTC").tz_convert(IST)
            else:
                history = history.tz_convert(IST)
            today = datetime.now(IST).date()
            df_chart = history[history.index.date == today]
            if df_chart.empty:
                df_chart = history.tail(75)
            df_chart = df_chart.copy()
            df_chart["EMA20"] = df_chart["Close"].ewm(span=20, adjust=False).mean()
            df_chart["BB_Mid"] = df_chart["Close"].rolling(20).mean()
            df_chart["BB_Std"] = df_chart["Close"].rolling(20).std()
            df_chart["BB_Upper"] = df_chart["BB_Mid"] + 2 * df_chart["BB_Std"]
            df_chart["BB_Lower"] = df_chart["BB_Mid"] - 2 * df_chart["BB_Std"]
            price_title = f"{symbol} — Intraday 5m"
        else:
            history = ticker.history(period="1y", interval="1d")
            if history.empty:
                st.warning("Could not fetch chart data.")
                return
            if history.index.tz is None:
                history = history.tz_localize("UTC")
            else:
                history = history.tz_convert("UTC")
            df_chart = history.copy()
            df_chart["EMA20"] = df_chart["Close"].ewm(span=20, adjust=False).mean()
            df_chart["EMA50"] = df_chart["Close"].ewm(span=50, adjust=False).mean()
            df_chart["EMA200"] = df_chart["Close"].ewm(span=200, adjust=False).mean()
            price_title = f"{symbol} — Daily Swing"

        # Build the Plotly figure (keep your original charting logic here)
        fig = make_subplots(rows=2, cols=1, shared_xaxes=True,
                            vertical_spacing=0.05,
                            row_heights=[0.7, 0.3])

        fig.add_trace(
            go.Candlestick(
                x=df_chart.index,
                open=df_chart["Open"],
                high=df_chart["High"],
                low=df_chart["Low"],
                close=df_chart["Close"],
                name="Price"
            ),
            row=1, col=1
        )

        if "EMA20" in df_chart.columns:
            fig.add_trace(
                go.Scatter(x=df_chart.index, y=df_chart["EMA20"], name="EMA20", line=dict(color="orange")),
                row=1, col=1
            )

        if mode != "Intraday" and scan_mode != "Intraday":
            if "EMA50" in df_chart.columns:
                fig.add_trace(
                    go.Scatter(x=df_chart.index, y=df_chart["EMA50"], name="EMA50", line=dict(color="blue")),
                    row=1, col=1
                )
            if "EMA200" in df_chart.columns:
                fig.add_trace(
                    go.Scatter(x=df_chart.index, y=df_chart["EMA200"], name="EMA200", line=dict(color="purple")),
                    row=1, col=1
                )
        else:
            if "BB_Upper" in df_chart.columns:
                fig.add_trace(
                    go.Scatter(x=df_chart.index, y=df_chart["BB_Upper"], name="BB Upper", line=dict(color="gray", dash="dash")),
                    row=1, col=1
                )
                fig.add_trace(
                    go.Scatter(x=df_chart.index, y=df_chart["BB_Lower"], name="BB Lower", line=dict(color="gray", dash="dash")),
                    row=1, col=1
                )

        fig.add_trace(
            go.Bar(x=df_chart.index, y=df_chart["Volume"], name="Volume"),
            row=2, col=1
        )

        fig.update_layout(
            title=price_title,
            xaxis_rangeslider_visible=False,
            height=700,
            template="plotly_dark"
        )
        st.plotly_chart(fig, use_container_width=True)

    except Exception as e:
        st.error(f"Chart error: {e}")

# ---------------------------------------------------------------------------
# Controls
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
    max_open_positions = st.number_input("Max Open Positions", 1, 10, 6, 1)
    target_r = st.number_input("Target (R multiple)", 1.0, 4.0, 2.0, 0.25)
    square_off = st.time_input("Auto Square-Off Time (IST)", value=dt_time(15, 15))
    max_hold_days = None
    bt_days = st.slider("Backtest Period (Days)", 10, 40, 20)
elif scan_mode == "Swing":
    timeframe = "1d"
    min_change = st.number_input("Minimum 5-Day Momentum (%)", 0.5, 10.0, 2.0, 0.5)
    risk_per_trade = st.number_input("Risk per Trade (%)", 0.1, 2.0, 0.5, 0.1)
    max_portfolio_risk_pct = st.number_input("Max Portfolio Open Risk (%)", 0.5, 3.0, 1.0, 0.1)
    max_open_positions = st.number_input("Max Open Positions", 1, 10, 6, 1)
    target_r = st.number_input("Target (R multiple)", 1.5, 5.0, 2.5, 0.25)
    max_hold_days = st.number_input("Max Holding Period (Days)", 5, 40, 15, 1)
    square_off = None
    bt_days = st.slider("Backtest Period (Days)", 60, 250, 120)
else:  # Intraday + Swing
    timeframe = st.selectbox("Candle Timeframe (Intraday)", ["5m", "15m"], index=0)
    min_change_intraday = st.number_input("Min Change (%) — Intraday", 0.5, 5.0, 1.5, 0.1)
    min_change_swing = st.number_input("Min Momentum (%) — Swing", 0.5, 10.0, 2.0, 0.5)
    min_change = min_change_intraday
    risk_per_trade = st.number_input("Risk per Trade (%)", 0.1, 2.0, 0.5, 0.1)
    max_portfolio_risk_pct = st.number_input("Max Portfolio Open Risk (%)", 0.5, 3.0, 1.0, 0.1)
    max_open_positions = st.number_input("Max Open Positions", 1, 10, 6, 1)
    target_r = st.number_input("Target (R multiple)", 1.0, 5.0, 2.0, 0.25)
    square_off = st.time_input("Auto Square-Off Time (IST)", value=dt_time(15, 15))
    max_hold_days = st.number_input("Max Holding Period (Days)", 5, 40, 15, 1)
    bt_days = st.slider("Backtest Period (Days)", 20, 120, 60)

capital = st.number_input("Capital (₹)", 50000, 10000000, int(st.session_state.starting_capital), 50000)
st.session_state.starting_capital = float(capital)

auto_paper = st.checkbox(f"Auto Paper Trade Top {max_open_positions} on {scan_mode} Scan", value=False)

st.caption(
    f"Universe: {len(nifty500_tickers)} stocks | Mode: {scan_mode} | "
    f"Strategy: {strategy} | Timeframe: {timeframe} | Daily loss limit: 2%"
)
st.caption(
    "Signals are experimental, not investment advice. Backtests use the currently selected "
    "candidates, so results are selection-biased and do not predict future win rates. "
    "Paper entries use the displayed signal close, not a live execution price."
)

run_scan = st.button(f"Run {scan_mode} Scan + Backtest", type="primary")

# ---------------------------------------------------------------------------
# Scan + backtest
# ---------------------------------------------------------------------------
if run_scan:
    if st.session_state.trading_disabled:
        st.warning("Trading disabled for today due to the daily loss limit.")
    elif not nifty500_tickers:
        st.error("No stock universe loaded.")
    elif scan_mode in ("Intraday", "Intraday + Swing") and not is_market_open():
        st.warning("NSE market is closed. Intraday portion disabled.")
    else:
        with st.spinner(f"Scanning ({scan_mode})..."):
            dfs = []
            if scan_mode in ("Intraday", "Intraday + Swing"):
                mc = min_change_intraday if scan_mode == "Intraday + Swing" else min_change
                df_intra = scan_stocks(
                    nifty500_tickers, strategy=strategy, min_change=mc,
                    interval=timeframe, stop_pct=0.8, target_r=target_r,
                )
                if not df_intra.empty:
                    df_intra = df_intra.copy()
                    df_intra["Mode"] = "Intraday"
                    dfs.append(df_intra)
            if scan_mode in ("Swing", "Intraday + Swing"):
                mc = min_change_swing if scan_mode == "Intraday + Swing" else min_change
                df_swing = scan_swing_stocks(nifty500_tickers, strategy=strategy, min_change=mc, target_r=target_r)
                if not df_swing.empty:
                    df_swing = df_swing.copy()
                    df_swing["Mode"] = "Swing"
                    dfs.append(df_swing)
            scanned_df = pd.concat(dfs, ignore_index=True) if dfs else pd.DataFrame()
            if not scanned_df.empty:
                sort_cols = [c for c in ["Score", "Rel Volume"] if c in scanned_df.columns]
                if sort_cols:
                    scanned_df = scanned_df.sort_values(sort_cols, ascending=False)

        if scanned_df.empty:
            st.info("No stocks matched the filters, or sufficient market data was unavailable.")
            df = pd.DataFrame()
        else:
            st.subheader("Candidate Backtest Results")
            for mode in scanned_df["Mode"].unique():
                symbols = scanned_df.loc[scanned_df["Mode"] == mode, "Symbol"].head(MAX_BACKTEST_CANDIDATES).tolist()
                with st.spinner(f"Backtesting {len(symbols)} {mode.lower()} symbols..."):
                    if mode == "Swing":
                        mc = min_change_swing if scan_mode == "Intraday + Swing" else min_change
                        summary, trades, _ = backtest_swing_strategy(
                            symbols, days=bt_days, min_change=mc, target_r=target_r,
                            risk_pct=risk_per_trade, strategy=strategy, max_hold_days=max_hold_days,
                            max_open_positions=max_open_positions, max_portfolio_risk_pct=max_portfolio_risk_pct,
                        )
                    else:
                        mc = min_change_intraday if scan_mode == "Intraday + Swing" else min_change
                        summary, trades, _ = backtest_strategy(
                            symbols, days=bt_days, min_change=mc, stop_pct=0.8, target_r=target_r,
                            risk_pct=risk_per_trade, strategy=strategy, interval=timeframe, square_off=square_off,
                            max_open_positions=max_open_positions, max_portfolio_risk_pct=max_portfolio_risk_pct,
                        )
                st.write(f"{mode}: {summary}")
                if trades.empty:
                    st.warning(f"{mode} backtest returned no trades; the signals are not validated.")
                else:
                    st.dataframe(trades, width="stretch", hide_index=True)
                if mode == "Intraday" and bt_days + 15 > 59:
                    st.warning("Intraday history requests are capped at 59d; actual provider coverage may be shorter.")

            df = scanned_df.copy()
            df["Shares"] = df.apply(
                lambda r: calculate_shares(r["Entry"], r["Stop Loss"], capital, risk_per_trade), axis=1
            )
            df = df[df["Shares"] > 0]
            display_cols = ["Symbol", "Mode", "As Of", "Direction", "Entry", "Stop Loss", "Target", "Shares",
                            "Change %", "Rel Volume", "VWAP", "ATR", "Score", "Signal"]
            st.dataframe(df[[c for c in display_cols if c in df.columns]], width="stretch", hide_index=True)

            if auto_paper and not df.empty:
                existing = {p["Symbol"] for p in st.session_state.paper_positions}
                available_slots = max_open_positions - len(st.session_state.paper_positions)
                open_risk = sum(
                    abs(float(p["Entry Price"]) - float(p["Stop Price"])) * int(p["Qty"])
                    for p in st.session_state.paper_positions
                )
                risk_budget = max(0.0, capital * max_portfolio_risk_pct / 100 - open_risk)
                added = 0
                for _, row in df.iterrows():
                    if added >= available_slots:
                        break
                    if row["Symbol"] in existing:
                        continue
                    risk_per_share = abs(row["Entry"] - row["Stop Loss"])
                    qty = min(int(row["Shares"]), int(risk_budget / risk_per_share))
                    if qty <= 0:
                        continue
                    position = {
                        "Symbol": row["Symbol"], "Side": row["Direction"], "Entry Price": row["Entry"],
                        "Stop Price": row["Stop Loss"], "Target Price": row["Target"], "Qty": qty,
                        "Status": "OPEN", "Entry Time": datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S"),
                        "Strategy": strategy, "Mode": row["Mode"],
                        "Timeframe": timeframe if row["Mode"] == "Intraday" else "1d",
                    }
                    if position["Mode"] == "Intraday":
                        position["Square Off Time"] = square_off.strftime("%H:%M")
                        position["Max Hold Until"] = None
                    else:
                        position["Square Off Time"] = None
                        max_hold_until = pd.bdate_range(start=datetime.now(IST).date(), periods=int(max_hold_days)+1)[-1]
                        position["Max Hold Until"] = max_hold_until.strftime("%Y-%m-%d")
                    st.session_state.paper_positions.append(position)
                    existing.add(row["Symbol"])
                    risk_budget -= qty * risk_per_share
                    added += 1
                if added:
                    save_paper_data(st.session_state.paper_positions, st.session_state.closed_trades, st.session_state.daily_pnl)
                    st.success(f"Added {added} paper trade(s).")

# ---------------------------------------------------------------------------
# Paper Trading & Chart
# ---------------------------------------------------------------------------
st.divider()
show_paper_trading()

if st.button("Clear All Open Paper Trades"):
    st.session_state.paper_positions = []
    save_paper_data([], st.session_state.closed_trades, st.session_state.daily_pnl)
    st.success("All open paper trades cleared.")
    st.rerun()

enforce_mode_aware_paper_exits()

# Chart selector (if df exists)
if "df" in locals() and not df.empty:
    selected = st.selectbox("Select a stock to view chart", options=df["Symbol"].tolist())
    if selected:
        row = df[df["Symbol"] == selected].iloc[0]
        plot_stock_chart(selected, row, scan_mode)
