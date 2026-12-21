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
st.caption("High