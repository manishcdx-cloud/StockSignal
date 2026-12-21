import streamlit as st
from kiteconnect import KiteConnect
from datetime import datetime, time
import pytz
import pandas as pd

st.set_page_config(page_title="StockSignal", page_icon="📈", layout="wide")

st.title("📈 StockSignal")
st.caption("High Probability Intra-day Stock Scanner | Nifty 500")

# Load secrets
try:
    API_KEY = st.secrets["KITE_API_KEY"]
    API_SECRET = st.secrets["KITE_API_SECRET"]
except Exception:
    st.error("Please add KITE_API_KEY and KITE_API_SECRET in Streamlit Secrets.")
    st.stop()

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

# Login flow
if not st.session_state.access_token:
    st.subheader("Login to Zerodha")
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
    kite.set_access_token(st.session_state.access_token)
    st.success("Connected to Zerodha")

    # Market status
    if is_market_open():
        st.success("Market is Open")
    else:
        st.warning("Market is Closed")
    
    
    
    from scanner import show_scanner

# ... (keep all your existing login + market status code) ...

    # Scanner
    show_scanner(kite)

    if st.button("Logout"):
        st.session_state.access_token = None
        st.rerun()
    if st.button("Logout"):
        st.session_state.access_token = None
        st.rerun()