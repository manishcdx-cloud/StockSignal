import streamlit as st
from datetime import datetime
import pytz
from nifty500 import NIFTY500

def is_market_open():
    ist = pytz.timezone("Asia/Kolkata")
    now = datetime.now(ist)
    if now.weekday() >= 5:
        return False
    t = now.time()
    return datetime.strptime("09:15", "%H:%M").time() <= t <= datetime.strptime("15:30", "%H:%M").time()

def show_scanner(kite):
    st.subheader("Nifty 500 Scanner (Test Mode)")

    if is_market_open():
        st.success("Market is Open")
    else:
        st.warning("Market is Closed")

    st.write(f"Universe size: {len(NIFTY500)} stocks")

    if st.button("Test Single Stock (RELIANCE)"):
        try:
            data = kite.ltp(["NSE:RELIANCE"])
            st.success("Success! LTP call worked.")
            st.json(data)
        except Exception as e:
            st.error(f"Error: {e}")

    if st.button("Test 5 Stocks"):
        try:
            symbols = ["NSE:RELIANCE", "NSE:TCS", "NSE:INFY", "NSE:HDFCBANK", "NSE:ICICIBANK"]
            data = kite.ltp(symbols)
            st.success("Success! Batch of 5 worked.")
            st.json(data)
        except Exception as e:
            st.error(f"Error: {e}")