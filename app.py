import streamlit as st
from datetime import datetime, time
import pytz

st.set_page_config(
    page_title="StockSignal",
    page_icon="📈",
    layout="wide"
)

st.title("📈 StockSignal")
st.caption("High Probability Intra-day Stock Scanner | Nifty 500")

def is_market_open():
    ist = pytz.timezone("Asia/Kolkata")
    now = datetime.now(ist)
    if now.weekday() >= 5:
        return False
    return time(9, 15) <= now.time() <= time(15, 30)

if is_market_open():
    st.success("Market is Open")
else:
    st.warning("Market is Closed")

st.info("App is running. Add your scanner logic below.")