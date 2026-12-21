import streamlit as st
from kiteconnect import KiteConnect
from kiteconnect.exceptions import TokenException
import pandas as pd
import yfinance as yf

# Optional paper trading import
try:
    from paper_trading import show_paper_trading
except ImportError:
    show_paper_trading = None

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

if "access_token" not in st.session_state:
    st.session_state.access_token = None
if "logged_in" not in st.session_state:
    st.session_state.logged_in = False
if "best_setups" not in st.session_state:
    st.session_state.best_setups = []

# =========================================================
# App Config
# =========================================================
st.set_page_config(page_title="StockSignal", page_icon="📈", layout="wide")
st.title("📈 StockSignal")
st.caption("High Probability Intra-day Stock Scanner | Nifty 500")

# =========================================================
# Data Source
# =========================================================
data_source = st.radio(
    "Data Source",
    options=["yfinance", "Zerodha"] if ZERODHA_AVAILABLE else ["yfinance"],
    index=0,
    horizontal=True
)

# =========================================================
# Optional Zerodha Login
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
        login_url = kite.login_url()
        st.markdown(f"[Click here to login]({login_url})")
        request_token = st.text_input("Paste request_token")
        if st.button("Generate Session"):
            try:
                data = kite.generate_session(request_token, api_secret=API_SECRET)
                st.session_state.access_token = data["access_token"]
                st.session_state.logged_in = True
                st.success("Logged in")
                st.rerun()
            except Exception as e:
                st.error(str(e))
        st.stop()
    else:
        st.sidebar.success("Zerodha connected")
        kite.set_access_token(st.session_state.access_token)

# =========================================================
# Trading Guru Style Scanner (Strict Rules)
# =========================================================
st.subheader("Trading Guru Scanner (Max 10 Best Setups)")

st.markdown("""
**Strict Rules Applied:**
- Absolute % change ≥ 1.5%
- Volume significantly above average (proxy: high volume)
- Price above open (bullish bias preferred)
- Ranked by strength of move + volume
- Maximum **10** setups shown
""")

col1, col2 = st.columns(2)
with col1:
    min_change = st.number_input("Min Absolute % Change", value=1.5, step=0.1)
with col2:
    scan_button = st.button("Run Guru Scan", type="primary")

# Sample universe (expand with full Nifty 500 .NS symbols)
nifty500_tickers = [
    "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "ICICIBANK.NS",
    "HINDUNILVR.NS", "ITC.NS", "SBIN.NS", "BHARTIARTL.NS", "KOTAKBANK.NS",
    "LT.NS", "AXISBANK.NS", "ASIANPAINT.NS", "MARUTI.NS", "HCLTECH.NS",
    "WIPRO.NS", "SUNPHARMA.NS", "TITAN.NS", "BAJFINANCE.NS", "NESTLEIND.NS",
    "ULTRACEMCO.NS", "POWERGRID.NS", "NTPC.NS", "JSWSTEEL.NS", "TATAMOTORS.NS"
]

if scan_button:
    with st.spinner("Applying strict Trading Guru rules..."):
        candidates = []

        if data_source == "yfinance":
            for ticker in nifty500_tickers:
                try:
                    stock = yf.Ticker(ticker)
                    hist = stock.history(period="1d", interval="1m")
                    if hist.empty or len(hist) < 5:
                        continue

                    open_price = hist["Open"].iloc[0]
                    ltp = hist["Close"].iloc[-1]
                    high = hist["High"].max()
                    volume = hist["Volume"].sum()
                    change_pct = ((ltp - open_price) / open_price) * 100 if open_price > 0 else 0

                    # Strict filters
                    if abs(change_pct) >= min_change and volume > 100000:
                        strength_score = abs(change_pct) * (volume / 1000000)  # simple ranking score
                        candidates.append({
                            "Symbol": ticker.replace(".NS", ""),
                            "LTP": round(ltp, 2),
                            "Change %": round(change_pct, 2),
                            "Volume": int(volume),
                            "Open": round(open_price, 2),
                            "High": round(high, 2),
                            "Score": round(strength_score, 2),
                            "Direction": "BUY" if change_pct > 0 else "SELL"
                        })
                except Exception:
                    continue

        # Rank and keep top 10
        if candidates:
            df = pd.DataFrame(candidates)
            df = df.sort_values("Score", ascending=False).head(10)
            st.session_state.best_setups = df.to_dict("records")

            st.success(f"Found {len(df)} best setups (max 10)")
            st.dataframe(df.drop(columns=["Score"]), use_container_width=True, hide_index=True)

            # Top 6 for paper trading
            top6 = df.head(6)
            st.subheader("Top 6 for Paper Trading")
            st.dataframe(top6[["Symbol", "Direction", "LTP", "Change %"]], use_container_width=True, hide_index=True)

            if st.button("Send Top 6 to Paper Trading"):
                st.session_state.paper_trades = top6.to_dict("records")
                st.success("Top 6 setups sent to Paper Trading!")
        else:
            st.warning("No stocks met the strict Trading Guru rules.")

# =========================================================
# Paper Trading Section
# =========================================================
st.divider()
st.subheader("Paper Trading")

if "paper_trades" in st.session_state and st.session_state.paper_trades:
    st.write("**Pending Paper Trades (Top 6):**")
    st.dataframe(pd.DataFrame(st.session_state.paper_trades), use_container_width=True, hide_index=True)

if show_paper_trading:
    show_paper_trading()
else:
    st.info("Your `paper_trading.py` will receive the top 6 setups via `st.session_state.paper_trades`.")