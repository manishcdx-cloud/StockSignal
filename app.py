import streamlit as st
from kiteconnect import KiteConnect
from datetime import datetime, time
import pytz
import pandas as pd

# -----------------------------
# Page Config
# -----------------------------
st.set_page_config(
    page_title="StockSignal",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="collapsed"
)

# Custom CSS for dark mobile-friendly look
st.markdown("""
    <style>
    .stApp {
        background-color: #0e1117;
        color: #fafafa;
    }
    .stock-card {
        background: #1e1e1e;
        padding: 18px;
        border-radius: 14px;
        margin-bottom: 16px;
        border: 1px solid #333;
    }
    .positive { color: #00c853; font-weight: bold; }
    .negative { color: #ff5252; font-weight: bold; }
    </style>
""", unsafe_allow_html=True)

# -----------------------------
# Zerodha Credentials
# -----------------------------
# IMPORTANT: We will move these to Streamlit Secrets later
API_KEY = "yg2mspi3nu2n573v"
API_SECRET = "53hcqpn920idsnm2yqxepk6vwn44byuy"

kite = KiteConnect(api_key=API_KEY)

# -----------------------------
# Helper Functions
# -----------------------------
def is_market_open():
    ist = pytz.timezone("Asia/Kolkata")
    now = datetime.now(ist)
    
    if now.weekday() >= 5:  # Saturday/Sunday
        return False
    
    market_start = time(9, 15)
    market_end = time(15, 30)
    current_time = now.time()
    
    return market_start <= current_time <= market_end

def get_login_url():
    return kite.login_url()

# -----------------------------
# Session State
# -----------------------------
if "access_token" not in st.session_state:
    st.session_state.access_token = None

# -----------------------------
# Main App
# -----------------------------
st.title("📈 StockSignal")
st.caption("High Probability Intra-day Stock Scanner | Nifty 500")

# Market Status
if is_market_open():
    st