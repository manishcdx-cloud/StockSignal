from backtester import STRATEGIES
import streamlit as st
import pandas as pd
from datetime import datetime
import pytz
import yfinance as yf

from scanner import scan_stocks
from paper_trading import show_paper_trading, save_paper_data, load_paper_data

try:
    from nifty500 import NIFTY500 as nifty500_tickers
except ImportError:
    st.error("Could not load nifty500.py")
    nifty500_tickers = []

IST = pytz.timezone("Asia/Kolkata")
MAX_BACKTEST_CANDIDATES = 30
MIN_BACKTEST_TRADES = 3

# Session state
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
    page_title="StockSignal",
    page_icon="📈",
    layout="wide",
)
st.title("StockSignal")
st.caption("Intraday Stock Scanner | NSE 500")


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
        "EMA Crossover (20/50)",
        "Supertrend",
        "MACD Crossover",
        "Volume Breakout",
    ],
)

min_change = 1.5
risk_per_trade = 0.5
max_portfolio_risk_pct = 1.0
max_open_positions = 6

capital = st.number_input(
    "Capital (₹)",
    min_value=50000,
    max_value=10000000,
    value=int(st.session_state.starting_capital),
    step=50000,
)

st.session_state.starting_capital = float(capital)

st.markdown("""
**Risk Settings**
- Minimum change: **1.5%**
- Risk per trade: **0.5%** of capital
- Maximum portfolio open risk: **1%**
- Maximum open paper positions: **6**
- Stop loss: **ATR + Structure**
""")

auto_paper = st.checkbox(
    "Auto Paper Trade Top 6 on Scan",
    value=True,
)

st.caption(
    f"Universe: {len(nifty500_tickers)} stocks "
    f"| Strategy: {strategy} "
    f"| Daily loss limit: 2%"
)

bt_days = st.slider(
    "Backtest Period (Days)",
    10,
    60,
    20,
)

run_scan = st.button(
    "Run Scan + Backtest",
    type="primary",
)

if run_scan:
    if st.session_state.trading_disabled:
        st.warning(
            "Trading disabled for today due to the daily loss limit."
        )
    elif not nifty500_tickers:
        st.error("No stock universe loaded.")
    elif not is_market_open():
        st.warning(
            "The NSE market is outside its regular trading session "
            "(09:15–15:30 IST)."
        )
    else:
        with st.spinner("Scanning the stock universe..."):
            scanned_df = scan_stocks(
                nifty500_tickers,
                strategy=strategy,
                min_change=min_change,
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
                    "live scan matches; "
                    "unbacktested symbols are excluded from results."
                )

            with st.spinner(
                f"Backtesting {len(candidate_symbols)} scan matches "
                f"over {bt_days} sessions..."
            ):
                from backtester import backtest_strategy

                backtest_summary, backtest_trades, _ = backtest_strategy(
                    candidate_symbols,
                    days=bt_days,
                    min_change=min_change,
                    stop_pct=1.2,
                    target_r=2.0,
                    risk_pct=risk_per_trade,
                    strategy=strategy,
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
                    "historical trades and "
                    "positive backtest expectancy. Past performance does "
                    "not guarantee future results."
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
                available_columns = [
                    column
                    for column in display_columns
                    if column in df.columns
                ]

                st.dataframe(
                    df[available_columns],
                    use_container_width=True,
                    hide_index=True,
                )

                st.subheader("Full Day Candlestick Chart")

                selected_symbol = st.selectbox(
                    "Select a stock to view full day chart",
                    options=df["Symbol"].tolist(),
                    index=0,
                )

                if selected_symbol:
                    with st.spinner(
                        f"Loading chart for {selected_symbol}..."
                    ):
                        try:
                            ticker = yf.Ticker(
                                f"{selected_symbol}.NS"
                            )
                            history = ticker.history(
                                period="2d",
                                interval="5m",
                            )

                            if history.empty:
                                st.warning(
                                    "Could not fetch chart data."
                                )
                            else:
                                if history.index.tz is None:
                                    history = history.tz_localize(
                                        "UTC"
                                    ).tz_convert(IST)
                                else:
                                    history = history.tz_convert(IST)

                                today = datetime.now(IST).date()
                                history_today = history[
                                    history.index.date == today
                                ]

                                if history_today.empty:
                                    history_today = history.tail(75)

                                if not history_today.empty:
                                    history_today = history_today.copy()

                                    history_today["EMA20"] = (
                                        history_today["Close"]
                                        .ewm(span=20, adjust=False)
                                        .mean()
                                    )

                                    history_today["BB_Mid"] = (
                                        history_today["Close"]
                                        .rolling(20)
                                        .mean()
                                    )
                                    history_today["BB_Std"] = (
                                        history_today["Close"]
                                        .rolling(20)
                                        .std()
                                    )
                                    history_today["BB_Upper"] = (
                                        history_today["BB_Mid"]
                                        + 2
                                        * history_today["BB_Std"]
                                    )
                                    history_today["BB_Lower"] = (
                                        history_today["BB_Mid"]
                                        - 2
                                        * history_today["BB_Std"]
                                    )

                                    delta = history_today[
                                        "Close"
                                    ].diff()
                                    gain = delta.where(
                                        delta > 0,
                                        0,
                                    ).rolling(14).mean()
                                    loss = (
                                        -delta.where(delta < 0, 0)
                                    ).rolling(14).mean()
                                    rs = gain / loss
                                    history_today["RSI"] = (
                                        100
                                        - 100 / (1 + rs)
                                    )

                                    exp1 = history_today[
                                        "Close"
                                    ].ewm(span=12, adjust=False).mean()
                                    exp2 = history_today[
                                        "Close"
                                    ].ewm(span=26, adjust=False).mean()
                                    history_today["MACD"] = exp1 - exp2
                                    history_today["MACD_Signal"] = (
                                        history_today["MACD"]
                                        .ewm(span=9, adjust=False)
                                        .mean()
                                    )
                                    history_today["MACD_Hist"] = (
                                        history_today["MACD"]
                                        - history_today["MACD_Signal"]
                                    )

                                    import plotly.graph_objects as go
                                    from plotly.subplots import (
                                        make_subplots,
                                    )

                                    figure = make_subplots(
                                        rows=3,
                                        cols=1,
                                        shared_xaxes=True,
                                        vertical_spacing=0.04,
                                        row_heights=[0.55, 0.2, 0.25],
                                        subplot_titles=[
                                            f"{selected_symbol} - Price",
                                            "RSI (14)",
                                            "MACD (12,26,9)",
                                        ],
                                    )

                                    figure.add_trace(
                                        go.Candlestick(
                                            x=history_today.index,
                                            open=history_today["Open"],
                                            high=history_today["High"],
                                            low=history_today["Low"],
                                            close=history_today["Close"],
                                            increasing_line_color="#26a69a",
                                            decreasing_line_color="#ef5350",
                                            name="Price",
                                        ),
                                        row=1,
                                        col=1,
                                    )

                                    figure.add_trace(
                                        go.Scatter(
                                            x=history_today.index,
                                            y=history_today["BB_Upper"],
                                            mode="lines",
                                            line={
                                                "color": "rgba(33,150,243,0.6)",
                                                "width": 1,
                                            },
                                            name="BB Upper",
                                        ),
                                        row=1,
                                        col=1,
                                    )

                                    figure.add_trace(
                                        go.Scatter(
                                            x=history_today.index,
                                            y=history_today["BB_Lower"],
                                            mode="lines",
                                            line={
                                                "color": "rgba(33,150,243,0.6)",
                                                "width": 1,
                                            },
                                            name="BB Lower",
                                        ),
                                        row=1,
                                        col=1,
                                    )

                                    figure.add_trace(
                                        go.Scatter(
                                            x=history_today.index,
                                            y=history_today["EMA20"],
                                            mode="lines",
                                            line={
                                                "color": "#ff9800",
                                                "width": 2,
                                            },
                                            name="EMA 20",
                                        ),
                                        row=1,
                                        col=1,
                                    )

                                    selected_row = df[
                                        df["Symbol"] == selected_symbol
                                    ].iloc[0]

                                    figure.add_hline(
                                        y=selected_row["Entry"],
                                        line_dash="dot",
                                        line_color="blue",
                                        annotation_text="Entry",
                                        row=1,
                                        col=1,
                                    )
                                    figure.add_hline(
                                        y=selected_row["Stop Loss"],
                                        line_dash="dash",
                                        line_color="red",
                                        annotation_text="Stop",
                                        row=1,
                                        col=1,
                                    )
                                    figure.add_hline(
                                        y=selected_row["Target"],
                                        line_dash="dash",
                                        line_color="green",
                                        annotation_text="Target",
                                        row=1,
                                        col=1,
                                    )

                                    figure.add_trace(
                                        go.Scatter(
                                            x=history_today.index,
                                            y=history_today["RSI"],
                                            mode="lines",
                                            line={
                                                "color": "#9c27b0",
                                                "width": 2,
                                            },
                                            name="RSI",
                                        ),
                                        row=2,
                                        col=1,
                                    )

                                    figure.add_hline(
                                        y=70,
                                        line_dash="dash",
                                        line_color="red",
                                        row=2,
                                        col=1,
                                    )
                                    figure.add_hline(
                                        y=30,
                                        line_dash="dash",
                                        line_color="green",
                                        row=2,
                                        col=1,
                                    )

                                    figure.add_trace(
                                        go.Scatter(
                                            x=history_today.index,
                                            y=history_today["MACD"],
                                            mode="lines",
                                            line={
                                                "color": "#2196f3",
                                                "width": 2,
                                            },
                                            name="MACD",
                                        ),
                                        row=3,
                                        col=1,
                                    )
                                    figure.add_trace(
                                        go.Scatter(
                                            x=history_today.index,
                                            y=history_today["MACD_Signal"],
                                            mode="lines",
                                            line={
                                                "color": "#ff5722",
                                                "width": 1.5,
                                            },
                                            name="Signal",
                                        ),
                                        row=3,
                                        col=1,
                                    )

                                    histogram_colors = [
                                        "#26a69a"
                                        if value >= 0
                                        else "#ef5350"
                                        for value in history_today[
                                            "MACD_Hist"
                                        ]
                                    ]

                                    figure.add_trace(
                                        go.Bar(
                                            x=history_today.index,
                                            y=history_today["MACD_Hist"],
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
                                    figure.update_yaxes(
                                        title_text="Price",
                                        row=1,
                                        col=1,
                                    )
                                    figure.update_yaxes(
                                        title_text="RSI",
                                        range=[0, 100],
                                        row=2,
                                        col=1,
                                    )
                                    figure.update_yaxes(
                                        title_text="MACD",
                                        row=3,
                                        col=1,
                                    )
                                    figure.update_xaxes(
                                        tickformat="%H:%M",
                                        row=3,
                                        col=1,
                                    )

                                    st.plotly_chart(
                                        figure,
                                        use_container_width=True,
                                    )
                        except Exception as error:
                            st.error(f"Chart error: {error}")

                if auto_paper:
                    existing_symbols = {
                        position["Symbol"]
                        for position in
                        st.session_state.paper_positions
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

                    for _, row in df.head(6).iterrows():
                        if added >= available_slots:
                            break

                        symbol = row["Symbol"]

                        if symbol in existing_symbols:
                            continue

                        entry = float(row["Entry"])
                        stop = float(row["Stop Loss"])
                        shares = int(row["Shares"])

                        trade_risk = (
                            abs(entry - stop) * shares
                        )

                        if (
                            current_open_risk + trade_risk
                            > portfolio_risk_limit
                        ):
                            continue

                        st.session_state.paper_positions.append({
                            "Symbol": symbol,
                            "Side": row["Direction"],
                            "Entry Price": entry,
                            "Stop Price": stop,
                            "Target Price": float(row["Target"]),
                            "Qty": shares,
                            "Target R": 2.0,
                            "Status": "OPEN",
                            "Entry Time": datetime.now(
                                IST
                            ).strftime("%Y-%m-%d %H:%M:%S"),
                            "Stop Method": "ATR+Structure",
                            "Strategy": strategy,
                        })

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
                            f"{added} new paper trade"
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

show_paper_trading()

st.divider()
st.subheader("Full-Universe Historical Backtest")

if st.button("Run Backtest"):
    with st.spinner(
        "Running backtest (this may take 1–3 minutes)..."
    ):
        try:
            from backtester import backtest_strategy

            summary, trades_df, equity = backtest_strategy(
                nifty500_tickers,
                days=bt_days,
                min_change=min_change,
                stop_pct=1.2,
                target_r=2.0,
                risk_pct=risk_per_trade,
                strategy=strategy,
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