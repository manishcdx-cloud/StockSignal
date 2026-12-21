import streamlit as st
from kiteconnect import KiteConnect
from datetime import datetime, time
import pytz
from scanner import show_scanner

st.set_page_config(
    page_title="StockSignal",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="collapsed"
)

st.title("📈 StockSignal")
st.caption("High Probability Intra-day Stock Scanner | Nifty 500")

# Load secrets
API_KEY = st.secrets["KITE_API_KEY"]
API_SECRET = st.secrets["KITE_API_SECRET"]

kite = KiteConnect(api_key=API_KEY)

def is_market_open():
    ist = pytz.timezone("Asia/Kolkata")
    now = datetime.now(ist)
    if now.weekday() >= 5:
        return False
    return time(9, 15) <= now.time() <= time(15, 30)

# Session state
if "access_token" not in st.session_state:
    st.session_state.access_token = None

def is_token_valid():
    """Check if the current access token is still valid."""
    if not st.session_state.access_token:
        return False
    try:
        kite.set_access_token(st.session_state.access_token)
        kite.profile()  # lightweight call to test token
        return True
    except Exception:
        return False

# Login flow
if not is_token_valid():
    st.session_state.access_token = None
    st.subheader("Login to Zerodha")
    st.info("Session expired or not logged in. Please login again.")
    st.markdown(f"[Click here to login]({kite.login_url()})")
    request_token = st.text_input("Paste the request_token from the redirect URL:")
    if st.button("Generate Session") and request_token:
        try:
            data = kite.generate_session(request_token, api_secret=API_SECRET)
            st.session_state.access_token = data["access_token"]
            kite.set_access_token(st.session_state.access_token)
            st.success("Logged in successfully!")
            st.rerun()
        except Exception as e:
            st.error(f"Login failed: {e}")
else:
    # Token is valid
    kite.set_access_token(st.session_state.access_token)
    st.success("Connected to Zerodha")

    if is_market_open():
        st.success("Market is Open")
    else:
        st.warning("Market is Closed")

    # Scanner
    show_scanner(kite)

    if st.button("Logout", key="logout_btn"):
        st.session_state.access_token = None
        st.rerun()