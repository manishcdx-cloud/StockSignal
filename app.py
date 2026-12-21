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