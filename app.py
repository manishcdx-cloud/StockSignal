import streamlit as st
from kiteconnect import KiteConnect
from kiteconnect.exceptions import TokenException
import pandas as pd
import yfinance as yf

# Optional import of your original paper trading module
try:
    from paper_trading import show_paper_trading, execute_paper_trades
except ImportError:
    show_paper_trading = None
    execute_paper_trades = None

# =========================================================
# Zerodha (optional)
# =========================================================
try:
    API_KEY = st.secrets["KITE_API_KEY"]
    API_SECRET = st.secrets["KITE_API_SECRET"]
    kite = KiteConnect(api_key=API_KEY)
    ZERODHA_AVAILABLE = True
except Exception:
    ZERODHA_AVAILABLE = False
    kite = None

# Session state
if "access_token" not in st.session_state:
    st.session_state.access_token = None
if "logged_in" not in st.session_state:
    st.session_state.logged_in = False
if "paper_positions" not in st.session_state:
    st.session_state.paper_positions = []

# =========================================================
# App Config
# =========================================================
st.set_page_config(page_title="StockSignal", page_icon="📈", layout="wide")
st.title("📈 StockSignal")
st.caption("High Probability Intra-day Stock Scanner | Nifty 500")

# Data Source
data_source = st.radio(
    "Data Source",
    options=["yfinance", "Zerodha"] if ZERODHA_AVAILABLE else ["yfinance"],
    index=0,
    horizontal=True
)

# Optional Zerodha Login
if data_source == "Zerodha" and ZERODHA_AVAILABLE:
    def is_token_valid():
        if not st.session_state.access_token:
            return False
        try:
            kite.set_access_token(st.session_state.access_token)
            kite.profile()
            return True
        except Exception:
            return False

    if not st.session_state.logged_in or not is_token_valid():
        st.subheader("Login to Zerodha")
        login_url = kite.login_url()
        st.markdown(f"[Click here to login]({login_url})")
        request_token = st.text_input("Paste request_token")
        if st.button("Generate Session"):
            try:
                data = kite.generate_session(request_token, api_secret=API_SECRET)
                st.session_state.access_token = data["access_token"]
                st.session_state.logged_in = True
                st.rerun()
            except Exception as e:
                st.error(str(e))
        st.stop()
    else:
        st.sidebar.success("Zerodha connected")
        kite.set_access_token(st.session_state.access_token)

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

nifty500_tickers = [
    "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "ICICIBANK.NS",
    "HINDUNILVR.NS", "ITC.NS", "SBIN.NS", "BHARTIARTL.NS", "KOTAKBANK.NS",
    "LT.NS", "AXISBANK.NS", "ASIANPAINT.NS", "MARUTI.NS", "HCLTECH.NS",
    "WIPRO.NS", "SUNPHARMA.NS", "TITAN.NS", "BAJFINANCE.NS", "NESTLEIND.NS",
]

if scan_button:
    with st.spinner("Scanning with strict rules..."):
        candidates = []

        if data_source == "yfinance":
            for ticker in nifty500_tickers:
                try:
                    stock = yf.Ticker(ticker)
                    hist = stock.history(period="1d", interval="1m")
                    if hist.empty:
                        continue
                    open_price = hist["Open"].iloc[0]
                    ltp = hist["Close"].iloc[-1]
                    volume = hist["Volume"].sum()
                    change_pct = ((ltp - open_price) / open_price) * 100 if open_price > 0 else 0

                    if abs(change_pct) >= min_change and volume > 50000:
                        score = abs(change_pct) * (volume / 1_000_000)
                        candidates.append({
                            "Symbol": ticker.replace(".NS", ""),
                            "LTP": round(ltp, 2),
                            "Change %": round(change_pct, 2),
                            "Volume": int(volume),
                            "Direction": "BUY" if change_pct > 0 else "SELL",
                            "Score": round(score, 2)
                        })
                except Exception:
                    continue

        if candidates:
            df = pd.DataFrame(candidates).sort_values("Score", ascending=False).head(10)
            st.success(f"Top {len(df)} setups found")
            st.dataframe(df.drop(columns=["Score"]), use_container_width=True, hide_index=True)

            top6 = df.head(6)
            st.session_state.paper_trades = top6.to_dict("records")

            # Automatic Paper Trading
            if auto_paper:
                st.subheader