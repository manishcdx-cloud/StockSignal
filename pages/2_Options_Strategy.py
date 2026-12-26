
import streamlit as st
import pandas as pd
import numpy as np
import plotly.graph_objects as go

from options_engine import (
    analyse_market,
    recommend_strategy,
    credit_spread_payoff,
    debit_spread_payoff,
    iron_condor_payoff,
)
from nse_data import get_nse_option_chain


st.set_page_config(
    page_title="Options Strategy | StockSignal",
    page_icon="📊",
    layout="wide",
)

st.title("📊 Options Strategy Analyzer")
st.caption("Market regime analysis and defined-risk payoff calculator")


# ---------------------------------------------------------
# SIDEBAR
# ---------------------------------------------------------

with st.sidebar:
    st.header("Settings")
    index = st.selectbox("Index", ["NIFTY", "BANK NIFTY"])

    st.divider()
    st.caption("Market data: Yahoo Finance and NSE")


# ---------------------------------------------------------
# 1. MARKET REGIME
# ---------------------------------------------------------

st.header("1. Market Regime Analysis")

if st.button("Analyse Market", type="primary"):
    try:
        with st.spinner("Analysing market..."):
            snapshot = analyse_market(index)

        col1, col2, col3, col4 = st.columns(4)

        col1.metric("Last Price", f"{snapshot.last:,.2f}")
        col2.metric("Market Bias", snapshot.bias)
        col3.metric("Market Regime", snapshot.regime)
        col4.metric("RSI", f"{snapshot.rsi:.1f}")

        st.info(snapshot.rationale)

        recommendation = recommend_strategy(snapshot)

        st.subheader("Strategy Assessment")
        st.write(f"**{recommendation['strategy']}**")
        st.write(recommendation.get("structure", ""))
        st.caption(recommendation.get("reason", ""))

    except Exception as error:
        st.error(f"Market analysis failed: {error}")


# ---------------------------------------------------------
# 2. QUICK OPTION CHAIN
# ---------------------------------------------------------

st.divider()
st.header("2. Quick Option Chain")

if st.button("Load NSE Option Chain"):
    try:
        with st.spinner("Fetching option chain..."):
            (
                calls,
                puts,
                expiries,
                spot_price,
                pcr,
                expiry,
            ) = get_nse_option_chain(index)

        col1, col2, col3 = st.columns(3)

        col1.metric("Spot Price", f"{spot_price:,.2f}")
        col2.metric(
            "PCR (OI)",
            f"{pcr:.3f}" if pcr is not None else "N/A"
        )
        col3.metric("Expiry", str(expiry))

        tab1, tab2 = st.tabs(["Calls", "Puts"])

        with tab1:
            st.dataframe(
                calls.head(20),
                use_container_width=True,
                hide_index=True
            )

        with tab2:
            st.dataframe(
                puts.head(20),
                use_container_width=True,
                hide_index=True
            )

    except Exception as error:
        st.error(f"Could not load option chain: {error}")


# ---------------------------------------------------------
# 3. PAYOFF CALCULATOR
# ---------------------------------------------------------

st.divider()
st.header("3. Defined-Risk Payoff Calculator")

st.caption(
    "Enter the option premiums, strikes and contract quantity "
    "to calculate the theoretical expiry payoff."
)

strategy_type = st.selectbox(
    "Select Strategy",
    [
        "Bull Put Credit Spread",
        "Bear Call Credit Spread",
        "Iron Condor",
        "Bull Call Debit Spread",
    ],
)

col1, col2, col3 = st.columns(3)

with col1:
    spot = st.number_input(
        "Current Spot Price",
        min_value=1.0,
        value=25000.0,
        step=50.0,
    )

with col2:
    lot_size = st.number_input(
        "Lot Size",
        min_value=1,
        value=65,
        step=1,
    )

with col3:
    lots = st.number_input(
        "Number of Lots",
        min_value=1,
        value=1,
        step=1,
    )

quantity = int(lot_size * lots)

st.divider()

# ---------------------------------------------------------
# PAYOFF CALCULATION
# ---------------------------------------------------------

if strategy_type == "Bull Put Credit Spread":

    st.subheader("Bull Put Credit Spread")

    col1, col2, col3 = st.columns(3)

    with col1:
        short_strike = st.number_input(
            "Short Put Strike",
            min_value=1.0,
            value=float(spot),
            step=50.0,
        )

    with col2:
        width = st.number_input(
            "Spread Width",
            min_value=1.0,
            value=100.0,
            step=50.0,
        )

    with col3:
        short_premium = st.number_input(
            "Short Put Premium",
            min_value=0.0,
            value=50.0,
            step=1.0,
        )

    long_premium = st.number_input(
        "Long Put Premium",
        min_value=0.0,
        value=20.0,
        step=1.0,
    )

    if st.button("Calculate Payoff", type="primary"):
        try:
            result = credit_spread_payoff(
                short_premium,
                long_premium,
                width,
                int(lot_size),
                int(lots),
            )

            long_strike = short_strike - width
            credit = short_premium - long_premium

            prices = np.linspace(
                max(0, spot - 2 * width - 500),
                spot + 2 * width + 500,
                200,
            )

            pnl = (
                credit
                - np.maximum(short_strike - prices, 0)
                + np.maximum(long_strike - prices, 0)
            ) * quantity

            st.session_state["strategy_result"] = result
            st.session_state["payoff_prices"] = prices
            st.session_state["payoff_pnl"] = pnl
            st.session_state["strategy_name"] = strategy_type

        except Exception as error:
            st.error(f"Calculation failed: {error}")


elif strategy_type == "Bear Call Credit Spread":

    st.subheader("Bear Call Credit Spread")

    col1, col2, col3 = st.columns(3)

    with col1:
        short_strike = st.number_input(
            "Short Call Strike",
            min_value=1.0,
            value=float(spot),
            step=50.0,
        )

    with col2:
        width = st.number_input(
            "Spread Width",
            min_value=1.0,
            value=100.0,
            step=50.0,
        )

    with col3:
        short_premium = st.number_input(
            "Short Call Premium",
            min_value=0.0,
            value=50.0,
            step=1.0,
        )

    long_premium = st.number_input(
        "Long Call Premium",
        min_value=0.0,
        value=20.0,
        step=1.0,
    )

    if st.button("Calculate Payoff", type="primary"):
        try:
            result = credit_spread_payoff(
                short_premium,
                long_premium,
                width,
                int(lot_size),
                int(lots),
            )

            long_strike = short_strike + width
            credit = short_premium - long_premium

            prices = np.linspace(
                max(0, spot - 2 * width - 500),
                spot + 2 * width + 500,
                200,
            )

            pnl = (
                credit
                - np.maximum(prices - short_strike, 0)
                + np.maximum(prices - long_strike, 0)
            ) * quantity

            st.session_state["strategy_result"] = result
            st.session_state["payoff_prices"] = prices
            st.session_state["payoff_pnl"] = pnl
            st.session_state["strategy_name"] = strategy_type

        except Exception as error:
            st.error(f"Calculation failed: {error}")


elif strategy_type == "Bull Call Debit Spread":

    st.subheader("Bull Call Debit Spread")

    col1, col2, col3 = st.columns(3)

    with col1:
        long_strike = st.number_input(
            "Long Call Strike",
            min_value=1.0,
            value=float(spot),
            step=50.0,
        )

    with col2:
        width = st.number_input(
            "Spread Width",
            min_value=1.0,
            value=100.0,
            step=50.0,
        )

    with col3:
        long_premium = st.number_input(
            "Long Call Premium",
            min_value=0.0,
            value=50.0,
            step=1.0,
        )

    short_premium = st.number_input(
        "Short Call Premium",
        min_value=0.0,
        value=20.0,
        step=1.0,
    )

    if st.button("Calculate Payoff", type="primary"):
        try:
            result = debit_spread_payoff(
                long_premium,
                short_premium,
                width,
                int(lot_size),
                int(lots),
            )

            short_strike = long_strike + width
            debit = long_premium - short_premium

            prices = np.linspace(
                max(0, spot - 2 * width - 500),
                spot + 2 * width + 500,
                200,
            )

            pnl = (
                np.maximum(prices - long_strike, 0)
                - np.maximum(prices - short_strike, 0)
                - debit
            ) * quantity

            st.session_state["strategy_result"] = result
            st.session_state["payoff_prices"] = prices
            st.session_state["payoff_pnl"] = pnl
            st.session_state["strategy_name"] = strategy_type

        except Exception as error:
            st.error(f"Calculation failed: {error}")


else:

    st.subheader("Iron Condor")

    col1, col2 = st.columns(2)

    with col1:
        st.markdown("**Put Spread**")

        short_put_strike = st.number_input(
            "Short Put Strike",
            min_value=1.0,
            value=float(spot - 200),
            step=50.0,
        )

        put_width = st.number_input(
            "Put Wing Width",
            min_value=1.0,
            value=100.0,
            step=50.0,
        )

        put_credit = st.number_input(
            "Net Put Credit",
            min_value=0.0,
            value=30.0,
            step=1.0,
        )

    with col2:
        st.markdown("**Call Spread**")

        short_call_strike = st.number_input(
            "Short Call Strike",
            min_value=1.0,
            value=float(spot + 200),
            step=50.0,
        )

        call_width = st.number_input(
            "Call Wing Width",
            min_value=1.0,
            value=100.0,
            step=50.0,
        )

        call_credit = st.number_input(
            "Net Call Credit",
            min_value=0.0,
            value=30.0,
            step=1.0,
        )

    if st.button("Calculate Payoff", type="primary"):
        try:
            result = iron_condor_payoff(
                put_credit,
                call_credit,
                put_width,
                call_width,
                int(lot_size),
                int(lots),
            )

            long_put_strike = short_put_strike - put_width
            long_call_strike = short_call_strike + call_width

            prices = np.linspace(
                max(0, spot - 2 * max(put_width, 500)),
                spot + 2 * max(call_width, 500),
                250,
            )

            put_loss = (
                np.maximum(short_put_strike - prices, 0)
                - np.maximum(long_put_strike - prices, 0)
            )

            call_loss = (
                np.maximum(prices - short_call_strike, 0)
                - np.maximum(prices - long_call_strike, 0)
            )

            pnl = (
                put_credit + call_credit - put_loss - call_loss
            ) * quantity

            st.session_state["strategy_result"] = result
            st.session_state["payoff_prices"] = prices
            st.session_state["payoff_pnl"] = pnl
            st.session_state["strategy_name"] = strategy_type

        except Exception as error:
            st.error(f"Calculation failed: {error}")


# ---------------------------------------------------------
# DISPLAY RESULTS
# ---------------------------------------------------------

if "strategy_result" in st.session_state:

    result = st.session_state["strategy_result"]

    st.divider()
    st.subheader("Payoff Summary")

    col1, col2, col3 = st.columns(3)

    col1.metric(
        "Maximum Profit",
        f"₹{result['max_profit']:,.2f}",
    )

    col2.metric(
        "Maximum Loss",
        f"₹{result['max_loss']:,.2f}",
    )

    rr = result.get("risk_reward")

    col3.metric(
        "Reward / Risk",
        f"{rr:.2f}" if rr is not None else "N/A",
    )

    if "net_credit" in result:
        st.metric(
            "Net Credit Per Unit",
            f"₹{result['net_credit']:.2f}",
        )

    fig = go.Figure()

    fig.add_trace(
        go.Scatter(
            x=st.session_state["payoff_prices"],
            y=st.session_state["payoff_pnl"],
            mode="lines",
            name="Expiry P&L",
            line=dict(width=3),
        )
    )

    fig.add_hline(
        y=0,
        line_dash="dash",
        annotation_text="Break-even P&L",
    )

    fig.add_vline(
        x=spot,
        line_dash="dot",
        annotation_text="Current Spot",
    )

    fig.update_layout(
        title=f"Expiry Payoff - {st.session_state['strategy_name']}",
        xaxis_title="Underlying Price at Expiry",
        yaxis_title="Profit / Loss (₹)",
        hovermode="x unified",
        height=500,
    )

    st.plotly_chart(fig, use_container_width=True)

    st.caption(
        "Payoff is theoretical at expiry and excludes brokerage, "
        "taxes, slippage and other transaction costs."
    )


# ---------------------------------------------------------
# FOOTER
# ---------------------------------------------------------

st.divider()

st.caption(
    "StockSignal | Experimental research tool. "
    "Verify all market data and calculations independently."
)
