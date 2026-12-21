import streamlit as st
import pandas as pd
import yfinance as yf

# Optional paper trading module
try:
    from paper_trading import show_paper_trading
except ImportError:
    show_paper_trading = None

# Session state
if "paper_positions" not in st.session_state:
    st.session_state.paper_positions = []

# =========================================================
# App Config
# =========================================================
st.set_page_config(page_title="StockSignal", page_icon="📈", layout="wide")
st.title("StockSignal")
st.caption("High Probability Intra-day Stock Scanner | Nifty 500")

# Data Source
data_source = st.radio(
    "Data Source",
    options=["yfinance"],
    index=0,
    horizontal=True
)

# =========================================================
# Trading Guru Scanner
# =========================================================
st.subheader("Trading Guru Scanner (Max 10 → Auto Top 6 Paper Trades)")

col1, col2 = st.columns(2)
with col1:
    min_change = st.number_input("Min Absolute % Change", value=1.5, step=0.1)
with col2:
    auto_paper = st.checkbox("Auto Paper Trade Top 6", value=True)

scan_button = st.button("Run Guru Scan", type="primary")

# Sample universe (expand this)
nifty500_tickers = [
    "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "ICICIBANK.NS",
    "HINDUNILVR.NS", "ITC.NS", "SBIN.NS", "BHARTIARTL.NS", "KOTAKBANK.NS",
    "LT.NS", "AXISBANK.NS", "ASIANPAINT.NS", "MARUTI.NS", "HCLTECH.NS",
    "WIPRO.NS", "SUNPHARMA.NS", "TITAN.NS", "BAJFINANCE.NS", "NESTLEIND.NS",
]

if scan_button:
    with st.spinner("Scanning with strict rules..."):
        candidates = []

        for ticker in nifty500_tickers:
            try:
                stock = yf.Ticker(ticker)
                hist = stock.history(period="1d", interval="1m")
                if hist.empty:
                    continue

                open_price = float(hist["Open"].iloc[0])
                ltp = float(hist["Close"].iloc[-1])
                volume = int(hist["Volume"].sum())

                if open_price <= 0:
                    continue

                change_pct = ((ltp - open_price) / open_price) * 100

                if abs(change_pct) >= min_change and volume > 50000:
                    score = abs(change_pct) * (volume / 1_000_000)
                    candidates.append({
                        "Symbol": ticker.replace(".NS", ""),
                        "LTP": round(ltp, 2),
                        "Change %": round(change_pct, 2),
                        "Volume": volume,
                        "Direction": "BUY" if change_pct > 0 else "SELL",
                        "Score": round(score, 2)
                    })
            except Exception:
                continue

        if candidates:
            df = pd.DataFrame(candidates).sort_values("Score", ascending=False).head(10)
            st.success(f"Top {len(df)} setups found")
            st.dataframe(df.drop(columns=["Score"]), use_container_width=True, hide_index=True)

            # Automatic Paper Trading of Top 6
            if auto_paper:
                top6 = df.head(6)
                st.session_state.paper_trades = top6.to_dict("records")

                for trade in st.session_state.paper_trades:
                    position = {
                        "Symbol": trade["Symbol"],
                        "Side": trade["Direction"],
                        "Entry Price": trade["LTP"],
                        "Qty": 100,
                        "Status": "OPEN"
                    }
                    st.session_state.paper_positions.append(position)

                st.success("Top 6 automatically added to paper trading")
        else:
            st.warning("No stocks met the strict rules.")

# =========================================================
# Paper Trading Positions
# =========================================================
st.divider()
st.subheader("Paper Trading Positions")

if st.session_state.paper_positions:
    st.dataframe(
        pd.DataFrame(st.session_state.paper_positions),
        use_container_width=True,
        hide_index=True
    )
else:
    st.info("No paper positions yet. Run a scan with Auto Paper Trade enabled.")

# Optional: call your original paper trading module
if show_paper_trading:
    show_paper_trading()