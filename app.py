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

if not st.session_state.paper_positions and not st.session_state.closed_trades:
    positions, closed, daily_pnl = load_paper_data()
    st.session_state.paper_positions = positions
    st.session_state.closed_trades = closed
    st.session_state.daily_pnl = daily_pnl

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
        "Volume Breakout"
    ]
)

# Updated risk parameters
min_change = 1.5
risk_per_trade = 0.5

capital = st.number_input(
    "Capital (₹)",
    min_value=50000,
    max_value=10000000,
    value=500000,
    step=50000
)

st.markdown("""
**Risk Settings**  
- Min % Change: **1.5%**  
- Risk per Trade: **0.5%** of capital  
- Stop Loss: **ATR + Structure** (Best Method)
""")

auto_paper = st.checkbox("Auto Paper Trade Top 6 on Scan", value=True)
st.caption(f"Universe: {len(nifty500_tickers)} stocks | Strategy: {strategy} | Daily Loss Limit: 2%")

run_scan = st.button("Run Guru Scan", type="primary")

if run_scan and not st.session_state.trading_disabled:
    if nifty500_tickers:
        with st.spinner("Scanning..."):
            df = scan_stocks(nifty500_tickers, strategy=strategy, min_change=min_change)
            if not df.empty:
                st.success(f"Found {len(df)} high-probability setups")

                def calc_shares(row):
                    try:
                        risk_amount = capital * (risk_per_trade / 100)
                        risk_per_share = abs(row["Entry"] - row["Stop Loss"])
                        if risk_per_share <= 0:
                            return 0
                        shares = int(risk_amount / risk_per_share)
                        return max(shares, 0)
                    except Exception:
                        return 0

                df["Shares"] = df.apply(calc_shares, axis=1)

                display_cols = [
                    "Symbol", "Direction", "Entry", "Stop Loss", "Target", "Shares",
                    "Change %", "Rel Volume", "Signal", "Score"
                ]
                available_cols = [c for c in display_cols if c in df.columns]
                st.dataframe(df[available_cols], use_container_width=True, hide_index=True)

                # ==================== Full Day Chart (BB + 20 EMA + RSI + MACD) ====================
                st.subheader("Full Day Candlestick Chart")

                selected_symbol = st.selectbox(
                    "Select a stock to view full day chart",
                    options=df["Symbol"].tolist(),
                    index=0
                )

                if selected_symbol:
                    with st.spinner(f"Loading full day chart for {selected_symbol}..."):
                        try:
                            ticker = yf.Ticker(f"{selected_symbol}.NS")
                            hist = ticker.history(period="2d", interval="5m")

                            if not hist.empty:
                                ist = pytz.timezone("Asia/Kolkata")
                                hist = hist.tz_convert(ist) if hist.index.tz else hist.tz_localize("UTC").tz_convert(ist)
                                today = datetime.now(ist).date()

                                hist_today = hist[hist.index.date == today]
                                if len(hist_today) == 0:
                                    hist_today = hist.tail(75)

                                if len(hist_today) > 0:
                                    hist_today = hist_today.copy()

                                    # 20 EMA
                                    hist_today["EMA20"] = hist_today["Close"].ewm(span=20, adjust=False).mean()

                                    # Bollinger Bands (20, 2)
                                    hist_today["BB_Mid"] = hist_today["Close"].rolling(window=20).mean()
                                    hist_today["BB_Std"] = hist_today["Close"].rolling(window=20).std()
                                    hist_today["BB_Upper"] = hist_today["BB_Mid"] + (2 * hist_today["BB_Std"])
                                    hist_today["BB_Lower"] = hist_today["BB_Mid"] - (2 * hist_today["BB_Std"])

                                    # RSI (14)
                                    delta = hist_today["Close"].diff()
                                    gain = delta.where(delta > 0, 0).rolling(window=14).mean()
                                    loss = (-delta.where(delta < 0, 0)).rolling(window=14).mean()
                                    rs = gain / loss
                                    hist_today["RSI"] = 100 - (100 / (1 + rs))

                                    # MACD (12, 26, 9)
                                    exp1 = hist_today["Close"].ewm(span=12, adjust=False).mean()
                                    exp2 = hist_today["Close"].ewm(span=26, adjust=False).mean()
                                    hist_today["MACD"] = exp1 - exp2
                                    hist_today["MACD_Signal"] = hist_today["MACD"].ewm(span=9, adjust=False).mean()
                                    hist_today["MACD_Hist"] = hist_today["MACD"] - hist_today["MACD_Signal"]

                                    import plotly.graph_objects as go
                                    from plotly.subplots import make_subplots

                                    fig = make_subplots(
                                        rows=3, cols=1,
                                        shared_xaxes=True,
                                        vertical_spacing=0.04,
                                        row_heights=[0.55, 0.2, 0.25],
                                        subplot_titles=(
                                            f"{selected_symbol} - Price + BB + 20 EMA",
                                            "RSI (14)",
                                            "MACD (12,26,9)"
                                        )
                                    )

                                    # Candlestick
                                    fig.add_trace(go.Candlestick(
                                        x=hist_today.index,
                                        open=hist_today["Open"],
                                        high=hist_today["High"],
                                        low=hist_today["Low"],
                                        close=hist_today["Close"],
                                        increasing_line_color="#26a69a",
                                        decreasing_line_color="#ef5350",
                                        name="Price"
                                    ), row=1, col=1)

                                    # Bollinger Bands
                                    fig.add_trace(go.Scatter(
                                        x=hist_today.index,
                                        y=hist_today["BB_Upper"],
                                        mode="lines",
                                        line=dict(color="rgba(33,150,243,0.6)", width=1),
                                        name="BB Upper",
                                        showlegend=False
                                    ), row=1, col=1)

                                    fig.add_trace(go.Scatter(
                                        x=hist_today.index,
                                        y=hist_today["BB_Lower"],
                                        mode="lines",
                                        line=dict(color="rgba(33,150,243,0.6)", width=1),
                                        fill="tonexty",
                                        fillcolor="rgba(33,150,243,0.08)",
                                        name="BB Lower",
                                        showlegend=False
                                    ), row=1, col=1)

                                    fig.add_trace(go.Scatter(
                                        x=hist_today.index,
                                        y=hist_today["BB_Mid"],
                                        mode="lines",
                                        line=dict(color="rgba(33,150,243,0.9)", width=1, dash="dot"),
                                        name="BB Mid"
                                    ), row=1, col=1)

                                    # 20 EMA
                                    fig.add_trace(go.Scatter(
                                        x=hist_today.index,
                                        y=hist_today["EMA20"],
                                        mode="lines",
                                        line=dict(color="#ff9800", width=2),
                                        name="20 EMA"
                                    ), row=1, col=1)

                                    # Last candle highlight
                                    last = hist_today.iloc[-1]
                                    fig.add_trace(go.Scatter(
                                        x=[hist_today.index[-1]],
                                        y=[last["Close"]],
                                        mode="markers",
                                        marker=dict(size=14, color="orange", symbol="diamond"),
                                        name="Last Candle"
                                    ), row=1, col=1)

                                    # Entry / Stop / Target lines
                                    row = df[df["Symbol"] == selected_symbol].iloc[0]
                                    fig.add_hline(y=row["Entry"], line_dash="dot", line_color="blue", annotation_text="Entry", row=1, col=1)
                                    fig.add_hline(y=row["Stop Loss"], line_dash="dash", line_color="red", annotation_text="Stop", row=1, col=1)
                                    fig.add_hline(y=row["Target"], line_dash="dash", line_color="green", annotation_text="Target", row=1, col=1)

                                    # RSI
                                    fig.add_trace(go.Scatter(
                                        x=hist_today.index,
                                        y=hist_today["RSI"],
                                        mode="lines",
                                        line=dict(color="#9c27b0", width=2),
                                        name="RSI"
                                    ), row=2, col=1)
                                    fig.add_hline(y=70, line_dash="dash", line_color="red", row=2, col=1)
                                    fig.add_hline(y=30, line_dash="dash", line_color="green", row=2, col=1)
                                    fig.add_hline(y=50, line_dash="dot", line_color="gray", row=2, col=1)

                                    # MACD
                                    fig.add_trace(go.Scatter(
                                        x=hist_today.index,
                                        y=hist_today["MACD"],
                                        mode="lines",
                                        line=dict(color="#2196f3", width=2),
                                        name="MACD"
                                    ), row=3, col=1)
                                    fig.add_trace(go.Scatter(
                                        x=hist_today.index,
                                        y=hist_today["MACD_Signal"],
                                        mode="lines",
                                        line=dict(color="#ff5722", width=1.5),
                                        name="Signal"
                                    ), row=3, col=1)

                                    colors = ["#26a69a" if val >= 0 else "#ef5350" for val in hist_today["MACD_Hist"]]
                                    fig.add_trace(go.Bar(
                                        x=hist_today.index,
                                        y=hist_today["MACD_Hist"],
                                        marker_color=colors,
                                        name="Histogram",
                                        opacity=0.6
                                    ), row=3, col=1)

                                    fig.update_layout(
                                        height=950,
                                        template="plotly_white",
                                        xaxis_rangeslider_visible=False,
                                        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1),
                                        showlegend=True
                                    )

                                    fig.update_yaxes(title_text="Price", row=1, col=1)
                                    fig.update_yaxes(title_text="RSI", range=[0, 100], row=2, col=1)
                                    fig.update_yaxes(title_text="MACD", row=3, col=1)
                                    fig.update_xaxes(tickformat="%H:%M", row=3, col=1)

                                    st.plotly_chart(fig, use_container_width=True)
                                else:
                                    st.warning("No candle data available for today.")
                            else:
                                st.warning("Could not fetch data for this symbol.")
                        except Exception as e:
                            st.error(f"Chart error: {e}")

                if auto_paper:
                    existing_symbols = {p["Symbol"] for p in st.session_state.paper_positions}
                    added = 0

                    for _, row in df.head(6).iterrows():
                        symbol = row["Symbol"]
                        if symbol in existing_symbols:
                            continue

                        qty = int(row["Shares"]) if row["Shares"] > 0 else 1

                        st.session_state.paper_positions.append({
                            "Symbol": symbol,
                            "Side": row["Direction"],
                            "Entry Price": row["Entry"],
                            "Stop Price": row["Stop Loss"],
                            "Target Price": row["Target"],
                            "Qty": qty,
                            "Target R": 2.0,
                            "Status": "OPEN",
                            "Entry Time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            "Stop Method": "ATR+Structure"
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
                stop_pct=1.2,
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