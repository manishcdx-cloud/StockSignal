
import streamlit as st

from options_engine import (
    analyse_market,
    recommend_strategy,
    credit_spread_payoff,
    debit_spread_payoff,
    iron_condor_payoff,
)


# ---------------------------------------------------------
# PAGE CONFIGURATION
# ---------------------------------------------------------

st.set_page_config(
    page_title="Options Strategy | StockSignal",
    page_icon="📊",
    layout="wide",
)

st.title("📊 Options Strategy")
st.caption(
    "Market regime analysis and defined-risk options strategy research"
)

st.warning(
    "Research and paper-trading tool only. "
    "This page does not fetch live NSE option-chain premiums "
    "or execute trades. Verify all prices, lot sizes and contract "
    "specifications with your broker before trading."
)


# ---------------------------------------------------------
# SIDEBAR SETTINGS
# ---------------------------------------------------------

st.sidebar.header("Strategy Settings")

index = st.sidebar.selectbox(
    "Select Index",
    ["NIFTY", "BANK NIFTY"],
)

capital = st.sidebar.number_input(
    "Available Capital (₹)",
    min_value=1000.0,
    value=100000.0,
    step=5000.0,
)

risk_pct = st.sidebar.slider(
    "Maximum Risk Per Trade (%)",
    min_value=0.1,
    max_value=1.0,
    value=0.5,
    step=0.1,
)

lot_size = st.sidebar.number_input(
    "Current Exchange Lot Size",
    min_value=1,
    value=65 if index == "NIFTY" else 30,
    step=1,
    help=(
        "Verify the current lot size with NSE or your broker. "
        "Do not rely on the default value."
    ),
)

lots = st.sidebar.number_input(
    "Number of Lots",
    min_value=1,
    value=1,
    step=1,
)

risk_budget = capital * risk_pct / 100

st.sidebar.divider()

st.sidebar.metric(
    "Maximum Risk Budget",
    f"₹{risk_budget:,.2f}",
)


# ---------------------------------------------------------
# MARKET ANALYSIS
# ---------------------------------------------------------

st.header("1. Market Regime Analysis")

if st.button("🔍 Analyse Market", type="primary"):

    try:
        with st.spinner("Fetching index data and analysing market..."):
            snapshot = analyse_market(index)

            recommendation = recommend_strategy(snapshot)

            st.session_state["options_snapshot"] = snapshot
            st.session_state["options_recommendation"] = recommendation

    except Exception as error:
        st.error(f"Market analysis failed: {error}")


snapshot = st.session_state.get("options_snapshot")
recommendation = st.session_state.get("options_recommendation")


if snapshot is not None:

    st.subheader(f"{snapshot.index} Market Overview")

    col1, col2, col3, col4 = st.columns(4)

    col1.metric(
        "Index Level",
        f"{snapshot.last:,.2f}",
    )

    col2.metric(
        "EMA 20",
        f"{snapshot.ema20:,.2f}",
    )

    col3.metric(
        "EMA 50",
        f"{snapshot.ema50:,.2f}",
    )

    col4.metric(
        "RSI",
        f"{snapshot.rsi:.2f}",
    )

    col5, col6 = st.columns(2)

    col5.metric(
        "ATR %",
        f"{snapshot.atr_pct:.2f}%",
    )

    col6.metric(
        "Bollinger Band Width",
        f"{snapshot.bb_width_pct:.2f}%",
    )

    st.divider()

    st.subheader("Market Assessment")

    regime_col, bias_col = st.columns(2)

    regime_col.metric(
        "Market Regime",
        snapshot.regime,
    )

    bias_col.metric(
        "Market Bias",
        snapshot.bias,
    )

    st.info(snapshot.rationale)

    st.subheader("Strategy Recommendation")

    st.write(f"**Strategy:** {recommendation['strategy']}")

    st.write(f"**Structure:** {recommendation['structure']}")

    st.write(f"**Status:** {recommendation['status']}")

    st.write(f"**Reason:** {recommendation['reason']}")

    if snapshot.bias in ["UNSTABLE", "UNCLEAR"]:
        st.error(
            "NO TRADE: Market conditions are not sufficiently clear. "
            "Wait for a better setup."
        )

    else:
        st.success(
            "A potential strategy has been identified. "
            "Validate strikes, premiums, liquidity and expiry "
            "before considering any paper trade."
        )

else:

    st.info(
        "Click 'Analyse Market' to view the latest available "
        "underlying index analysis."
    )


# ---------------------------------------------------------
# PAYOFF CALCULATORS
# ---------------------------------------------------------

st.divider()

st.header("2. Options Payoff Calculator")

st.caption(
    "Enter option premiums and strike distances manually. "
    "Calculations exclude brokerage, taxes, slippage and other costs."
)

strategy_type = st.selectbox(
    "Select Strategy",
    [
        "Credit Spread",
        "Debit Spread",
        "Iron Condor",
    ],
)


# ---------------------------------------------------------
# CREDIT SPREAD
# ---------------------------------------------------------

if strategy_type == "Credit Spread":

    st.subheader("Credit Spread Calculator")

    st.write(
        "For a credit spread, enter the premium received "
        "for the short option and the premium paid for the "
        "protective long option."
    )

    col1, col2, col3 = st.columns(3)

    short_premium = col1.number_input(
        "Short Option Premium",
        min_value=0.0,
        value=100.0,
        step=1.0,
    )

    long_premium = col2.number_input(
        "Long Option Premium",
        min_value=0.0,
        value=40.0,
        step=1.0,
    )

    width = col3.number_input(
        "Spread Width (Points)",
        min_value=1.0,
        value=200.0,
        step=10.0,
    )

    if st.button("Calculate Credit Spread"):

        try:
            result = credit_spread_payoff(
                short_premium=short_premium,
                long_premium=long_premium,
                width=width,
                lot_size=int(lot_size),
                lots=int(lots),
            )

            st.session_state["options_payoff"] = result
            st.session_state["options_strategy_type"] = strategy_type

        except Exception as error:
            st.error(str(error))


# ---------------------------------------------------------
# DEBIT SPREAD
# ---------------------------------------------------------

elif strategy_type == "Debit Spread":

    st.subheader("Debit Spread Calculator")

    st.write(
        "Enter the premium paid for the long option and "
        "the premium received for the short option."
    )

    col1, col2, col3 = st.columns(3)

    long_premium = col1.number_input(
        "Long Option Premium",
        min_value=0.0,
        value=100.0,
        step=1.0,
    )

    short_premium = col2.number_input(
        "Short Option Premium",
        min_value=0.0,
        value=40.0,
        step=1.0,
    )

    width = col3.number_input(
        "Spread Width (Points)",
        min_value=1.0,
        value=200.0,
        step=10.0,
    )

    if st.button("Calculate Debit Spread"):

        try:
            result = debit_spread_payoff(
                long_premium=long_premium,
                short_premium=short_premium,
                width=width,
                lot_size=int(lot_size),
                lots=int(lots),
            )

            st.session_state["options_payoff"] = result
            st.session_state["options_strategy_type"] = strategy_type

        except Exception as error:
            st.error(str(error))


# ---------------------------------------------------------
# IRON CONDOR
# ---------------------------------------------------------

elif strategy_type == "Iron Condor":

    st.subheader("Iron Condor Calculator")

    st.write(
        "Enter the net credit for the put spread and call spread, "
        "along with their respective wing widths."
    )

    col1, col2 = st.columns(2)

    with col1:
        st.markdown("**Put Credit Spread**")

        put_credit = st.number_input(
            "Put Spread Net Credit",
            min_value=0.0,
            value=40.0,
            step=1.0,
        )

        put_width = st.number_input(
            "Put Wing Width",
            min_value=1.0,
            value=200.0,
            step=10.0,
        )

    with col2:
        st.markdown("**Call Credit Spread**")

        call_credit = st.number_input(
            "Call Spread Net Credit",
            min_value=0.0,
            value=40.0,
            step=1.0,
        )

        call_width = st.number_input(
            "Call Wing Width",
            min_value=1.0,
            value=200.0,
            step=10.0,
        )

    if st.button("Calculate Iron Condor"):

        try:
            result = iron_condor_payoff(
                put_credit=put_credit,
                call_credit=call_credit,
                put_width=put_width,
                call_width=call_width,
                lot_size=int(lot_size),
                lots=int(lots),
            )

            st.session_state["options_payoff"] = result
            st.session_state["options_strategy_type"] = strategy_type

        except Exception as error:
            st.error(str(error))


# ---------------------------------------------------------
# DISPLAY PAYOFF AND RISK CHECK
# ---------------------------------------------------------

st.divider()

st.header("3. Risk and Reward Assessment")

payoff = st.session_state.get("options_payoff")
saved_strategy = st.session_state.get("options_strategy_type")

if payoff is not None:

    if saved_strategy == strategy_type:

        max_profit = payoff["max_profit"]
        max_loss = payoff["max_loss"]

        col1, col2, col3 = st.columns(3)

        col1.metric(
            "Maximum Profit",
            f"₹{max_profit:,.2f}",
        )

        col2.metric(
            "Maximum Loss",
            f"₹{max_loss:,.2f}",
        )

        col3.metric(
            "Risk / Reward",
            (
                f"1 : {max_profit / max_loss:.2f}"
                if max_loss > 0
                else "N/A"
            ),
        )

        st.write(
            f"**Total Quantity:** {payoff['quantity']}"
        )

        st.write(
            f"**Risk Budget:** ₹{risk_budget:,.2f}"
        )

        if max_loss > risk_budget:

            st.error(
                "RISK LIMIT EXCEEDED: Maximum possible loss "
                "is greater than your configured risk budget. "
                "Do not proceed with this position."
            )

        else:

            st.success(
                "The calculated maximum loss is within your "
                "configured risk budget, before transaction costs."
            )

        if max_profit / max_loss < 1.5:

            st.warning(
                "Risk/reward is below your preferred 1:1.5 threshold. "
                "Consider skipping this setup."
            )

        st.caption(
            "This is the theoretical expiry payoff for the entered "
            "spread structure. Actual execution results can differ."
        )

    else:

        st.info(
            "Calculate the selected strategy to see its risk and reward."
        )

else:

    st.info(
        "Enter your spread details and click Calculate to view "
        "maximum profit, maximum loss and risk/reward."
    )


# ---------------------------------------------------------
# PRE-TRADE CHECKLIST
# ---------------------------------------------------------

st.divider()

st.header("4. Pre-Trade Checklist")

st.write(
    "Complete these checks before considering any options trade."
)

check_market = st.checkbox(
    "Market direction and broader trend are aligned."
)

check_levels = st.checkbox(
    "Important support and resistance levels are identified."
)

check_liquidity = st.checkbox(
    "Both option legs have sufficient liquidity and acceptable spreads."
)

check_expiry = st.checkbox(
    "Expiry, strike selection and current lot size are verified."
)

check_risk = st.checkbox(
    "Maximum loss is within my risk budget."
)

check_costs = st.checkbox(
    "Brokerage, taxes, slippage and other costs are considered."
)

all_checks = all([
    check_market,
    check_levels,
    check_liquidity,
    check_expiry,
    check_risk,
    check_costs,
])

if all_checks:

    st.success(
        "Checklist completed. This does not guarantee a profitable trade."
    )

else:

    st.warning(
        "Checklist incomplete. Do not consider a trade until "
        "all relevant checks are completed."
    )


# ---------------------------------------------------------
# FINAL DISCLAIMER
# ---------------------------------------------------------

st.divider()

st.caption(
    "StockSignal Options Strategy is an experimental research module. "
    "Market regime classification uses historical underlying index data "
    "and heuristic thresholds. It is not a validated predictive model. "
    "No live option-chain data, execution, or guaranteed trading signals "
    "are provided."
)

if recommendation and recommendation["strategy"] != "NO TRADE":
    st.subheader("Auto-Suggested Strikes (from NSE Chain)")
    try:
        calls, puts, expiries, spot, pcr, expiry = get_nse_option_chain(index)
        st.caption(f"Using expiry: {expiry} | Spot: {spot:,.0f} | PCR: {pcr:.2f if pcr else 'N/A'}")

        if "Bull Put" in recommendation["strategy"]:
            suggestion = suggest_credit_spread(puts, spot, "PUT", otm_strikes=1, width=100)
        elif "Bear Call" in recommendation["strategy"]:
            suggestion = suggest_credit_spread(calls, spot, "CALL", otm_strikes=1, width=100)
        else:
            suggestion = None

        if suggestion:
            st.json(suggestion)
            # You can also set session state so the calculator below is pre-filled
            st.session_state["suggested"] = suggestion
        else:
            st.info("Could not generate suggestion with current chain data.")
    except Exception as e:
        st.warning(f"NSE chain suggestion failed: {e}")
