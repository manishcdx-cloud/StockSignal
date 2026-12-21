from paper_trading import execute_top_trades, show_paper_trading
import streamlit as st
import yfinance as yf
from datetime import datetime
import pytz
from nifty500 import NIFTY500
from signals import get_quality_score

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

def show_setup(symbol, score, direction, entry, stop, target):
    color = "green" if direction == "BUY" else "red"
    rr = abs(target - entry) / abs(entry - stop) if abs(entry - stop) > 0 else 0
    st.markdown(f"""
    **{symbol}** — :{color}[{direction}]  
    Score: **{score}/10**  
    Entry: ₹{entry:.2f} | Stop: ₹{stop:.2f} | Target: ₹{target:.2f}  
    Risk-Reward: **1:{rr:.1f}**  
    Recommendation: **Take** (only if it still holds structure)
    """)
    st.divider()

def show_scanner(kite):
    st.subheader("Intraday Setup Scan")

    ist = pytz.timezone("Asia/Kolkata")
    now = datetime.now(ist)
    st.caption(f"Current time: {now.strftime('%H:%M')} IST")

    if is_market_open():
        st.success("Market is Open")
    else:
        st.warning("Market is Closed — showing last available data")

    if st.button("Run Strict Scan"):
        setups = []
        progress = st.progress(0)
        status = st.empty()

        for i, symbol in enumerate(NIFTY500):
            status.text(f"Scanning {symbol} ({i+1}/{len(NIFTY500)})")
            df = fetch_data(symbol)
            if df is not None:
                result = get_quality_score(df)
                if result[0] >= 7 and result[1] is not None:
                    score, direction, entry, stop, target = result
                    setups.append((symbol, score, direction, entry, stop, target))
            progress.progress((i + 1) / len(NIFTY500))

        progress.empty()
        status.empty()

        # Sort by score and take top 10
        setups.sort(key=lambda x: x[1], reverse=True)
        setups = setups[:10]

        st.markdown("### Overall Bias")
        st.info("Bias is determined per setup. No forced market bias when quality is low.")

        if not setups:
            st.warning("**None – stay flat**")
            st.caption("No setup scored ≥ 7/10. Prefer no trade.")
        else:
            st.success(f"Found {len(setups)} high-quality setup(s) (showing top 10)")
            for s in setups:
                show_setup(*s)

        st.caption("Strict mode: Only score ≥ 7 shown. Top 10 max. No options.")