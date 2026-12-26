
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
st.caption("Market regime analysis with automatic option-chain integration")


# ---------------------------------------------------------
# HELPERS
# ---------------------------------------------------------

def get_strike_step(calls, puts):
    strikes = sorted(
        set(
            pd.to_numeric(calls["strikePrice"], errors="coerce").dropna()
            .tolist()
            + pd.to_numeric(puts["strikePrice"], errors="coerce").dropna()
            .tolist()
        )
    )

    differences = [
        b - a for a, b in zip(strikes, strikes[1:]) if b > a
    ]

    return float(pd.Series(differences).median()) if differences else 100.0


def get_option_row(df, strike):
    rows = df[
        pd.to_numeric(df["strikePrice"], errors="coerce") == float(strike)
    ]

    if rows.empty:
        return None

    return rows.iloc[0]


def prepare_iron_condor(calls, puts, spot):
    """
    Automatically selects:
    - Short put below spot
    - Long put one strike lower
    - Short call above spot
    - Long call one strike higher

    Premiums are taken from the fetched option chain.
    """

    step = get_strike_step(calls, puts)

    all_strikes = sorted(
        set(
            pd.to_numeric(calls["strikePrice"], errors="coerce").dropna()
            .tolist()
            + pd.to_numeric(puts["strikePrice"], errors="coerce").dropna()
            .tolist()
        )
    )

    lower = [x for x in all_strikes if x < spot]
    upper = [x for x in all_strikes if x > spot]

    if len(lower) < 2 or len(upper) < 2:
        raise ValueError("Not enough strikes available around spot price.")

    short_put = max(lower)
    long_put = max([x for x in lower if x < short_put])

    short_call = min(upper)
    long_call = min([x for x in upper if x > short_call])

    sp = get_option_row(puts, short_put)
    lp = get_option_row(puts, long_put)
    sc = get_option_row(calls, short_call)
    lc = get_option_row(calls, long_call)

    if any(x is None for x in [sp, lp, sc, lc]):
        raise ValueError("Unable to find all four option contracts.")

    short_put_premium = float(sp["lastPrice"])
    long_put_premium = float(lp["lastPrice"])
    short_call_premium = float(sc["lastPrice"])
    long_call_premium = float(lc["lastPrice"])

    if min(
        short_put_premium,
        long_put_premium,
        short_call_premium,
        long_call_premium,
    ) <= 0:
        raise ValueError("One or more option premiums are unavailable or zero.")

    put_credit = short_put_premium - long_put_premium
    call_credit = short_call_premium - long_call_premium

    if put_credit <= 0 or call_credit <= 0:
        raise ValueError(
            "The selected protective-wing structure has non-positive net credit. "
            "Please review the strikes or refresh the option chain."
        )

    return {
        "short_put": short_put,
        "long_put": long_put,
        "short_call": short_call,
        "long_call": long_call,
        "short_put_premium": short_put_premium,
        "long_put_premium": long_put_premium,
        "short_call_premium": short_call_premium,
        "long_call_premium": long_call_premium,
        "put_credit": put_credit,
        "call_credit": call_credit,
        "put_width": short_put - long_put,
        "call_width": long_call - short_call,
        "strike_step": step,
    }


def calculate_iron_condor_curve(
    prices,
    short_put,
    long_put,
    short_call,
    long_call,
    put_credit,
    call_credit,
    quantity,
):
    pnl = (
        put_credit
        + call_credit
        - np.maximum(short_put - prices, 0)
        + np.maximum(long_put - prices, 0)
        - np.maximum(prices - short_call, 0)
        + np.maximum(prices - long_call, 0)
    ) * quantity

    return pnl


# ---------------------------------------------------------
# SIDEBAR
# ---------------------------------------------------------

with st.sidebar:
    st.header("Settings")

    index = st.selectbox(
        "Underlying",
        ["NIFTY", "BANK NIFTY"],
        key="selected_index",
    )

    lot_size = st.number_input(
        "Lot Size",
        min_value=1,
        value=65,
        step=1,
        key="lot_size",
    )

    lots = st.number_input(
        "Number of Lots",
        min_value=1,
        value=1,
        step=1,
        key="number_of_lots",
    )

    st.caption("Market data: Yahoo Finance and NSE")


# ---------------------------------------------------------
# 1. MARKET REGIME ANALYSIS
# ---------------------------------------------------------

st.header("1. Market Regime Analysis")

if st.button("Analyse Market", type="primary"):

    # Clear previous analysis and payoff data.
    for key in [
        "market_snapshot",
        "market_recommendation",
        "option_chain_data",
        "iron_condor_data",
        "strategy_result",
        "payoff_prices",
        "payoff_pnl",
    ]:
        st.session_state.pop(key, None)

    try:
        with st.spinner("Analysing market..."):
            snapshot = analyse_market(index)
            recommendation = recommend_strategy(snapshot)

        st.session_state["market_snapshot"] = snapshot
        st.session_state["market_recommendation"] = recommendation

        # Automatically load option chain when an Iron Condor
        # is recommended.
        if recommendation["strategy"] == "Iron Condor":

            with st.spinner(
                "Iron Condor recommended. Automatically fetching NSE option chain..."
            ):
                (
                    calls,
                    puts,
                    expiries,
                    chain_spot,
                    pcr,
                    expiry,
                ) = get_nse_option_chain(index)

                if calls.empty or puts.empty:
                    raise ValueError("NSE returned an empty option chain.")

                st.session_state["option_chain_data"] = {
                    "calls": calls,
                    "puts": puts,
                    "expiries": expiries,
                    "spot": chain_spot,
                    "pcr": pcr,
                    "expiry": expiry,
                }

                ic_data = prepare_iron_condor(
                    calls,
                    puts,
                    chain_spot,
                )

                st.session_state["iron_condor_data"] = ic_data

                # Populate Section 3 with live option-chain values.
                for key, value in ic_data.items():
                    st.session_state[f"ic_{key}"] = value

                st.session_state["ic_ready"] = True

    except Exception as error:
        st.session_state["analysis_error"] = str(error)


# ---------------------------------------------------------
# DISPLAY MARKET ASSESSMENT
# ---------------------------------------------------------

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

    st.write(f"**{recommendation['strategy']}**")
    st.write(recommendation.get("structure", ""))
    st.caption(recommendation.get("reason", ""))

    if recommendation["strategy"] == "Iron Condor":
        st.success(
            "Iron Condor selected. Sections 2 and 3 have been "
            "automatically populated from the NSE option chain."
        )

    elif recommendation["strategy"] == "NO TRADE":
        st.warning(
            "No clear market setup. Avoid forcing a strategy."
        )


if "analysis_error" in st.session_state:
    st.error(
        "Market analysis or automatic option-chain loading failed: "
        + st.session_state["analysis_error"]
    )


# ---------------------------------------------------------
# 2. QUICK OPTION CHAIN
# ---------------------------------------------------------

st.divider()
st.header("2. NSE Option Chain")

if "option_chain_data" in st.session_state:

    chain = st.session_state["option_chain_data"]

    col1, col2, col3 = st.columns(3)

    col1.metric("Spot Price", f"{chain['spot']:,.2f}")
    col2.metric(
        "PCR (OI)",
        f"{chain['pcr']:.3f}"
        if chain["pcr"] is not None else "N/A",
    )
    col3.metric("Expiry", str(chain["expiry"]))

    tab1, tab2 = st.tabs(["Calls (CE)", "Puts (PE)"])

    with tab1:
        st.dataframe(
            chain["calls"],
            use_container_width=True,
            hide_index=True,
        )

    with tab2:
        st.dataframe(
            chain["puts"],
            use_container_width=True,
            hide_index=True,
        )

    st.caption(
        "Option-chain values are provider data and may be delayed or unavailable."
    )

else:
    st.info(
        "Run Market Analysis. If an Iron Condor is recommended, "
        "the NSE option chain will load automatically here."
    )

    if st.button("Load Option Chain Manually"):
        try:
            with st.spinner("Fetching NSE option chain..."):
                (
                    calls,
                    puts,
                    expiries,
                    spot,
                    pcr,
                    expiry,
                ) = get_nse_option_chain(index)

            st.session_state["option_chain_data"] = {
                "calls": calls,
                "puts": puts,
                "expiries": expiries,
                "spot": spot,
                "pcr": pcr,
                "expiry": expiry,
            }

            st.rerun()

        except Exception as error:
            st.error(f"Could not load option chain: {error}")


# ---------------------------------------------------------
# 3. PAYOFF CALCULATOR
# ---------------------------------------------------------

st.divider()
st.header("3. Strategy Payoff Calculator")

recommended_strategy = (
    st.session_state.get("market_recommendation", {}).get("strategy", "")
)

if recommended_strategy == "Iron Condor":

    st.subheader("Iron Condor — Automatically Populated")

    if "iron_condor_data" not in st.session_state:

        st.warning(
            "The market assessment recommends an Iron Condor, "
            "but option-chain data could not be converted into a valid "
            "four-leg structure. Refresh the option chain or check the premiums."
        )

    else:

        ic = st.session_state["iron_condor_data"]

        st.caption(
            "The four legs and premiums below are populated from the NSE "
            "option chain. You can adjust them before calculating."
        )

        st.markdown("**Put side — protective wing**")

        c1, c2 = st.columns(2)

        with c1:
            short_put = st.number_input(
                "Short Put Strike",
                min_value=1.0,
                key="ic_short_put",
            )

            short_put_premium = st.number_input(
                "Short Put Premium",
                min_value=0.0,
                key="ic_short_put_premium",
            )

        with c2:
            long_put = st.number_input(
                "Long Put Strike (Protective)",
                min_value=1.0,
                key="ic_long_put",
            )

            long_put_premium = st.number_input(
                "Long Put Premium",
                min_value=0.0,
                key="ic_long_put_premium",
            )

        st.markdown("**Call side — protective wing**")

        c1, c2 = st.columns(2)

        with c1:
            short_call = st.number_input(
                "Short Call Strike",
                min_value=1.0,
                key="ic_short_call",
            )

            short_call_premium = st.number_input(
                "Short Call Premium",
                min_value=0.0,
                key="ic_short_call_premium",
            )

        with c2:
            long_call = st.number_input(
                "Long Call Strike (Protective)",
                min_value=1.0,
                key="ic_long_call",
            )

            long_call_premium = st.number_input(
                "Long Call Premium",
                min_value=0.0,
                key="ic_long_call_premium",
            )

        put_credit = short_put_premium - long_put_premium
        call_credit = short_call_premium - long_call_premium

        put_width = short_put - long_put
        call_width = long_call - short_call

        st.divider()

        col1, col2, col3 = st.columns(3)

        col1.metric("Net Put Credit", f"₹{put_credit:.2f}")
        col2.metric("Net Call Credit", f"₹{call_credit:.2f}")
        col3.metric(
            "Total Credit",
            f"₹{put_credit + call_credit:.2f}",
        )

        if st.button("Calculate Iron Condor Payoff", type="primary"):

            try:
                if short_put <= long_put:
                    raise ValueError(
                        "Short Put must be above Long Put."
                    )

                if long_call <= short_call:
                    raise ValueError(
                        "Long Call must be above Short Call."
                    )

                if put_credit <= 0 or call_credit <= 0:
                    raise ValueError(
                        "Both spreads must have positive net credit."
                    )

                if put_credit >= put_width or call_credit >= call_width:
                    raise ValueError(
                        "Net credit must be smaller than each wing width."
                    )

                result = iron_condor_payoff(
                    put_credit,
                    call_credit,
                    put_width,
                    call_width,
                    int(lot_size),
                    int(lots),
                )

                spot = float(
                    st.session_state["option_chain_data"]["spot"]
                )

                prices = np.linspace(
                    max(0, short_put - 2 * put_width),
                    long_call + 2 * call_width,
                    300,
                )

                pnl = calculate_iron_condor_curve(
                    prices,
                    short_put,
                    long_put,
                    short_call,
                    long_call,
                    put_credit,
                    call_credit,
                    int(lot_size) * int(lots),
                )

                st.session_state["strategy_result"] = result
                st.session_state["payoff_prices"] = prices
                st.session_state["payoff_pnl"] = pnl

            except Exception as error:
                st.error(f"Payoff calculation failed: {error}")


elif recommended_strategy == "NO TRADE":

    st.warning(
        "The market assessment says NO TRADE. "
        "The payoff calculator is not preloaded with a strategy."
    )


else:

    st.info(
        "No Iron Condor recommendation is active. "
        "Run Market Analysis to load the current market assessment."
    )


# ---------------------------------------------------------
# PAYOFF RESULTS
# ---------------------------------------------------------

if "strategy_result" in st.session_state:

    result = st.session_state["strategy_result"]

    st.divider()
    st.subheader("Expiry Payoff Summary")

    col1, col2, col3 = st.columns(3)

    col1.metric(
        "Maximum Profit",
        f"₹{result['max_profit']:,.2f}",
    )

    col2.metric(
        "Maximum Loss",
        f"₹{result['max_loss']:,.2f}",
    )

    risk_reward = result.get("risk_reward")

    col3.metric(
        "Reward / Risk",
        f"{risk_reward:.2f}"
        if risk_reward is not None else "N/A",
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
        annotation_text="Break-even",
    )

    fig.update_layout(
        title="Iron Condor — Expiry Payoff",
        xaxis_title="Underlying Price at Expiry",
        yaxis_title="Profit / Loss (₹)",
        hovermode="x unified",
        height=500,
    )

    st.plotly_chart(fig, use_container_width=True)

    st.caption(
        "Theoretical expiry payoff only. Brokerage, taxes, slippage, "
        "early assignment and execution risk are excluded."
    )


# ---------------------------------------------------------
# FOOTER
# ---------------------------------------------------------

st.divider()

st.caption(
    "StockSignal | Experimental research tool. "
    "Verify market data and calculations independently."
)
