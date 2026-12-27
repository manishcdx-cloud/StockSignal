import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go
import json
import os
from datetime import datetime
import pytz

from options_engine import (
    analyse_market,
    recommend_strategy,
    iron_condor_payoff,
)
from nse_data import get_nse_option_chain

IST = pytz.timezone("Asia/Kolkata")
OPTIONS_PAPER_FILE = "options_paper_data.json"

# =========================================================
# PAGE CONFIG
# =========================================================
st.set_page_config(
    page_title="Options Strategy | StockSignal",
    page_icon="📊",
    layout="wide",
)

st.title("📊 Options Strategy Analyzer")
st.caption(
    "Market regime analysis, NSE option-chain loading, "
    "defined-risk payoff analysis and Paper Trading."
)

# =========================================================
# PAPER TRADING HELPERS
# =========================================================
def load_options_paper_data():
    if not os.path.exists(OPTIONS_PAPER_FILE):
        return [], [], 0.0
    try:
        with open(OPTIONS_PAPER_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return (
            data.get("positions", []),
            data.get("closed", []),
            float(data.get("daily_pnl", 0.0)),
        )
    except Exception:
        return [], [], 0.0


def save_options_paper_data(positions, closed, daily_pnl):
    data = {
        "positions": positions,
        "closed": closed,
        "daily_pnl": daily_pnl,
    }
    try:
        with open(OPTIONS_PAPER_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, default=str)
    except Exception as e:
        st.warning(f"Could not save options paper data: {e}")


def reset_options_daily_if_needed():
    today = datetime.now(IST).strftime("%Y-%m-%d")
    if st.session_state.get("options_paper_date") != today:
        st.session_state.options_paper_date = today
        st.session_state.options_daily_pnl = 0.0
        st.session_state.options_trading_disabled = False
        save_options_paper_data(
            st.session_state.get("options_paper_positions", []),
            st.session_state.get("options_closed_trades", []),
            0.0,
        )


def show_options_paper_trading():
    st.subheader("Options Paper Trading Dashboard")

    defaults = {
        "options_paper_positions": [],
        "options_closed_trades": [],
        "options_daily_pnl": 0.0,
        "options_starting_capital": 100000.0,
        "options_trading_disabled": False,
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v

    if "options_paper_loaded" not in st.session_state:
        pos, closed, pnl = load_options_paper_data()
        st.session_state.options_paper_positions = pos
        st.session_state.options_closed_trades = closed
        st.session_state.options_daily_pnl = pnl
        st.session_state.options_paper_loaded = True

    reset_options_daily_if_needed()

    positions = st.session_state.options_paper_positions
    closed = st.session_state.options_closed_trades

    if positions:
        st.write("**Open Options Positions**")

        # Flatten legs for display
        display_rows = []
        for idx, pos in enumerate(positions):
            strategy = pos.get("strategy", "Iron Condor")
            underlying = pos.get("underlying", "NIFTY")
            qty = pos.get("quantity", 0)
            entry_time = pos.get("entry_time", "N/A")
            legs = pos.get("legs", [])

            if legs:
                for leg in legs:
                    display_rows.append({
                        "Position #": idx + 1,
                        "Strategy": strategy,
                        "Underlying": underlying,
                        "Leg": leg.get("action"),
                        "Strike": leg.get("strike"),
                        "Type": leg.get("option_type"),
                        "Premium": f"₹{leg.get('premium', 0):.2f}",
                        "Qty": qty,
                        "Entry Time": entry_time,
                    })
            else:
                # Fallback for old single-position style
                display_rows.append({
                    "Position #": idx + 1,
                    "Strategy": strategy,
                    "Underlying": underlying,
                    "Leg": "Combined",
                    "Strike": "-",
                    "Type": "-",
                    "Premium": f"₹{pos.get('entry_credit', 0):.2f}",
                    "Qty": qty,
                    "Entry Time": entry_time,
                })

        if display_rows:
            st.dataframe(pd.DataFrame(display_rows), use_container_width=True, hide_index=True)

        # Close buttons (one per strategy group)
        for i, pos in enumerate(positions):
            if st.button(f"Close Full Position #{i+1}", key=f"close_opt_{i}"):
                closed.append({
                    "Strategy": pos.get("strategy"),
                    "Underlying": pos.get("underlying"),
                    "Qty": pos.get("quantity"),
                    "Entry Credit": pos.get("entry_credit", 0),
                    "P&L": 0.0,  # Placeholder — enhance later with mark-to-market
                    "Result": "CLOSED",
                    "Entry Time": pos.get("entry_time"),
                    "Exit Time": datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S"),
                    "Legs": pos.get("legs", []),
                })
                positions.pop(i)
                st.session_state.options_paper_positions = positions
                st.session_state.options_closed_trades = closed
                save_options_paper_data(positions, closed, st.session_state.options_daily_pnl)
                st.rerun()

    starting = float(st.session_state.options_starting_capital)
    daily_pnl = float(st.session_state.options_daily_pnl)
    daily_loss_pct = (daily_pnl / starting * 100) if starting > 0 else 0

    if daily_loss_pct <= -2.0:
        st.session_state.options_trading_disabled = True
        st.error(f"Daily Loss Limit Hit ({daily_loss_pct:.2f}%). No new options trades allowed today.")
    else:
        st.session_state.options_trading_disabled = False

    col1, col2 = st.columns(2)
    col1.metric("Daily P&L", f"₹{daily_pnl:,.2f}")
    col2.metric("Open Positions", len(positions))

    if closed:
        st.subheader("Closed Options Trades")
        st.dataframe(pd.DataFrame(closed), use_container_width=True, hide_index=True)

    save_options_paper_data(
        st.session_state.options_paper_positions,
        st.session_state.options_closed_trades,
        st.session_state.options_daily_pnl,
    )


# =========================================================
# OPTION DATA HELPERS
# =========================================================
def clean_option_data(df):
    if df is None or df.empty:
        return pd.DataFrame()
    data = df.copy()
    if "strikePrice" not in data.columns:
        return pd.DataFrame()
    data["strikePrice"] = pd.to_numeric(data["strikePrice"], errors="coerce")
    for col in ["lastPrice", "bidPrice", "askPrice"]:
        if col not in data.columns:
            data[col] = 0.0
        data[col] = pd.to_numeric(data[col], errors="coerce").fillna(0.0)
    data["usablePremium"] = data["lastPrice"]
    midpoint_valid = (
        (data["bidPrice"] > 0) &
        (data["askPrice"] > 0) &
        (data["askPrice"] >= data["bidPrice"])
    )
    midpoint = (data["bidPrice"] + data["askPrice"]) / 2
    data.loc[(data["usablePremium"] <= 0) & midpoint_valid, "usablePremium"] = midpoint
    data = data.dropna(subset=["strikePrice"])
    data = data[(data["strikePrice"] > 0) & (data["usablePremium"] > 0)]
    return data.sort_values("strikePrice").drop_duplicates("strikePrice").reset_index(drop=True)


def prepare_iron_condor(calls, puts, spot):
    """Try to auto-select Iron Condor. Returns None if not possible."""
    try:
        if spot is None or float(spot) <= 0:
            return None
        calls = clean_option_data(calls)
        puts = clean_option_data(puts)
        if calls.empty or puts.empty or len(calls) < 2 or len(puts) < 2:
            return None

        spot = float(spot)
        put_pairs = []
        for _, short in puts.iterrows():
            short_strike = float(short["strikePrice"])
            if short_strike >= spot:
                continue
            for _, long in puts.iterrows():
                long_strike = float(long["strikePrice"])
                if long_strike >= short_strike:
                    continue
                credit = float(short["usablePremium"]) - float(long["usablePremium"])
                width = short_strike - long_strike
                if credit > 0 and width > credit:
                    put_pairs.append({
                        "short": short, "long": long, "credit": credit,
                        "width": width, "distance": spot - short_strike,
                    })

        call_pairs = []
        for _, short in calls.iterrows():
            short_strike = float(short["strikePrice"])
            if short_strike <= spot:
                continue
            for _, long in calls.iterrows():
                long_strike = float(long["strikePrice"])
                if long_strike <= short_strike:
                    continue
                credit = float(short["usablePremium"]) - float(long["usablePremium"])
                width = long_strike - short_strike
                if credit > 0 and width > credit:
                    call_pairs.append({
                        "short": short, "long": long, "credit": credit,
                        "width": width, "distance": short_strike - spot,
                    })

        if not put_pairs or not call_pairs:
            return None

        put_pairs.sort(key=lambda x: (x["distance"], x["width"]))
        call_pairs.sort(key=lambda x: (x["distance"], x["width"]))

        best = None
        for put in put_pairs[:30]:
            for call in call_pairs[:30]:
                total_credit = put["credit"] + call["credit"]
                max_loss = max(put["width"], call["width"]) - total_credit
                if max_loss <= 0:
                    continue
                score = put["distance"] + call["distance"] + (put["width"] + call["width"]) * 0.05
                if best is None or score < best["score"]:
                    best = {"put": put, "call": call, "score": score}

        if best is None:
            return None

        put = best["put"]
        call = best["call"]
        return {
            "short_put": float(put["short"]["strikePrice"]),
            "long_put": float(put["long"]["strikePrice"]),
            "short_call": float(call["short"]["strikePrice"]),
            "long_call": float(call["long"]["strikePrice"]),
            "short_put_premium": float(put["short"]["usablePremium"]),
            "long_put_premium": float(put["long"]["usablePremium"]),
            "short_call_premium": float(call["short"]["usablePremium"]),
            "long_call_premium": float(call["long"]["usablePremium"]),
            "put_credit": float(put["credit"]),
            "call_credit": float(call["credit"]),
            "put_width": float(put["width"]),
            "call_width": float(call["width"]),
            "total_credit": float(put["credit"] + call["credit"]),
            "spot": spot,
        }
    except Exception:
        return None


def calculate_iron_condor_curve(prices, short_put, long_put, short_call, long_call,
                                 put_credit, call_credit, quantity):
    pnl = (
        put_credit
        + call_credit
        - np.maximum(short_put - prices, 0)
        + np.maximum(long_put - prices, 0)
        - np.maximum(prices - short_call, 0)
        + np.maximum(prices - long_call, 0)
    ) * quantity
    return pnl


def load_option_chain(index):
    try:
        with st.spinner("Fetching NSE option chain..."):
            calls, puts, expiries, spot, pcr, expiry = get_nse_option_chain(index)
        if calls is None or puts is None:
            return None
        return {
            "calls": calls,
            "puts": puts,
            "expiries": expiries,
            "spot": float(spot) if spot else 0.0,
            "pcr": pcr,
            "expiry": expiry,
        }
    except Exception as e:
        st.warning(f"Option chain fetch failed (market may be closed): {e}")
        return None


# =========================================================
# SIDEBAR
# =========================================================
with st.sidebar:
    st.header("Settings")
    index = st.selectbox("Underlying", ["NIFTY", "BANK NIFTY"], key="selected_index")
    lot_size = st.number_input("Lot Size", min_value=1, value=65, step=1)
    lots = st.number_input("Number of Lots", min_value=1, value=1, step=1)
    st.caption("Data sources: Yahoo Finance and NSE")
    st.divider()
    if st.button("Refresh Option Chain"):
        st.cache_data.clear()
        chain = load_option_chain(index)
        if chain:
            st.session_state["option_chain_data"] = chain
            st.success("Option chain refreshed.")
        else:
            st.warning("Could not load option chain (market closed or data unavailable).")


# =========================================================
# 1. MARKET REGIME ANALYSIS
# =========================================================
st.header("1. Market Regime Analysis")

if st.button("Analyse Market", type="primary"):
    keys_to_clear = [
        "market_snapshot", "market_recommendation", "option_chain_data",
        "iron_condor_data", "strategy_result", "payoff_prices", "payoff_pnl",
        "analysis_error",
    ]
    for key in keys_to_clear:
        st.session_state.pop(key, None)

    try:
        with st.spinner("Analysing market..."):
            snapshot = analyse_market(index)
            recommendation = recommend_strategy(snapshot)
        st.session_state["market_snapshot"] = snapshot
        st.session_state["market_recommendation"] = recommendation

        chain = load_option_chain(index)
        if chain:
            st.session_state["option_chain_data"] = chain
            if recommendation["strategy"] == "Iron Condor":
                ic_data = prepare_iron_condor(chain["calls"], chain["puts"], chain["spot"])
                if ic_data:
                    st.session_state["iron_condor_data"] = ic_data
                    st.success("Iron Condor structure automatically generated.")
                else:
                    st.info("Market is closed or premiums unavailable. You can enter strikes manually below.")
    except Exception as error:
        st.session_state["analysis_error"] = str(error)


if "market_snapshot" in st.session_state:
    snapshot = st.session_state["market_snapshot"]
    recommendation = st.session_state["market_recommendation"]
    col1, col2, col3, col4 = st.columns(4)
    col1.metric("Last Price", f"{snapshot.last:,.2f}")
    col2.metric("Market Bias", snapshot.bias)
    col3.metric("Market Regime", snapshot.regime)
    col4.metric("RSI", f"{snapshot.rsi:.1f}")
    st.info(snapshot.rationale)
    st.subheader("Strategy Assessment")
    st.markdown(f"**{recommendation['strategy']}**")
    st.write(recommendation.get("structure", ""))
    st.caption(recommendation.get("reason", ""))

    # Explicit trade list for Iron Condor
    if recommendation["strategy"] == "Iron Condor":
        st.markdown("### Trades to Execute (Iron Condor)")
        ic = st.session_state.get("iron_condor_data")
        if ic:
            st.markdown(f"""
            **Sell** Put at **{ic['short_put']:.0f}** (Premium ≈ ₹{ic['short_put_premium']:.2f})  
            **Buy** Put at **{ic['long_put']:.0f}** (Premium ≈ ₹{ic['long_put_premium']:.2f})  
            **Sell** Call at **{ic['short_call']:.0f}** (Premium ≈ ₹{ic['short_call_premium']:.2f})  
            **Buy** Call at **{ic['long_call']:.0f}** (Premium ≈ ₹{ic['long_call_premium']:.2f})  
            """)
            st.caption(f"Net Credit ≈ ₹{ic['total_credit']:.2f} per unit | Quantity = {lot_size * lots}")
        else:
            st.info("Enter the 4 legs manually in the calculator below, then execute paper trade.")

if "analysis_error" in st.session_state:
    st.error("Setup error: " + st.session_state["analysis_error"])


# =========================================================
# 2. NSE OPTION CHAIN
# =========================================================
st.divider()
st.header("2. NSE Option Chain")

if "option_chain_data" in st.session_state and st.session_state["option_chain_data"]:
    chain = st.session_state["option_chain_data"]
    col1, col2, col3 = st.columns(3)
    col1.metric("Spot Price", f"{chain['spot']:,.2f}")
    col2.metric("PCR (OI)", f"{chain['pcr']:.3f}" if chain.get("pcr") is not None else "N/A")
    col3.metric("Expiry", str(chain.get("expiry", "N/A")))
    tab1, tab2 = st.tabs(["Calls (CE)", "Puts (PE)"])
    with tab1:
        st.dataframe(chain["calls"], use_container_width=True, hide_index=True)
    with tab2:
        st.dataframe(chain["puts"], use_container_width=True, hide_index=True)
else:
    st.info("Option chain not loaded. Market may be closed. You can still use the payoff calculator with manual inputs.")


# =========================================================
# 3. STRATEGY PAYOFF CALCULATOR
# =========================================================
st.divider()
st.header("3. Strategy Payoff Calculator")

recommendation = st.session_state.get("market_recommendation", {})
recommended_strategy = recommendation.get("strategy", "")

if recommended_strategy == "Iron Condor":
    st.subheader("Iron Condor")

    ic = st.session_state.get("iron_condor_data")
    if ic:
        st.success("Iron Condor legs auto-populated from NSE data.")
    else:
        st.warning("Auto-selection unavailable (market closed or no valid premiums). Enter values manually.")

    spot = st.session_state.get("option_chain_data", {}).get("spot", 24000)
    defaults = {
        "ic_short_put": ic["short_put"] if ic else round(spot * 0.98 / 50) * 50,
        "ic_long_put": ic["long_put"] if ic else round(spot * 0.96 / 50) * 50,
        "ic_short_call": ic["short_call"] if ic else round(spot * 1.02 / 50) * 50,
        "ic_long_call": ic["long_call"] if ic else round(spot * 1.04 / 50) * 50,
        "ic_short_put_premium": ic["short_put_premium"] if ic else 50.0,
        "ic_long_put_premium": ic["long_put_premium"] if ic else 20.0,
        "ic_short_call_premium": ic["short_call_premium"] if ic else 50.0,
        "ic_long_call_premium": ic["long_call_premium"] if ic else 20.0,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = float(value)

    st.markdown("### Put Spread")
    col1, col2 = st.columns(2)
    with col1:
        short_put = st.number_input("Short Put Strike", min_value=1.0, key="ic_short_put")
        short_put_premium = st.number_input("Short Put Premium", min_value=0.0, key="ic_short_put_premium")
    with col2:
        long_put = st.number_input("Long Put Strike (Protective)", min_value=1.0, key="ic_long_put")
        long_put_premium = st.number_input("Long Put Premium", min_value=0.0, key="ic_long_put_premium")

    st.markdown("### Call Spread")
    col1, col2 = st.columns(2)
    with col1:
        short_call = st.number_input("Short Call Strike", min_value=1.0, key="ic_short_call")
        short_call_premium = st.number_input("Short Call Premium", min_value=0.0, key="ic_short_call_premium")
    with col2:
        long_call = st.number_input("Long Call Strike (Protective)", min_value=1.0, key="ic_long_call")
        long_call_premium = st.number_input("Long Call Premium", min_value=0.0, key="ic_long_call_premium")

    put_credit = short_put_premium - long_put_premium
    call_credit = short_call_premium - long_call_premium
    put_width = short_put - long_put
    call_width = long_call - short_call
    total_credit = put_credit + call_credit
    quantity = int(lot_size) * int(lots)

    st.divider()
    col1, col2, col3 = st.columns(3)
    col1.metric("Net Put Credit", f"₹{put_credit:,.2f}")
    col2.metric("Net Call Credit", f"₹{call_credit:,.2f}")
    col3.metric("Total Credit", f"₹{total_credit:,.2f}")

    if st.button("Calculate Iron Condor Payoff", type="primary"):
        try:
            if short_put <= long_put or long_call <= short_call or short_put >= short_call:
                raise ValueError("Invalid strike structure.")
            if put_credit <= 0 or call_credit <= 0:
                raise ValueError("Both spreads must have positive net credit.")
            if put_width <= 0 or call_width <= 0 or put_credit >= put_width or call_credit >= call_width:
                raise ValueError("Invalid wing widths or credits.")

            result = iron_condor_payoff(
                put_credit, call_credit, put_width, call_width,
                int(lot_size), int(lots)
            )
            max_loss_unit = max(put_width, call_width) - total_credit
            result["max_profit"] = total_credit * quantity
            result["max_loss"] = max_loss_unit * quantity
            result["risk_reward"] = (
                result["max_profit"] / result["max_loss"]
                if result["max_loss"] else 0
            )

            lower_price = max(0, min(long_put, short_put) - 2 * put_width)
            upper_price = max(long_call, short_call) + 2 * call_width
            prices = np.linspace(lower_price, upper_price, 400)
            pnl = calculate_iron_condor_curve(
                prices, short_put, long_put, short_call, long_call,
                put_credit, call_credit, quantity
            )

            st.session_state["strategy_result"] = result
            st.session_state["payoff_prices"] = prices
            st.session_state["payoff_pnl"] = pnl
            st.session_state["current_ic_details"] = {
                "short_put": short_put,
                "long_put": long_put,
                "short_call": short_call,
                "long_call": long_call,
                "short_put_premium": short_put_premium,
                "long_put_premium": long_put_premium,
                "short_call_premium": short_call_premium,
                "long_call_premium": long_call_premium,
                "total_credit": total_credit,
                "quantity": quantity,
            }
            st.rerun()
        except Exception as error:
            st.error(f"Payoff calculation failed: {error}")

elif recommended_strategy == "NO TRADE":
    st.warning("Market assessment recommends NO TRADE. Wait for a clearer market setup.")
else:
    st.info("Run Market Analysis to determine the recommended strategy.")


# =========================================================
# PAYOFF RESULTS + PAPER TRADE
# =========================================================
if "strategy_result" in st.session_state and "payoff_prices" in st.session_state:
    result = st.session_state["strategy_result"]
    st.divider()
    st.subheader("Expiry Payoff Summary")
    col1, col2, col3 = st.columns(3)
    col1.metric("Maximum Profit", f"₹{result['max_profit']:,.2f}")
    col2.metric("Maximum Loss", f"₹{result['max_loss']:,.2f}")
    col3.metric("Reward / Risk", f"{result['risk_reward']:.2f}")

    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=st.session_state["payoff_prices"],
        y=st.session_state["payoff_pnl"],
        mode="lines",
        name="P&L",
        line=dict(color="#1f77b4", width=2),
    ))
    fig.add_hline(y=0, line_dash="dash", line_color="gray")
    fig.update_layout(
        title="Iron Condor Payoff at Expiry",
        xaxis_title="Underlying Price",
        yaxis_title="P&L (₹)",
        height=450,
        margin=dict(l=0, r=0, t=40, b=0),
    )
    st.plotly_chart(fig, use_container_width=True)

    st.divider()
    if not st.session_state.get("options_trading_disabled", False):
        if st.button("Execute Paper Trade (All 4 Legs)", type="primary"):
            details = st.session_state.get("current_ic_details", {})
            legs = [
                {
                    "action": "SELL",
                    "option_type": "PUT",
                    "strike": details.get("short_put"),
                    "premium": details.get("short_put_premium", 0),
                },
                {
                    "action": "BUY",
                    "option_type": "PUT",
                    "strike": details.get("long_put"),
                    "premium": details.get("long_put_premium", 0),
                },
                {
                    "action": "SELL",
                    "option_type": "CALL",
                    "strike": details.get("short_call"),
                    "premium": details.get("short_call_premium", 0),
                },
                {
                    "action": "BUY",
                    "option_type": "CALL",
                    "strike": details.get("long_call"),
                    "premium": details.get("long_call_premium", 0),
                },
            ]
            new_pos = {
                "strategy": "Iron Condor",
                "underlying": index,
                "entry_credit": details.get("total_credit", 0),
                "quantity": details.get("quantity", 0),
                "max_profit": result["max_profit"],
                "max_loss": result["max_loss"],
                "legs": legs,
                "entry_time": datetime.now(IST).strftime("%Y-%m-%d %H:%M:%S"),
            }
            if "options_paper_positions" not in st.session_state:
                st.session_state.options_paper_positions = []
            st.session_state.options_paper_positions.append(new_pos)
            save_options_paper_data(
                st.session_state.options_paper_positions,
                st.session_state.get("options_closed_trades", []),
                st.session_state.get("options_daily_pnl", 0.0),
            )
            st.success("Paper trade executed — all 4 legs recorded!")
            st.rerun()
    else:
        st.warning("Trading disabled due to daily loss limit.")


# =========================================================
# PAPER TRADING DASHBOARD
# =========================================================
st.divider()
show_options_paper_trading()

st.caption("Paper trading is simulated. Not real money. Use for practice only.")