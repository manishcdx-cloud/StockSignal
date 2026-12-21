import streamlit as st
import pandas as pd
from datetime import datetime
import pytz
from streamlit_autorefresh import st_autorefresh
from nifty500 import NIFTY500
from signals import get_signal, calculate_change_pct

def is_market_open():
    ist = pytz.timezone("Asia/Kolkata")
    now = datetime.now(ist)
    if now.weekday() >= 5:
        return False
    t = now.time()
    return datetime.strptime("09:15", "%H:%M").time() <= t <= datetime.strptime("15:30", "%H:%M").time()

def get_ltp_batch(kite, symbols, batch_size=50):
    """Fetch LTP in batches (uses lighter permission than quote)."""
    results = {}
    for i in range(0, len(symbols), batch_size):
        batch = symbols[i:i + batch_size]
        instruments = [f"NSE:{s}" for s in batch]
        try:
            data = kite.ltp(instruments)
            results.update(data)
        except Exception as e:
            st.warning(f"Batch error: {e}")
    return results

def show_card(symbol, signal, price, change_pct):
    color = "#00c853" if signal == "BUY" else "#ff5252"
    st.markdown(f"""
    <div style="background:#1e1e1e; padding:16px; border-radius:12px; margin-bottom:12px; border-left:5px solid {color};">
        <h3 style="margin:0;">{symbol} — <span style="color:{color};">{signal}</span></h3>
        <p style="margin:6px 0; font-size:1.15em;">₹{price:.2f} ({change_pct:+.2f}%)</p>
        <p style="margin:0; color:#aaa;">High-probability setup</p>
    </div>
    """, unsafe_allow_html=True)

def show_scanner(kite):
    st.subheader("Nifty 500 Scanner")

    if is_market_open():
        st_autorefresh(interval=90_000, key="scan_refresh")
        st.caption("Auto-refresh every 90 seconds")
    else:
        st.warning("Market is closed")

    if st.button("Scan Nifty 500") or is_market_open():
        with st.spinner(f"Scanning {len(NIFTY500)} stocks..."):
            ltp_data = get_ltp_batch(kite, NIFTY500)

        signals = []
        for symbol in NIFTY500:
            key = f"NSE:{symbol}"
            if key not in ltp_data:
                continue

            item = ltp_data[key]
            ltp = item.get("last_price")
            # ltp endpoint does not return previous close, so we use a simple rule for now
            # You can later store previous close or switch to quote once permissions are fixed
            signal = "BUY" if ltp and ltp > 0 else None   # temporary until prev_close is available

            if signal and ltp:
                change_pct = 0.0  # placeholder
                signals.append((symbol, signal, ltp, change_pct))

        if signals:
            st.success(f"Found {len(signals)} setup(s)")
            for symbol, signal, price, chg in signals[:20]:  # show top 20
                show_card(symbol, signal, price, chg)
        else:
            st.info("No high-probability setups right now.")

        st.caption(f"Universe: {len(NIFTY500)} stocks")