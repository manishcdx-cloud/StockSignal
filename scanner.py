import streamlit as st
import yfinance as yf
from datetime import datetime
import pytz
from nifty500 import NIFTY500
from signals import get_quality_score, strategy_rsi_bb_squeeze, strategy_ema_crossover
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
        df = ticker.history(period="5d", interval="5m")
        if df.empty or len(df) < 30:
            return None
        return df
    except Exception:
        return None

def show_setup(symbol, score, direction, entry, stop, target, strategy, rank):
    color = "green" if direction == "BUY" else "red"
    rr = abs(target - entry) / abs(entry - stop) if abs(entry - stop) > 0 else 0
    st.markdown(f"""
    **#{rank} {symbol}** — :{color}[{direction}]  
    Strategy: **{strategy}**  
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
        st.success("Market is Open")
    else:
        st.warning("Market is Closed")

    if st.button("Run Strict Scan"):
        setups = []
        progress = st.progress(0)
        status = st.empty()

        strategies = [
            get_quality_score,
            strategy_rsi_bb_squeeze,
            strategy_ema_crossover
        ]

        for i, symbol in enumerate(NIFTY500):
            status.text(f"Scanning {symbol} ({i+1}/{len(NIFTY500)})")
            df = fetch_data(symbol)
            if df is not None:
                for strat_func in strategies:
                    result = strat_func(df)
                    if result:
                        score, direction, entry, stop, target, strat_name = result
                        setups.append((symbol, score, direction, entry, stop, target, strat_name))
            progress.progress((i + 1) / len(NIFTY500))

        progress.empty()
        status.empty()

        # Remove duplicates (keep highest score per symbol)
        unique = {}
        for s in setups:
            sym = s[0]
            if sym not in unique or s[1] > unique[sym][1]:
                unique[sym] = s
        setups = list(unique.values())

        setups.sort(key=lambda x: x[1], reverse=True)
        top_setups = setups[:10]

        st.markdown("### Overall Bias")
        st.info("Only high-quality setups (score ≥ 7) from multiple strategies.")

        if not top_setups:
            st.warning("**None – stay flat**")
        else:
            st.success(f"Found {len(top_setups)} setup(s)")
            for idx, s in enumerate(top_setups, 1):
                show_setup(*s, rank=idx)

            # Auto paper trade top 3
            count = execute_top_trades(top_setups, max_trades=3)
            if count > 0:
                st.success(f"Automatically executed {count} paper trade(s) with SL.")

    st.divider()
    show_paper_trading()