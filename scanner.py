import streamlit as st
import pandas as pd
from datetime import datetime
import pytz
from streamlit_autorefresh import st_autorefresh
from nifty500 import NIFTY500

def is_market_open():
    ist = pytz.timezone("Asia/Kolkata")
    now = datetime.now(ist)
    if now.weekday() >= 5:
        return False
    t = now.time()
    return datetime.strptime("09:15", "%H:%M").time() <= t <= datetime.strptime("15:30", "%H:%M").time()

def get_quotes_batch(kite, symbols, batch_size=50):
    results = {}
    for i in range(0, len(symbols), batch_size):
        batch = symbols[i:i + batch_size]
        instruments = [f"NSE:{s}" for s in batch]
        try:
            quotes = kite.quote(instruments)
            results.update(quotes)
        except Exception as e:
            st.warning(f"Batch error: {e}")
    return results

def get_signal(ltp, ohlc):
    """Simple high-probability filter (can be improved later)."""
    if not ohlc or not ltp:
        return None
    prev_close = ohlc.get("close")
    if not prev_close:
        return None
    change = (ltp - prev_close) / prev_close
    # Example rules: strong move + direction
    if change > 0.008:          # > 0.8% up
        return "BUY"
    if change < -0.008:         # > 0.8% down
        return "SELL"
    return None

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
            quotes = get_quotes_batch(kite, NIFTY500)

        signals = []
        for symbol in NIFTY500:
            key = f"NSE:{symbol}"
            if key not in quotes:
                continue
            q = quotes[key]
            ltp = q.get("last_price")
            ohlc = q.get("ohlc", {})
            prev = ohlc.get("close")
            if not ltp or not prev:
                continue
            change_pct = (ltp - prev) / prev * 100
            signal = get_signal(ltp, ohlc)
            if signal:
                signals.append((symbol, signal, ltp, change_pct))

        if signals:
            st.success(f"Found {len(signals)} setup(s)")
            # Sort by absolute change (strongest first)
            signals.sort(key=lambda x: abs(x[3]), reverse=True)
            for symbol, signal, price, chg in signals:
                show_card(symbol, signal, price, chg)
        else:
            st.info("No high-probability setups right now.")

        st.caption(f"Universe: {len(NIFTY500)} stocks")