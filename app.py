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

try:
    API_KEY = st.secrets["KITE_API_KEY"]
    API_SECRET = st.secrets["KITE_API_SECRET"]
except Exception:
    st.error("Please add KITE_API_KEY and KITE_API_SECRET in Streamlit Secrets.")
    st.stop()

kite = KiteConnect(api_key=API_KEY)

def is_market_open():
    ist = pytz.timezone("Asia/Kolkata")