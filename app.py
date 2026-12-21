import streamlit as st
from kiteconnect import KiteConnect
from kiteconnect.exceptions import TokenException
import pandas as pd
from datetime import datetime, timedelta

# =========================================================
# Credentials
# =========================================================
API_KEY = st.secrets["kite"]["api_key"]
API_SECRET = st.secrets["kite"]["api_secret"]

kite = KiteConnect(api_key=API_KEY)

# =========================================================
# Session state
# =========================================================
if "access_token" not in st.session_state:
    st.session_state.access_token = None
if "logged_in" not in st.session_state:
    st.session_state.logged_in = False

# =========================================================
# Token validity check
# =========================================================
def is_token_valid():
    if not st.session_state.access_token:
        return False
    try:
        kite.set_access_token(st.session_state.access_token)
        kite.profile()
        return True
    except TokenException:
        return False
    except Exception:
        return False

# =========================================================
# App Config & Header
# =========================================================
st.set_page_config(page_title="StockSignal", page_icon="📈", layout="wide")

st.title("📈 StockSignal")
st.caption("High Probability Intra-day Stock Scanner | Nifty 500")

# =========================================================
# Login Section
# =========================================================
if not st.session_state.logged_in or not is_token_valid():
    st.session_state.logged_in = False
    st.session_state.access_token = None

    st.subheader("Login to Zerodha")
    st.info("Session expired or not logged in. Please login again.")

    login_url = kite.login_url()
    st.markdown(f"[Click here to login]({login_url})")

    request_token = st.text_input(
        "Paste the request_token from the redirect URL:",
        key="request_token_input"
    )

    if st.button("Generate Session", type="primary"):
        if not request_token:
            st.error("Please paste the request_token")
        else:
            try:
                data = kite.generate_session(request_token, api_secret=API_SECRET)
                st.session_state.access_token = data["access_token"]
                st.session_state.logged_in = True
                st.success("Login successful!")
                st.rerun()
            except Exception as e:
                st.error(f"Login failed: {str(e)}")
                st.info("Make sure the request_token is fresh.")

else:
    # =====================================================
    # Logged-in state
    # =====================================================
    kite.set_access_token(st.session_state.access_token)

    # Sidebar: User info + Logout
    try:
        profile = kite.profile()
        st.sidebar.success(f"Logged in as **{profile.get('user_name', 'User')}**")
        if st.sidebar.button("Logout"):
            st.session_state.access_token = None
            st.session_state.logged_in = False
            st.rerun()
    except TokenException:
        st.session_state.logged_in = False
        st.session_state.access_token = None
        st.rerun()

    # =====================================================
    # Scanner Logic
    # =====================================================
    st.success("Connected to Zerodha — Scanner is ready")

    st.subheader("Nifty 500 Intra-day Scanner")

    # Simple scanner controls
    col1, col2, col3 = st.columns(3)
    with col1:
        min_change = st.number_input("Min % Change", value=1.0, step=0.5)
    with col2:
        min_volume = st.number_input("Min Volume (Lakhs)", value=5.0, step=1.0)
    with col3:
        scan_button = st.button("Run Scan", type="primary")

    if scan_button:
        with st.spinner("Scanning Nifty 500 stocks..."):
            try:
                # Get Nifty 500 instruments (you can cache this)
                instruments = kite.instruments("NSE")
                nifty500 = [i for i in instruments if i["segment"] == "NSE" and i["name"] and "NIFTY" not in i["tradingsymbol"]]

                # Limit to a manageable number for demo (remove limit in production)
                symbols = [f"NSE:{i['tradingsymbol']}" for i in nifty500[:100]]

                # Fetch quotes
                quotes = kite.quote(symbols)

                results = []
                for symbol, data in quotes.items():
                    if not data or "ohlc" not in data:
                        continue
                    ohlc = data["ohlc"]
                    ltp = data.get("last_price", 0)
                    open_price = ohlc.get("open", 0)
                    volume = data.get("volume", 0)

                    if open_price > 0:
                        change_pct = ((ltp - open_price) / open_price) * 100
                    else:
                        change_pct = 0

                    volume_lakhs = volume / 100000

                    if abs(change_pct) >= min_change and volume_lakhs >= min_volume:
                        results.append({
                            "Symbol": symbol.replace("NSE:", ""),
                            "LTP": round(ltp, 2),
                            "Change %": round(change_pct, 2),
                            "Volume (Lakhs)": round(volume_lakhs, 2),
                            "Open": round(open_price, 2),
                            "High": round(ohlc.get("high", 0), 2),
                            "Low": round(ohlc.get("low", 0), 2),
                        })

                if results:
                    df = pd.DataFrame(results)
                    df = df.sort_values("Change %", ascending=False)
                    st.dataframe(df, use_container_width=True, hide_index=True)
                    st.caption(f"Found {len(df)} stocks matching criteria")
                else:
                    st.warning("No stocks matched the current filters.")

            except Exception as e:
                st.error(f"Scan failed: {str(e)}")

    else:
        st.info("Set your filters and click **Run Scan** to start.")