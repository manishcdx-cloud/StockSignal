import streamlit as st
import pandas as pd
import yfinance as yf

# Load Nifty 500 list
try:
    from nifty500 import nifty500_tickers
except ImportError:
    try:
        from nifty500 import NIFTY_500
        nifty500_tickers = NIFTY_500
    except ImportError:
        try:
            from nifty500 import tickers
            nifty500_tickers = tickers
        except ImportError:
            st.error("Could not import ticker list from nifty500.py")
            nifty500_tickers = []

try:
    from paper_trading import show_paper_trading
except ImportError:
    show_paper_trading = None

if "paper_positions" not in st.session_state:
    st.session_state.paper_positions = []

st.set_page_config(page_title="StockSignal", page_icon="📈", layout="wide")
st.title("StockSignal")
st.caption("High Probability Intra-day Stock Scanner | Nifty 500")

st.subheader("Trading Guru Scanner (Max 10 → Auto Top 6 Paper Trades)")

col1, col2 = st.columns(2)
with col1:
    min_change = st.number_input("Min Absolute % Change", value=1.5, step=0.1)
with col2:
    auto_paper = st.checkbox("Auto Paper Trade Top 6", value=True)

st.caption(f"Scanning {len(nifty500_tickers)} stocks from nifty500.py")

if st.button("Run Guru Scan", type="primary"):
    if not nifty500_tickers:
        st.error("No tickers loaded from nifty500.py")
    else:
        with st.spinner(f"Scanning {len(nifty500_tickers)} stocks..."):
            candidates = []

            for ticker in nifty500_tickers:
                try:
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
                            "Symbol": ticker.replace(".NS", ""),
                            "LTP": round(ltp, 2),
                            "Change %": round(chg, 2),
                            "Volume": vol,
                            "Direction": "BUY" if chg > 0 else "SELL",
                            "Score": abs(chg) * (vol / 1000000)
                        })
                except Exception:
                    continue

            if candidates:
                df = pd.DataFrame(candidates).sort_values("Score", ascending=False).head(10)
                st.success(f"Top {len(df)} setups found out of {len(nifty500_tickers)} stocks")
                st.dataframe(df.drop(columns=["Score"]), use_container_width=True, hide_index=True)

                if auto_paper:
                    for trade in df.head(6).to_dict("records"):
                        st.session_state.paper_positions.append({
                            "Symbol": trade["Symbol"],
                            "Side": trade["Direction"],
                            "Entry Price": trade["LTP"],
                            "Qty": 100,
                            "Status": "OPEN"
                        })
                    st.success("Top 6 automatically added to paper trading")
            else:
                st.warning("No stocks met the strict rules.")

st.divider()
st.subheader("Paper Trading (Live P&L)")

if st.session_state.paper_positions:
    rows = []
    total_pnl = 0.0

    for pos in st.session_state.paper_positions:
        try:
            current = float(yf.Ticker(pos["Symbol"] + ".NS").history(period="1d")["Close"].iloc[-1])
        except Exception:
            current = pos["Entry Price"]

        entry = pos["Entry Price"]
        qty = pos["Qty"]
        if pos["Side"] == "BUY":
            pnl = (current - entry) * qty
        else:
            pnl = (entry - current) * qty

        total_pnl += pnl

        row = {
            "Symbol": pos["Symbol"],
            "Side": pos["Side"],
            "Entry": entry,
            "Current": round(current, 2),
            "Qty": qty,
            "P&L": round(pnl, 2),
            "Status": pos["Status"]
        }
        rows.append(row)

    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    st.metric("Total Unrealized P&L", f"₹{total_pnl:,.2f}")
else:
    st.info("No paper positions yet. Run a scan with Auto Paper Trade enabled.")

if show_paper_trading:
    st.divider()
    try:
        show_paper_trading()
    except Exception as e:
        st.error("Error in original paper_trading.py")
        st.exception(e)