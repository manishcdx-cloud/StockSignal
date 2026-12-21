import streamlit as st
from kiteconnect import KiteConnect
from kiteconnect.exceptions import TokenException
import pandas as pd
import yfinance as yf

# Optional import of your paper trading module
try:
    from paper_trading import show_paper_trading
except ImportError:
    show_paper_trading = None

# =========================================================
# Zerodha credentials (optional)
# =========================================================
try:
    API_KEY = st.secrets["KITE_API_KEY"]
    API_SECRET = st.secrets["KITE_API_SECRET"]
    kite = KiteConnect(api_key=API_KEY)
    ZERODHA_AVAILABLE = True
except Exception:
    ZERODHA_AVAILABLE = False
    kite = None

# =========================================================
# Session state
# =========================================================
if "access_token" not in st.session_state:
    st.session_state.access_token = None
if "logged_in" not in st.session_state:
    st.session_state.logged_in = False

# =========================================================
# App Config
# =========================================================
st.set_page_config(page_title="StockSignal", page_icon="📈", layout="wide")
st.title("📈 StockSignal")
st.caption("High Probability Intra-day Stock Scanner | Nifty 500")

# =========================================================
# Data Source Selector (yfinance is default)
# =========================================================
data_source = st.radio(
    "Select Data Source",
    options=["yfinance", "Zerodha"] if ZERODHA_AVAILABLE else ["yfinance"],
    index=0,
    horizontal=True
)

# =========================================================
# Optional Zerodha Login (only if Zerodha selected)
# =========================================================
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
        st.info("Required only when using Zerodha as data source.")
        login_url = kite.login_url()
        st.markdown(f"[Click here to login]({login_url})")
        request_token = st.text_input("Paste request_token")
        if st.button("Generate Session"):
            try:
                data = kite.generate_session(request_token, api_secret=API_SECRET)
                st.session_state.access_token = data["access_token"]
                st.session_state.logged_in = True
                st.success("Zerodha login successful")
                st.rerun()
            except Exception as e:
                st.error(f"Login failed: {e}")
        st.stop()  # Don't show scanner until logged in
    else:
        st.sidebar.success("Zerodha connected")
        kite.set_access_token(st.session_state.access_token)

# =========================================================
# Scanner
# =========================================================
st.subheader("Nifty 500 Intra-day Scanner")

col1, col2 = st.columns(2)
with col1:
    min_change = st.number_input("Min % Change", value=1.0, step=0.5)
with col2:
    scan_button = st.button("Run Scan", type="primary")

# Sample Nifty 500 tickers (expand this list)
nifty500_tickers = [
    "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "ICICIBANK.NS",
    "HINDUNILVR.NS", "ITC.NS", "SBIN.NS", "BHARTIARTL.NS", "KOTAKBANK.NS",
    "LT.NS", "AXISBANK.NS", "ASIANPAINT.NS", "MARUTI.NS", "HCLTECH.NS",
    "WIPRO.NS", "SUNPHARMA.NS", "TITAN.NS", "BAJFINANCE.NS", "NESTLEIND.NS"
]

if scan_button:
    with st.spinner(f"Scanning via {data_source}..."):
        results = []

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

                    if abs(change_pct) >= min_change:
                        results.append({
                            "Symbol": ticker.replace(".NS", ""),
                            "LTP": round(ltp, 2),
                            "Change %": round(change_pct, 2),
                            "Volume": int(volume),
                            "Open": round(open_price, 2),
                        })
                except Exception:
                    continue

        elif data_source == "Zerodha" and ZERODHA_AVAILABLE:
            try:
                symbols = [t.replace(".NS", "") for t in nifty500_tickers]
                kite_symbols = [f"NSE:{s}" for s in symbols]
                quotes = kite.quote(kite_symbols)

                for symbol, data in quotes.items():
                    if not data or "ohlc" not in data:
                        continue
                    ohlc = data["ohlc"]
                    ltp = data.get("last_price", 0)
                    open_price = ohlc.get("open", 0)
                    volume = data.get("volume", 0)
                    change_pct = ((ltp - open_price) / open_price) * 100 if open_price > 0 else 0

                    if abs(change_pct) >= min_change:
                        results.append({
                            "Symbol": symbol.replace("NSE:", ""),
                            "LTP": round(ltp, 2),
                            "Change %": round(change_pct, 2),
                            "Volume": int(volume),
                            "Open": round(open_price, 2),
                        })
            except Exception as e:
                st.error(f"Zerodha scan failed: {e}")

        if results:
            df = pd.DataFrame(results).sort_values("Change %", ascending=False)
            st.dataframe(df, use_container_width=True, hide_index=True)
            st.caption(f"Found {len(df)} stocks using {data_source}")
        else:
            st.warning("No stocks matched the filter.")

# =========================================================
# Paper Trading
# =========================================================
st.divider()
st.subheader("Paper Trading")

if show_paper_trading:
    show_paper_trading()
else:
    st.info("Place your paper_trading.py in the same folder and expose a function named `show_paper_trading()`.")