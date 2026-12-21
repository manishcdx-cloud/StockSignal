import streamlit as st
from kiteconnect import KiteConnect
from kiteconnect.exceptions import TokenException

# =========================================================
# 1. Load credentials (top of the file)
# =========================================================
API_KEY = st.secrets["kite"]["api_key"]
API_SECRET = st.secrets["kite"]["api_secret"]

kite = KiteConnect(api_key=API_KEY)

# =========================================================
# 2. Session state setup
# =========================================================
if "access_token" not in st.session_state:
    st.session_state.access_token = None
if "logged_in" not in st.session_state:
    st.session_state.logged_in = False

# =========================================================
# 3. Helper function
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
# 4. Login section (must come before any scanner logic)
# =========================================================
st.title("StockSignal")
st.caption("High Probability Intra-day Stock Scanner | Nifty 500")

if not st.session_state.logged_in or not is_token_valid():
    # Show login UI
    st.subheader("Login to Zerodha")
    st.info("Session expired or not logged in. Please login again.")

    login_url = kite.login_url()
    st.markdown(f"[Click here to login]({login_url})")

    request_token = st.text_input("Paste the request_token from the redirect URL:")

    if st.button("Generate Session"):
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
                st.error(f"Login failed: {e}")

else:
    # =====================================================
    # 5. User is logged in → put ALL your scanner code here
    # =====================================================
    kite.set_access_token(st.session_state.access_token)

    # Optional: show logged-in user
    try:
        profile = kite.profile()
        st.sidebar.success(f"Logged in as {profile.get('user_name', 'User')}")
    except TokenException:
        st.session_state.logged_in = False
        st.rerun()

    # -----------------------------------------------------
    # YOUR EXISTING SCANNER CODE GOES HERE
    # -----------------------------------------------------
    st.write("### Scanner is ready")

    # Example of where your old code should be:
    # instruments = kite.instruments("NSE")
    # quotes = kite.quote(...)
    # ... all your existing StockSignal logic ...