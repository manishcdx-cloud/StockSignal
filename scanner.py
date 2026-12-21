import streamlit as st
import yfinance as yf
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

def get_price(symbol):
    try:
        ticker = yf.Ticker(f"{symbol}.NS")
        data = ticker.history(period="1d", interval="1m")
        if data.empty:
            return None, None
        ltp = data["Close"].iloc[-1]
        prev = data["Close"].iloc[0]
        change = (ltp - prev) / prev * 100 if prev else 0
        return ltp, change
    except Exception:
        return None, None

def show_scanner(kite):
    st.subheader("Nifty 500 Scanner (yfinance)")

    if is_market_open():
        st.success("Market is Open")
    else:
        st.warning("Market is Closed")

    st.write(f"Universe size: {len(NIFTY500)} stocks")

    if st.button("Scan with yfinance"):
        signals = []
        progress = st.progress(0)

        for i, symbol in enumerate(NIFTY500[:20]):  # test with first 20
            ltp, change = get_price(symbol)
            if ltp and abs(change) >= 0.5:
                signal = "BUY" if change > 0 else "SELL"
                signals.append((symbol, signal, ltp, change))
            progress.progress((i + 1) / 20)

        progress.empty()

        if signals:
            st.success(f"Found {len(signals)} setup(s)")
            for symbol, signal, price, chg in signals:
                color = "green" if signal == "BUY" else "red"
                st.markdown(f"**{symbol}** — :{color}[{signal}] — ₹{price:.2f} ({chg:+.2f}%)")
        else:
            st.info("No strong moves in the first 20 stocks.")