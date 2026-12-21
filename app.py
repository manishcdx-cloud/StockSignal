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

# Temporary hardcoded keys (replace with your real ones)
API_KEY = "your_api_key_here"
API_SECRET = "your_api_secret_here"

kite = KiteConnect(api_key=API_KEY)

def is_market_open():
    ist = pytz.timezone("Asia/Kolkata")
    now = datetime.now(ist)
    if now.weekday() >= 5:
        return False
    return time(9, 15) <= now.time() <= time(15, 30)

if "access_token" not in st.session_state:
    st.session_state.access_token = None

if not st.session_state.