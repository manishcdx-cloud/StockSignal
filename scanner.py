import streamlit as st
import yfinance as yf
from datetime import datetime
import pytz
from nifty500 import NIFTY500
from signals import get_quality_score
from paper_trading import execute_top_trades, show_paper_trading

def is_market_open():
    ist = pytz.timezone("Asia/Kolkata")
    now = datetime.now(ist)
    if now.weekday() >= 5:
        return False
    t = now.time()
    return datetime.strptime("09:15", "%H:%M").time() <= t <= datetime.strptime("15:30", "%H:%M").time()

def fetch_data(symbol):
    try:
        ticker = yf.Ticker(f"{symbol}.NS")
        df = ticker.history(period="1d", interval="5m")
        if df.empty or len(df) < 20:
            return None
        return df
    except Exception:
        return None

def show_setup(symbol, score, direction, entry, stop, target, rank):
    color = "green" if direction == "BUY" else "red"
    rr = abs(target - entry) / abs(entry - stop) if abs(entry - stop) > 0 else 0
    st.markdown(f"""
    **#{rank} {symbol}** — :{color}[{direction}]  
    Score: **{score}/10**  
    Entry: ₹{entry:.2f} | Stop: ₹{stop:.2f} | Target: ₹{target:.2f}  
    Risk-Reward: **1:{rr:.1f}**
    """)

def show_scanner(kite):
    st.subheader("Intraday Setup Scan")

    ist = pytz.timezone("Asia/Kolkata")
    now = datetime.now(ist)
    st.caption(f"Current time: {now.strftime('%H:%M')} IST")

    if is_market_open():
        st.