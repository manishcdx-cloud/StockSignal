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
MIN_BACKTEST_TRADES = 3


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


if (
    not st.session_state.paper_positions
    and not st.session_state.closed_trades
):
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

    market_open = now.replace(
        hour=9,
        minute=15,
        second=0,
        microsecond=0,
    )
    market_close = now.replace(
        hour=15,
        minute=30,
        second=0,
        microsecond=0,
    )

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
    side = pos.get("Side")
    entry = float(pos.get("Entry Price"))
    qty = int(pos.get("Qty", 0))

    sign = 1 if side == "BUY" else -1
    pnl = (float(exit_price) - entry) * qty * sign

    closed = dict(pos)
    closed.update({
        "Exit Price": round(float(exit_price), 2),
        "Exit Time": datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S"),
        "Exit Reason": reason,
        "Status": "CLOSED",
        "P&L": round(pnl, 2),
        "PnL": round(pnl, 2),
        "Result": "WIN" if pnl > 0 else "LOSS",
    })

    st.session_state.closed_trades.append(closed)


def enforce_mode_aware_paper_exits():
    """
    Intraday:
        Force-close at/after configured square-off time or on a later day.

    Swing:
        Force-close after max holding date.
    """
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
            elif (
                now.date().isoformat() == entry_date
                and now.time() >= square_off_time
            ):
                should_close = True
                reason = "Intraday square-off time"

        else:
            max_until = pos.get("Max Hold Until")
            if max_until:
                try:
                    max_until_date = datetime.strptime(
                        str(max_until), "%Y-%m-%d"
                    ).date()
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

        if scan_mode == "Intraday":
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
            df_chart["EMA20"] = (
                df_chart["Close"].ewm(span=20, adjust=False).mean()
            )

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
                history = history.tz_localize("UTC").tz_convert(IST)
            else:
                history = history.tz_convert(IST)

            df_chart = history.copy()
            df_chart["EMA20"] = (
                df_chart["Close"].ewm(span=20, adjust=False).mean()
            )
            df_chart["EMA50"] = (
                df_chart["Close"].ewm(span=50, adjust=False).mean()
            )
            df_chart["EMA200"] = (
                df_chart["Close"].ewm(span=200, adjust=False).mean()
            )

            price_title = f"{symbol} — Daily Swing"

        delta = df_chart["Close"].diff()
        gain = delta.where(delta > 0, 0).rolling(14).mean()
        loss = (-delta.where(delta < 0, 0)).rolling(14).mean()
        rs = gain / loss.replace(0, float("nan"))
        df_chart["RSI"] = 100 - 100 / (1 + rs)

        exp1 = df_chart["Close"].ewm(span=12, adjust=False).mean()
        exp2 = df_chart["Close"].ewm(span=26, adjust=False).mean()
        df_chart["MACD"] = exp1 - exp2
        df_chart["MACD_Signal"] = (
            df_chart["MACD"].ewm(span=9, adjust=False).mean()
        )
        df_chart["MACD_Hist"] = (
            df_chart["MACD"] - df_chart["MACD_Signal"]
        )

        figure = make_subplots(
            rows=3,
            cols=1,
            shared_xaxes=True,
            vertical_spacing=0.04,
            row_heights=[0.55, 0.2, 0.25],
            subplot_titles=[price_title, "RSI (14)", "MACD (12,26,9)"],
        )

        figure.add_trace(
            go.Candlestick(
                x=df_chart.index,
                open=df_chart["Open"],
                high=df_chart["High"],
                low=df_chart["Low"],
                close=df_chart["Close"],
                increasing_line_color="#26a69a",
                decreasing_line_color="#ef5350",
                name="Price",
            ),
            row=1,
            col=1,
        )

        if scan_mode == "Intraday":
            figure.add_trace(
                go.Scatter(
                    x=df_chart.index,
                    y=df_chart["BB_Upper"],
                    mode="lines",
                    line={"color": "rgba(33,150,243,0.6)", "width": 1},
                    name="BB Upper",
                ),
                row=1,
                col=1,
            )
            figure.add_trace(
                go.Scatter(
                    x=df_chart.index,
                    y=df_chart["BB_Lower"],
                    mode="lines",
                    line={"color": "rgba(33,150,243,0.6)", "width": 1},
                    name="BB Lower",
                ),
                row=1,
                col=1,
            )
            figure.add_trace(
                go.Scatter(
                    x=df_chart.index,
                    y=df_chart["EMA20"],
                    mode="lines",
                    line={"color": "#ff9800", "width": 2},
                    name="EMA 20",
                ),
                row=1,
                col=1,
            )
        else:
            figure.add_trace(
                go.Scatter(
                    x=df_chart.index,
                    y=df_chart["EMA20"],
                    mode="lines",
                    line={"color": "#ff9800", "width": 2},
                    name="EMA 20",
                ),
                row=1,
                col=1,
            )
            figure.add_trace(
                go.Scatter(
                    x=df_chart.index,
                    y=df_chart["EMA50"],
                    mode="lines",
                    line={"color": "#2196f3", "width": 2},
                    name="EMA 50",
                ),
                row=1,
                col=1,
            )
            figure.add_trace(
                go.Scatter(
                    x=df_chart.index,
                    y=df_chart["EMA200"],
                    mode="lines",
                    line={"color": "#9c27b0", "width": 2},
                    name="EMA 200",
                ),
                row=1,
                col=1,
            )

        figure.add_hline(
            y=float(row["Entry"]),
            line_dash="dot",
            line_color="blue",
            annotation_text="Entry",
            row=1,
            col=1,
        )
        figure.add_hline(
            y=float(row["Stop Loss"]),
            line_dash="dash",
            line_color="red",
            annotation_text="Stop",
            row=1,
            col=1,
        )
        figure.add_hline(
            y=float(row["Target"]),
            line_dash="dash",
            line_color="green",
            annotation_text="Target",
            row=1,
            col=1,
        )

        figure.add_trace(
            go.Scatter(
                x=df_chart.index,
                y=df_chart["RSI"],
                mode="lines",
                line={"color": "#9c27b0", "width": 2},
                name="RSI",
            ),
            row=2,
            col=1,
        )
        figure.add_hline(
            y=70, line_dash="dash", line_color="red", row=2, col=1
        )
        figure.add_hline(
            y=30, line_dash="dash", line_color="green", row=2, col=1
        )

        figure.add_trace(
            go.Scatter(
                x=df_chart.index,
                y=df_chart["MACD"],
                mode="lines",
                line={"color": "#2196f3", "width": 2},
                name="MACD",
            ),
            row=3,
            col=1,
        )
        figure.add_trace(
            go.Scatter(
                x=df_chart.index,
                y=df_chart["MACD_Signal"],
                mode="lines",
                line={"color": "#ff5722", "width": 1.5},
                name="Signal",
            ),
            row=3,
            col=1,
        )

        histogram_colors = [
            "#26a69a" if value >= 0 else "#ef5350"
            for value in df_chart["MACD_Hist"].fillna(0)
        ]

        figure.add_trace(
            go.Bar(
                x=df_chart.index,
                y=df_chart["MACD_Hist"],
                marker_color=histogram_colors,
                name="Histogram",
                opacity=0.6,
            ),
            row=3,
            col=1,
        )

        figure.update_layout(
            height=950,
            template="plotly_white",
            xaxis_rangeslider_visible=False,
            legend={
                "orientation": "h",
                "yanchor": "bottom",
                "y": 1.02,
                "xanchor": "right",
                "x": 1,
            },
            showlegend=True,
        )

        figure.update_yaxes(title_text="Price", row=1, col=1)
        figure.update_yaxes(title_text="RSI", range=[0, 100], row=2, col=1)
        figure.update_yaxes(title_text="MACD", row=3, col=1)
        figure.update_xaxes(tickformat="%H:%M", row=3, col=1)

        st.plotly_chart(figure, use_container_width=True)

    except Exception as error:
        st.error(f"Chart error: {error}")


# ---------------------------------------------------------------------------
# Controls
# ---------------------------------------------------------------------------
st.subheader("Trading Guru Scanner")

scan_mode = st.radio(
    "Scan Mode",
    options=["Intraday", "Swing"],
    horizontal=True,
    key="scan_mode",
)

if scan_mode == "Intraday":
    available_strategies = INTRADAY_STRATEGIES
else:
    available_strategies = SWING_STRATEGIES

strategy = st.selectbox(
    "Select Strategy",
    options=available_strategies,
    index=0,
)

if scan_mode == "Intraday":
    timeframe = st.selectbox(
        "Candle Timeframe",
        options=["5m", "15m"],
        index=0,
    )
    min_change = st.number_input(
        "Minimum Change / Gap (%)",
        min_value=0.5,
        max_value=5.0,
        value=1.5,
        step=0.1,
    )
    risk_per_trade = st.number_input(
        "Risk per Trade (%)",
        min_value=0.1,
        max_value=2.0,
        value=0.5,
        step=0.1,
    )
    max_portfolio_risk_pct = st.number_input(
        "Max Portfolio Open Risk (%)",
        min_value=0.5,
        max_value=3.0,
        value=1.0,
        step=0.1,
    )
    max_open_positions = st.number_input(
        "Max Open Intraday Positions",
        min_value=1,
        max_value=10,
        value=6,
        step=1,
    )
    target_r = st.number_input(
        "Target (R multiple)",
        min_value=1.0,
        max_value=4.0,
        value=2.0,
        step=0.25,
    )
    square_off = st.time_input(
        "Auto Square-Off Time (IST)",
        value=dt_time(15, 15),
    )
    max_hold_days = None
    bt_days = st.slider(
        "Backtest Period (Days)",
        min_value=10,
        max_value=40,
        value=20,
    )
else:
    timeframe = st.selectbox(
        "Candle Timeframe",
        options=["1d"],
        index=0,
        disabled=True,
    )
    min_change = st.number_input(
        "Minimum 5-Day Momentum / Breakout (%)",
        min_value=0.5,
        max_value=10.0,
        value=2.0,
        step=0.5,
    )
    risk_per_trade = st.number_input(
        "Risk per Trade (%)",
        min_value=0.1,
        max_value=2.0,
        value=0.5,
        step=0.1,
    )
    max_portfolio_risk_pct = st.number_input(
        "Max Portfolio Open Risk (%)",
        min_value=0.5,
        max_value=3.0,
        value=1.0,
        step=0.1,
    )
    max_open_positions = st.number_input(
        "Max Open Swing Positions",
        min_value=1,
        max_value=10,
        value=6,
        step=1,
    )
    target_r = st.number_input(
        "Target (R multiple)",
        min_value=1.5,
        max_value=5.0,
        value=2.5,
        step=0.25,
    )
    max_hold_days = st.number_input(
        "Max Holding Period (Trading Days)",
        min_value=5,
        max_value=40,
        value=15,
        step=1,
    )
    square_off = None
    bt_days = st.slider(
        "Backtest Period (Days)",
        min_value=60,
        max_value=250,
        value=120,
    )

capital = st.number_input(
    "Capital (₹)",
    min_value=50000,
    max_value=10000000,
    value=int(st.session_state.starting_capital),
    step=50000,
)

st.session_state.starting_capital = float(capital)

if scan_mode == "Intraday":
    exit_text = f"Square-off {square_off.strftime('%H:%M')} IST"
    stop_text = "ATR + Structure (Intraday)"
else:
    exit_text = f"Max hold {max_hold_days} trading days / SL-Target"
    stop_text = "Daily ATR + Swing Structure (clamped 2%–8%)"

st.markdown(f"""
**Risk Settings ({scan_mode})**
- Minimum change: **{min_change}%**
- Risk per trade: **{risk_per_trade}%** of capital
- Maximum portfolio open risk: **{max_portfolio_risk_pct}%**
- Maximum open paper positions: **{max_open_positions}**
- Stop loss: **{stop_text}**
- Target: **{target_r}R**
- Exit: **{exit_text}**
""")

auto_paper = st.checkbox(
    f"Auto Paper Trade Top {max_open_positions} on {scan_mode} Scan",
    value=True,
)

st.caption(
    f"Universe: {len(nifty500_tickers)} stocks "
    f"| Mode: {scan_mode} "
    f"| Strategy: {strategy} "
    f"| Timeframe: {timeframe} "
    f"| Daily loss limit: 2%"
)

run_scan = st.button(
    f"Run {scan_mode} Scan + Backtest",
    type="primary",
)


# ---------------------------------------------------------------------------
# Scan + backtest
# ---------------------------------------------------------------------------
if run_scan:
    if st.session_state.trading_disabled:
        st.warning(
            "Trading disabled for today due to the daily loss limit."
        )
    elif not nifty500_tickers:
        st.error("No stock universe loaded.")
    elif scan_mode == "Intraday" and not is_market_open():
        st.warning(
            "The NSE market is outside its regular trading session "
            "(09:15–15:30 IST). Intraday scans are disabled."
        )
    else:
        with st.spinner(f"Scanning the stock universe ({scan_mode})..."):
            if scan_mode == "Intraday":
                scanned_df = scan_stocks(
                    nifty500_tickers,
                    strategy=strategy,
                    min_change=min_change,
                    interval=timeframe,
                )
            else:
                scanned_df = scan_swing_stocks(
                    nifty500_tickers,
                    strategy=strategy,
                    min_change=min_change,
                    target_r=target_r,
                )

        if scanned_df.empty:
            df = pd.DataFrame()
            st.info("No stocks matched the live scan filters.")
        else:
            candidate_symbols = (
                scanned_df["Symbol"].head(MAX_BACKTEST_CANDIDATES).tolist()
            )

            if len(scanned_df) > len(candidate_symbols):
                st.caption(
                    f"Backtesting the top {MAX_BACKTEST_CANDIDATES} "
                    "live scan matches; unbacktested symbols are excluded."
                )

            with st.spinner(
                f"Backtesting {len(candidate_symbols)} scan matches "
                f"over {bt_days} sessions..."
            ):
                if scan_mode == "Intraday":
                    backtest_summary, backtest_trades, _ = backtest_strategy(
                        candidate_symbols,
                        days=bt_days,
                        min_change=min_change,
                        stop_pct=1.2,
                        target_r=target_r,
                        risk_pct=risk_per_trade,
                        strategy=strategy,
                        max_open_positions=max_open_positions,
                        max_portfolio_risk_pct=max_portfolio_risk_pct,
                    )
                else:
                    backtest_summary, backtest_trades, _ = backtest_swing_strategy(
                        candidate_symbols,
                        days=bt_days,
                        min_change=min_change,
                        target_r=target_r,
                        risk_pct=risk_per_trade,
                        strategy=strategy,
                        max_hold_days=max_hold_days,
                        max_open_positions=max_open_positions,
                        max_portfolio_risk_pct=max_portfolio_risk_pct,
                    )

            if "error" in backtest_summary:
                df = pd.DataFrame()
                st.warning(
                    "No setups are shown because the candidate backtest "
                    f"could not validate them: {backtest_summary['error']}"
                )
            elif backtest_trades.empty:
                df = pd.DataFrame()
                st.info(
                    "The backtest generated no completed trades for the "
                    "live scan matches, so no setups are shown."
                )
            else:
                st.subheader("Candidate Backtest Results")

                backtest_columns = st.columns(3)
                backtest_columns[0].metric(
                    "Completed Trades",
                    backtest_summary["Total Trades"],
                )
                backtest_columns[1].metric(
                    "Win Rate",
                    backtest_summary["Win Rate"],
                )
                backtest_columns[2].metric(
                    "Expectancy",
                    f"₹{backtest_summary['Expectancy']:,.2f}",
                )

                backtest_metrics = (
                    backtest_trades.groupby("Symbol")
                    .agg(
                        Backtest_Trades=("Result", "size"),
                        Backtest_Win_Rate=(
                            "Result",
                            lambda outcomes: (outcomes == "WIN").mean() * 100,
                        ),
                        Backtest_Expectancy=("P&L", "mean"),
                    )
                    .reset_index()
                )

                df = scanned_df.merge(
                    backtest_metrics,
                    on="Symbol",
                    how="inner",
                )

                df = df[
                    (df["Backtest_Trades"] >= MIN_BACKTEST_TRADES)
                    & (df["Backtest_Expectancy"] > 0)
                ].copy()

                df.rename(
                    columns={
                        "Backtest_Trades": "Backtest Trades",
                        "Backtest_Win_Rate": "Backtest Win Rate %",
                        "Backtest_Expectancy": "Backtest Expectancy",
                    },
                    inplace=True,
                )

                df.sort_values(
                    by=["Backtest Expectancy", "Backtest Win Rate %"],
                    ascending=[False, False],
                    kind="stable",
                    inplace=True,
                )

                st.caption(
                    f"Setups require at least {MIN_BACKTEST_TRADES} "
                    "historical trades and positive backtest expectancy. "
                    "Past performance does not guarantee future results."
                )

                if df.empty:
                    st.info(
                        "No live scan matches passed the backtest filter "
                        f"(minimum {MIN_BACKTEST_TRADES} completed trades "
                        "and positive expectancy)."
                    )
                else:
                    st.success(
                        f"{len(df)} setups passed scanning and backtesting"
                    )

                    df["Shares"] = df.apply(
                        lambda row: calculate_shares(
                            entry=float(row["Entry"]),
                            stop_price=float(row["Stop Loss"]),
                            capital=float(capital),
                            risk_per_trade=risk_per_trade,
                        ),
                        axis=1,
                    )

                    df = df[df["Shares"] > 0].copy()

                    if df.empty:
                        st.warning(
                            "Backtested setups were found, but none had "
                            "valid position sizing."
                        )

            if not df.empty:
                if scan_mode == "Intraday":
                    display_columns = [
                        "Symbol",
                        "Direction",
                        "Entry",
                        "Stop Loss",
                        "Target",
                        "Shares",
                        "Change %",
                        "Rel Volume",
                        "VWAP",
                        "ATR",
                        "Risk Per Share",
                        "Signal",
                        "Score",
                        "Data Time",
                        "Backtest Trades",
                        "Backtest Win Rate %",
                        "Backtest Expectancy",
                    ]
                else:
                    display_columns = [
                        "Symbol",
                        "Direction",
                        "Entry",
                        "Stop Loss",
                        "Target",
                        "Shares",
                        "Change %",
                        "Rel Volume",
                        "ATR",
                        "Risk Per Share",
                        "RS vs Nifty",
                        "Signal",
                        "Score",
                        "Data Time",
                        "Backtest Trades",
                        "Backtest Win Rate %",
                        "Backtest Expectancy",
                    ]

                available_columns = [
                    column for column in display_columns if column in df.columns
                ]

                st.dataframe(
                    df[available_columns],
                    use_container_width=True,
                    hide_index=True,
                )

                st.subheader(
                    "Full Day Candlestick Chart"
                    if scan_mode == "Intraday"
                    else "Daily Swing Chart"
                )

                selected_symbol = st.selectbox(
                    "Select a stock to view chart",
                    options=df["Symbol"].tolist(),
                    index=0,
                )

                if selected_symbol:
                    with st.spinner(f"Loading chart for {selected_symbol}..."):
                        selected_row = df[
                            df["Symbol"] == selected_symbol
                        ].iloc[0]
                        plot_stock_chart(
                            selected_symbol,
                            selected_row,
                            scan_mode,
                        )

                if auto_paper:
                    existing_symbols = {
                        position["Symbol"]
                        for position in st.session_state.paper_positions
                    }

                    current_open_risk = 0.0
                    portfolio_risk_limit = (
                        capital * max_portfolio_risk_pct / 100
                    )

                    available_slots = (
                        max_open_positions
                        - len(st.session_state.paper_positions)
                    )
                    added = 0

                    for _, row in df.head(max_open_positions).iterrows():
                        if added >= available_slots:
                            break

                        symbol = row["Symbol"]

                        if symbol in existing_symbols:
                            continue

                        entry = float(row["Entry"])
                        stop = float(row["Stop Loss"])
                        shares = int(row["Shares"])

                        trade_risk = abs(entry - stop) * shares

                        if current_open_risk + trade_risk > portfolio_risk_limit:
                            continue

                        now = datetime.now(IST)

                        position = {
                            "Symbol": symbol,
                            "Side": row["Direction"],
                            "Entry Price": entry,
                            "Stop Price": stop,
                            "Target Price": float(row["Target"]),
                            "Qty": shares,
                            "Target R": float(target_r),
                            "Status": "OPEN",
                            "Entry Time": now.strftime("%Y-%m-%d %H:%M:%S"),
                            "Stop Method": row.get(
                                "Stop Method",
                                "ATR+Structure",
                            ),
                            "Strategy": strategy,
                            "Mode": scan_mode,
                            "Timeframe": timeframe,
                        }

                        if scan_mode == "Intraday":
                            position["Square Off Time"] = square_off.strftime("%H:%M")
                            position["Max Hold Until"] = None
                        else:
                            position["Square Off Time"] = None
                            max_hold_until = pd.bdate_range(
                                start=now.date(),
                                periods=int(max_hold_days) + 1,
                            )[-1]
                            position["Max Hold Until"] = max_hold_until.strftime("%Y-%m-%d")

                        st.session_state.paper_positions.append(position)
                        existing_symbols.add(symbol)
                        current_open_risk += trade_risk
                        added += 1

                    save_paper_data(
                        st.session_state.paper_positions,
                        st.session_state.closed_trades,
                        st.session_state.daily_pnl,
                    )

                    if added:
                        st.success(
                            f"{added} new {scan_mode.lower()} paper trade"
                            f"{'' if added == 1 else 's'} added"
                        )
                    else:
                        st.info(
                            "No new trades added "
                            "(no slots or already holding selected stocks)"
                        )

st.divider()

if st.button("Clear All Open Paper Trades"):
    st.session_state.paper_positions = []
    save_paper_data(
        [],
        st.session_state.closed_trades,
        st.session_state.daily_pnl,
    )
    st.success("All open paper trades cleared.")
    st.rerun()

enforce_mode_aware_paper_exits()

show_paper_trading()

st.divider()
st.subheader("Full-Universe Historical Backtest")

if st.button("Run Backtest"):
    with st.spinner(
        "Running backtest (this may take 1–3 minutes)..."
    ):
        try:
            if scan_mode == "Intraday":
                summary, trades_df, equity = backtest_strategy(
                    nifty500_tickers,
                    days=bt_days,
                    min_change=min_change,
                    stop_pct=1.2,
                    target_r=target_r,
                    risk_pct=risk_per_trade,
                    strategy=strategy,
                    max_open_positions=max_open_positions,
                    max_portfolio_risk_pct=max_portfolio_risk_pct,
                )
            else:
                summary, trades_df, equity = backtest_swing_strategy(
                    nifty500_tickers,
                    days=bt_days,
                    min_change=min_change,
                    target_r=target_r,
                    risk_pct=risk_per_trade,
                    strategy=strategy,
                    max_hold_days=max_hold_days,
                    max_open_positions=max_open_positions,
                    max_portfolio_risk_pct=max_portfolio_risk_pct,
                )

            if "error" in summary:
                st.error(summary["error"])
            else:
                st.success("Backtest Complete")

                col1, col2, col3, col4 = st.columns(4)
                col1.metric(
                    "Total Trades",
                    summary["Total Trades"],
                )
                col2.metric(
                    "Win Rate",
                    summary["Win Rate"],
                )
                col3.metric(
                    "Average R",
                    summary["Average R"],
                )
                col4.metric(
                    "Total P&L",
                    f"₹{summary['Total P&L']:,.0f}",
                )

                if "Expectancy" in summary:
                    st.metric(
                        "Expectancy",
                        f"₹{summary['Expectancy']:,.2f}",
                    )

                st.subheader("Equity Curve")
                st.line_chart(
                    pd.DataFrame({"Equity": equity})
                )

                st.subheader("Recent Trades")
                st.dataframe(
                    trades_df.tail(40),
                    use_container_width=True,
                    hide_index=True,
                )

        except Exception as error:
            st.error(f"Backtest failed: {error}")