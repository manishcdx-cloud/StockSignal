from datetime import datetime, timedelta

import pandas as pd
import yfinance as yf


IST = "Asia/Kolkata"

STRATEGIES = [
    "Trade Guru Confluence",
    "Momentum + VWAP",
    "ORB 15min",
    "ORB 30min + VWAP",
    "Previous Day High/Low Breakout",
    "Narrow CPR Breakout",
    "Gap & Go",
    "RSI Divergence + BB Squeeze",
    "EMA Crossover (20/50)",
    "Supertrend",
    "MACD Crossover",
    "Volume Breakout",
]


def _to_ist(frame):
    if frame.index.tz is None:
        return frame.tz_localize("UTC").tz_convert(IST)
    return frame.tz_convert(IST)


def _calculate_atr(frame, period=14):
    if frame is None or len(frame) < period + 1:
        return None

    high_low = frame["High"] - frame["Low"]
    high_close = (frame["High"] - frame["Close"].shift()).abs()
    low_close = (frame["Low"] - frame["Close"].shift()).abs()

    true_range = pd.concat(
        [high_low, high_close, low_close],
        axis=1,
    ).max(axis=1)

    value = true_range.rolling(period).mean().iloc[-1]
    if pd.isna(value) or value <= 0:
        return None
    return float(value)


def _calculate_vwap(frame):
    if frame is None or frame.empty:
        return None

    volume = frame["Volume"].fillna(0)
    if volume.sum() <= 0:
        return None

    typical = (frame["High"] + frame["Low"] + frame["Close"]) / 3
    value = ((typical * volume).cumsum() / volume.cumsum()).iloc[-1]

    if pd.isna(value):
        return None
    return float(value)


def _calculate_rsi(close, period=14):
    delta = close.diff()
    gain = delta.where(delta > 0, 0).rolling(period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(period).mean()

    rs = gain / loss
    return (100 - (100 / (1 + rs))).replace(
        [float("inf"), float("-inf")],
        100,
    )


def _relative_volume(day_data, signal_index, prior_days):
    """
    Compares cumulative volume so far today with cumulative volume through
    the same bar number on previous sessions.
    """
    elapsed_bars = signal_index + 1
    current_volume = float(
        day_data["Volume"].iloc[:elapsed_bars].sum()
    )

    prior_cumulative_volumes = []
    for prior_day in prior_days:
        if len(prior_day) >= elapsed_bars:
            prior_cumulative_volumes.append(
                float(prior_day["Volume"].iloc[:elapsed_bars].sum())
            )

    if not prior_cumulative_volumes:
        return 0.0

    average = sum(prior_cumulative_volumes) / len(
        prior_cumulative_volumes
    )
    return current_volume / average if average > 0 else 0.0


def _higher_timeframe_bias(available_data, direction):
    """
    Builds the 15-minute view only from bars available at signal time.
    The current 15-minute candle may be incomplete but contains no future data.
    """
    if available_data is None or len(available_data) < 10:
        return False

    try:
        fifteen_minute = (
            available_data.resample("15min")
            .agg({
                "Open": "first",
                "High": "max",
                "Low": "min",
                "Close": "last",
                "Volume": "sum",
            })
            .dropna()
        )

        if len(fifteen_minute) < 5:
            return False

        ema9 = fifteen_minute["Close"].ewm(
            span=9,
            adjust=False,
        ).mean()
        ema21 = fifteen_minute["Close"].ewm(
            span=21,
            adjust=False,
        ).mean()
        close = float(fifteen_minute["Close"].iloc[-1])

        if direction == "BUY":
            return close > ema9.iloc[-1] and ema9.iloc[-1] >= ema21.iloc[-1]

        return close < ema9.iloc[-1] and ema9.iloc[-1] <= ema21.iloc[-1]
    except Exception:
        return False


def _supertrend_signal(frame, period=10, multiplier=3.0):
    if frame is None or len(frame) < period + 5:
        return None, None

    atr = _calculate_atr(frame, period)
    if atr is None:
        return None, None

    hl2 = (frame["High"] + frame["Low"]) / 2
    upper = hl2 + multiplier * atr
    lower = hl2 - multiplier * atr

    last = frame.iloc[-1]
    previous = frame.iloc[-2]

    if last["Close"] > upper.iloc[-1] and previous["Close"] <= upper.iloc[-2]:
        return "Supertrend Long", "BUY"

    if last["Close"] < lower.iloc[-1] and previous["Close"] >= lower.iloc[-2]:
        return "Supertrend Short", "SELL"

    return None, None


def _macd_signal(frame):
    if frame is None or len(frame) < 35:
        return None, None

    close = frame["Close"]
    macd = (
        close.ewm(span=12, adjust=False).mean()
        - close.ewm(span=26, adjust=False).mean()
    )
    signal = macd.ewm(span=9, adjust=False).mean()

    if macd.iloc[-1] > signal.iloc[-1] and macd.iloc[-2] <= signal.iloc[-2]:
        return "MACD Cross Long", "BUY"

    if macd.iloc[-1] < signal.iloc[-1] and macd.iloc[-2] >= signal.iloc[-2]:
        return "MACD Cross Short", "SELL"

    return None, None


def _rsi_bollinger_signal(frame):
    if frame is None or len(frame) < 30:
        return None, None

    close = frame["Close"]
    middle = close.rolling(20).mean()
    deviation = close.rolling(20).std()
    upper = middle + 2 * deviation
    lower = middle - 2 * deviation
    bandwidth = (upper - lower) / middle
    rsi = _calculate_rsi(close)

    if pd.isna(bandwidth.iloc[-1]) or pd.isna(rsi.iloc[-1]):
        return None, None

    average_bandwidth = bandwidth.tail(20).mean()
    is_squeeze = bandwidth.iloc[-1] < average_bandwidth * 0.7
    if not is_squeeze:
        return None, None

    bullish_divergence = (
        close.iloc[-1] < close.iloc[-2]
        and rsi.iloc[-1] > rsi.iloc[-2]
        and rsi.iloc[-1] < 40
    )
    bearish_divergence = (
        close.iloc[-1] > close.iloc[-2]
        and rsi.iloc[-1] < rsi.iloc[-2]
        and rsi.iloc[-1] > 60
    )

    if bullish_divergence:
        return "RSI Divergence + BB Squeeze Long", "BUY"
    if bearish_divergence:
        return "RSI Divergence + BB Squeeze Short", "SELL"

    return None, None


def _ema_crossover_signal(frame):
    if frame is None or len(frame) < 60:
        return None, None

    close = frame["Close"]
    ema20 = close.ewm(span=20, adjust=False).mean()
    ema50 = close.ewm(span=50, adjust=False).mean()

    bullish = (
        ema20.iloc[-2] <= ema50.iloc[-2]
        and ema20.iloc[-1] > ema50.iloc[-1]
        and close.iloc[-1] > ema20.iloc[-1]
    )
    bearish = (
        ema20.iloc[-2] >= ema50.iloc[-2]
        and ema20.iloc[-1] < ema50.iloc[-1]
        and close.iloc[-1] < ema20.iloc[-1]
    )

    if bullish:
        return "EMA 20/50 Crossover Long", "BUY"
    if bearish:
        return "EMA 20/50 Crossover Short", "SELL"

    return None, None


def _previous_session_levels(prior_days):
    if not prior_days:
        return None, None, None

    previous = prior_days[-1]
    return (
        float(previous["High"].max()),
        float(previous["Low"].min()),
        float(previous["Close"].iloc[-1]),
    )


def _opening_range(day_data, minutes):
    required_bars = minutes // 5
    if len(day_data) < required_bars:
        return None, None

    opening = day_data.iloc[:required_bars]
    return (
        float(opening["High"].max()),
        float(opening["Low"].min()),
    )


def _get_signal(
    strategy,
    history_to_signal,
    day_data,
    signal_index,
    prior_days,
    min_change,
):
    """
    Returns signal details using only data through the signal bar.
    history_to_signal must not include any later bars.
    """
    signal_day = day_data.iloc[:signal_index + 1]
    if signal_day.empty:
        return None

    ltp = float(signal_day["Close"].iloc[-1])
    open_price = float(day_data["Open"].iloc[0])

    if ltp <= 0 or open_price <= 0:
        return None

    change_pct = (ltp - open_price) / open_price * 100
    vwap = _calculate_vwap(signal_day)
    if vwap is None:
        return None

    above_vwap = ltp > vwap
    rel_volume = _relative_volume(day_data, signal_index, prior_days)
    previous_high, previous_low, previous_close = _previous_session_levels(
        prior_days
    )

    score = 0
    reasons = []
    direction = None
    signal = None

    or15_high, or15_low = _opening_range(day_data, 15)
    or30_high, or30_low = _opening_range(day_data, 30)

    # These rules mirror the scanner's setup definitions, with indicators
    # calculated only from history available at this point in the backtest.
    if strategy == "Trade Guru Confluence":
        if abs(change_pct) >= min_change:
            score += 2
            reasons.append("Momentum")

        if rel_volume > 2.0:
            score += 2
            reasons.append("High RelVol")
        elif rel_volume > 1.5:
            score += 1
            reasons.append("RelVol")

        if (
            (change_pct > 0 and above_vwap)
            or (change_pct < 0 and not above_vwap)
        ):
            score += 2
            reasons.append("VWAP")

        if or15_high is not None:
            if ltp > or15_high and above_vwap:
                score += 2
                reasons.append("ORB15")
            elif ltp < or15_low and not above_vwap:
                score += 2
                reasons.append("ORB15")

        if previous_high is not None:
            if ltp > previous_high and above_vwap:
                score += 1
                reasons.append("PDH Break")
            elif ltp < previous_low and not above_vwap:
                score += 1
                reasons.append("PDL Break")

        st_signal, _ = _supertrend_signal(signal_day)
        if st_signal:
            score += 1
            reasons.append("Supertrend")

        macd_signal, _ = _macd_signal(history_to_signal)
        if macd_signal:
            score += 1
            reasons.append("MACD")

        proposed_direction = "BUY" if change_pct > 0 else "SELL"
        if _higher_timeframe_bias(signal_day, proposed_direction):
            score += 2
            reasons.append("HTF")

        if score >= 8:
            direction = proposed_direction
            signal = " + ".join(reasons)

    elif strategy == "Momentum + VWAP":
        if abs(change_pct) >= min_change and rel_volume > 1.7:
            proposed_direction = "BUY" if change_pct > 0 else "SELL"
            matches_vwap = (
                proposed_direction == "BUY" and above_vwap
            ) or (
                proposed_direction == "SELL" and not above_vwap
            )

            if matches_vwap and _higher_timeframe_bias(
                signal_day,
                proposed_direction,
            ):
                direction = proposed_direction
                signal = "Momentum + VWAP + HTF"

    elif strategy in ("ORB 15min", "ORB 30min + VWAP"):
        minutes = 15 if strategy == "ORB 15min" else 30
        range_high, range_low = (
            (or15_high, or15_low)
            if minutes == 15
            else (or30_high, or30_low)
        )
        min_relative_volume = 1.6 if minutes == 15 else 1.8

        if range_high is not None and range_low is not None:
            if (
                ltp > range_high
                and above_vwap
                and rel_volume > min_relative_volume
                and _higher_timeframe_bias(signal_day, "BUY")
            ):
                direction = "BUY"
                signal = f"ORB {minutes} Long"
            elif (
                ltp < range_low
                and not above_vwap
                and rel_volume > min_relative_volume
                and _higher_timeframe_bias(signal_day, "SELL")
            ):
                direction = "SELL"
                signal = f"ORB {minutes} Short"

    elif strategy == "Previous Day High/Low Breakout":
        if previous_high is not None:
            if (
                ltp > previous_high
                and above_vwap
                and rel_volume > 1.5
                and _higher_timeframe_bias(signal_day, "BUY")
            ):
                direction = "BUY"
                signal = "PDH Breakout"
            elif (
                ltp < previous_low
                and not above_vwap
                and rel_volume > 1.5
                and _higher_timeframe_bias(signal_day, "SELL")
            ):
                direction = "SELL"
                signal = "PDL Breakout"

    elif strategy == "Narrow CPR Breakout":
        if prior_days:
            previous_day = prior_days[-1]
            high = float(previous_day["High"].max())
            low = float(previous_day["Low"].min())
            close = float(previous_day["Close"].iloc[-1])

            pivot = (high + low + close) / 3
            bc = (high + low) / 2
            tc = 2 * pivot - bc
            width_pct = abs(tc - bc) / ltp * 100

            if width_pct < 0.35:
                if ltp > max(bc, tc) and above_vwap and rel_volume > 1.5:
                    direction = "BUY"
                    signal = "Narrow CPR Upside Breakout"
                elif (
                    ltp < min(bc, tc)
                    and not above_vwap
                    and rel_volume > 1.5
                ):
                    direction = "SELL"
                    signal = "Narrow CPR Downside Breakout"

    elif strategy == "Gap & Go":
        if previous_close is not None and previous_close > 0:
            gap_pct = (open_price - previous_close) / previous_close * 100

            if (
                gap_pct >= 0.5
                and ltp > open_price
                and above_vwap
                and rel_volume > 1.8
            ):
                direction = "BUY"
                signal = "Gap & Go Long"
            elif (
                gap_pct <= -0.5
                and ltp < open_price
                and not above_vwap
                and rel_volume > 1.8
            ):
                direction = "SELL"
                signal = "Gap & Go Short"

    elif strategy == "RSI Divergence + BB Squeeze":
        signal, direction = _rsi_bollinger_signal(signal_day)

        if signal and direction:
            if not _higher_timeframe_bias(signal_day, direction):
                signal, direction = None, None
            elif direction == "BUY" and not above_vwap:
                signal, direction = None, None
            elif direction == "SELL" and above_vwap:
                signal, direction = None, None

    elif strategy == "EMA Crossover (20/50)":
        signal, direction = _ema_crossover_signal(history_to_signal)

        if signal and direction:
            if not _higher_timeframe_bias(signal_day, direction):
                signal, direction = None, None
            elif rel_volume < 1.2:
                signal, direction = None, None

    elif strategy == "Supertrend":
        signal, direction = _supertrend_signal(signal_day)

        if signal and direction:
            if (
                not _higher_timeframe_bias(signal_day, direction)
                or rel_volume < 1.4
            ):
                signal, direction = None, None

    elif strategy == "MACD Crossover":
        signal, direction = _macd_signal(history_to_signal)

        if signal and direction:
            if (
                not _higher_timeframe_bias(signal_day, direction)
                or rel_volume < 1.4
            ):
                signal, direction = None, None

    elif strategy == "Volume Breakout":
        if rel_volume > 2.2 and abs(change_pct) >= min_change:
            proposed_direction = "BUY" if change_pct > 0 else "SELL"
            matches_vwap = (
                proposed_direction == "BUY" and above_vwap
            ) or (
                proposed_direction == "SELL" and not above_vwap
            )

            if matches_vwap and _higher_timeframe_bias(
                signal_day,
                proposed_direction,
            ):
                direction = proposed_direction
                signal = "Volume Breakout"

    if not signal or not direction:
        return None

    atr = _calculate_atr(signal_day)
    if atr is None:
        atr = ltp * 0.008

    lookback = signal_day.tail(12)
    if direction == "BUY":
        structure = float(lookback["Low"].min())
        stop = min(ltp - atr * 1.6, structure - atr * 0.3)
        stop = max(stop, ltp * 0.975)
        stop = min(stop, ltp * 0.992)
        risk = ltp - stop
        target = ltp + risk * 2.0
    else:
        structure = float(lookback["High"].max())
        stop = max(ltp + atr * 1.6, structure + atr * 0.3)
        stop = min(stop, ltp * 1.025)
        stop = max(stop, ltp * 1.008)
        risk = stop - ltp
        target = ltp - risk * 2.0

    if risk <= 0 or target <= 0:
        return None

    return {
        "Direction": direction,
        "Signal": signal,
        "Score": score if strategy == "Trade Guru Confluence" else None,
        "Signal Close": ltp,
        "Stop": float(stop),
        "Target": float(target),
        "ATR": float(atr),
        "Rel Volume": float(rel_volume),
        "VWAP": float(vwap),
        "Change %": float(change_pct),
    }


def _slipped_fill(price, action, slippage_pct):
    """Apply adverse slippage for the actual buy/sell execution."""
    if action == "BUY":
        return price * (1 + slippage_pct / 100)
    return price * (1 - slippage_pct / 100)


def _simulate_exit(day_data, entry_index, direction, stop, target,
                   max_hold_bars, slippage_pct):
    """
    Check entry bar and later bars. If a bar hits both stop and target,
    assume the stop executes first (conservative assumption).
    """
    end_index = min(len(day_data), entry_index + max_hold_bars)

    for index in range(entry_index, end_index):
        row = day_data.iloc[index]
        open_price = float(row["Open"])
        high = float(row["High"])
        low = float(row["Low"])

        if direction == "BUY":
            if low <= stop:
                raw_exit = min(open_price, stop) if open_price < stop else stop
                return (
                    index,
                    _slipped_fill(raw_exit, "SELL", slippage_pct),
                    "STOP",
                )
            if high >= target:
                return (
                    index,
                    _slipped_fill(target, "SELL", slippage_pct),
                    "TARGET",
                )
        else:
            if high >= stop:
                raw_exit = max(open_price, stop) if open_price > stop else stop
                return (
                    index,
                    _slipped_fill(raw_exit, "BUY", slippage_pct),
                    "STOP",
                )
            if low <= target:
                return (
                    index,
                    _slipped_fill(target, "BUY", slippage_pct),
                    "TARGET",
                )

    last_index = end_index - 1
    raw_exit = float(day_data["Close"].iloc[last_index])
    exit_action = "SELL" if direction == "BUY" else "BUY"

    return (
        last_index,
        _slipped_fill(raw_exit, exit_action, slippage_pct),
        "TIME_EXIT",
    )


def _make_candidate(
    symbol,
    strategy,
    day_data,
    signal_index,
    signal_info,
    max_hold_bars,
    slippage_pct,
):
    entry_index = signal_index + 1
    if entry_index >= len(day_data):
        return None

    direction = signal_info["Direction"]
    raw_entry = float(day_data["Open"].iloc[entry_index])
    if raw_entry <= 0:
        return None

    entry_action = "BUY" if direction == "BUY" else "SELL"
    entry = _slipped_fill(raw_entry, entry_action, slippage_pct)

    # Keep the stop/target distances established from signal-time data.
    signal_close = signal_info["Signal Close"]
    stop_distance = abs(signal_close - signal_info["Stop"])
    target_distance = abs(signal_info["Target"] - signal_close)

    if stop_distance <= 0 or target_distance <= 0:
        return None

    if direction == "BUY":
        stop = entry - stop_distance
        target = entry + target_distance
    else:
        stop = entry + stop_distance
        target = entry - target_distance

    exit_index, exit_price, exit_type = _simulate_exit(
        day_data=day_data,
        entry_index=entry_index,
        direction=direction,
        stop=stop,
        target=target,
        max_hold_bars=max_hold_bars,
        slippage_pct=slippage_pct,
    )

    risk_per_share = abs(entry - stop)
    if risk_per_share <= 0:
        return None

    return {
        "Symbol": symbol,
        "Strategy": strategy,
        "Date": str(day_data.index[signal_index].date()),
        "Signal Time": day_data.index[signal_index],
        "Entry Time": day_data.index[entry_index],
        "Exit Time": day_data.index[exit_index],
        "Direction": direction,
        "Signal": signal_info["Signal"],
        "Score": signal_info["Score"],
        "Signal Close": signal_info["Signal Close"],
        "Entry": entry,
        "Exit": exit_price,
        "Stop": stop,
        "Target": target,
        "Risk Per Share": risk_per_share,
        "Rel Volume": signal_info["Rel Volume"],
        "VWAP": signal_info["VWAP"],
        "Change %": signal_info["Change %"],
        "ATR": signal_info["ATR"],
        "Exit Type": exit_type,
    }


def backtest_strategy(
    tickers,
    days=30,
    min_change=1.5,
    stop_pct=1.2,
    target_r=2.0,
    risk_pct=0.5,
    strategy="Trade Guru Confluence",
    slippage_pct=0.05,
    cost_pct=0.05,
    max_hold_bars=30,
    max_open_positions=6,
    max_portfolio_risk_pct=1.0,
    max_symbols=30,
):
    """
    Backtest one scanner strategy with Yahoo Finance 5-minute candles.

    Assumptions:
    - Signal calculated at a bar close; entry is next bar's open.
    - No future bars are used to calculate the signal.
    - Stop is considered hit before target if both are crossed in one bar.
    - One position per symbol per session.
    - Positions are sized using realized equity at entry.
    - Concurrent positions are limited by position count and open-risk cap.
    - cost_pct is an estimated cost per side, not a broker-specific fee model.
    """
    if strategy not in STRATEGIES:
        return {
            "error": (
                f"Unknown strategy: {strategy}. "
                f"Choose one of: {', '.join(STRATEGIES)}"
            )
        }, pd.DataFrame(), [100000.0]

    capital = 100000.0
    starting_capital = capital
    equity_curve = [capital]
    peak_equity = capital
    max_drawdown = 0.0
    errors = []

    end_date = datetime.now()
    start_date = end_date - timedelta(days=days + 25)
    symbols = list(tickers)[:max_symbols]

    candidates = []

    for ticker in symbols:
        symbol = str(ticker).replace(".NS", "").strip()
        if not symbol:
            continue

        try:
            history = yf.Ticker(f"{symbol}.NS").history(
                start=start_date.strftime("%Y-%m-%d"),
                end=(end_date + timedelta(days=1)).strftime("%Y-%m-%d"),
                interval="5m",
                auto_adjust=True,
            )

            if history is None or history.empty:
                continue

            history = _to_ist(history)
            required_columns = [
                "Open",
                "High",
                "Low",
                "Close",
                "Volume",
            ]

            if any(column not in history.columns for column in required_columns):
                continue

            history = history[required_columns].dropna()
            history = history[~history.index.duplicated(keep="last")]
            history = history.sort_index()

            if history.empty:
                continue

            history["Date"] = history.index.date
            dates = sorted(history["Date"].unique())
            selected_dates = dates[-days:]

            all_day_frames = {
                date: history[history["Date"] == date].drop(
                    columns=["Date"]
                ).copy()
                for date in dates
            }

            for date in selected_dates:
                day_data = all_day_frames[date]
                if len(day_data) < 20:
                    continue

                prior_dates = [prior for prior in dates if prior < date][-20:]
                prior_days = [
                    all_day_frames[prior]
                    for prior in prior_dates
                    if prior in all_day_frames
                ]

                # Need prior sessions to calculate relative volume.
                if not prior_days:
                    continue

                for signal_index in range(19, len(day_data) - 1):
                    signal_time = day_data.index[signal_index]

                    # Strictly limit indicators to data up to this signal bar.
                    history_to_signal = history.loc[
                        history.index <= signal_time,
                        required_columns,
                    ]

                    signal_info = _get_signal(
                        strategy=strategy,
                        history_to_signal=history_to_signal,
                        day_data=day_data,
                        signal_index=signal_index,
                        prior_days=prior_days,
                        min_change=min_change,
                    )

                    if signal_info is None:
                        continue

                    candidate = _make_candidate(
                        symbol=symbol,
                        strategy=strategy,
                        day_data=day_data,
                        signal_index=signal_index,
                        signal_info=signal_info,
                        max_hold_bars=max_hold_bars,
                        slippage_pct=slippage_pct,
                    )

                    if candidate is not None:
                        candidates.append(candidate)

                        # One setup per symbol per day, as in the original
                        # backtester. This keeps the first valid signal.
                        break

        except Exception as error:
            errors.append(f"{symbol}: {error}")

    if not candidates:
        message = "No trades generated for this strategy and date range."
        if errors:
            message += f" Data errors occurred for {len(errors)} symbols."
        return {"error": message}, pd.DataFrame(), equity_curve

    candidates.sort(
        key=lambda trade: (
            trade["Entry Time"],
            trade["Symbol"],
        )
    )

    active_positions = []
    completed_trades = []
    risk_per_trade = risk_pct / 100
    portfolio_risk_limit_pct = max_portfolio_risk_pct / 100

    def close_positions_through(timestamp):
        nonlocal capital, peak_equity, max_drawdown, equity_curve

        due = [
            position
            for position in active_positions
            if position["Exit Time"] <= timestamp
        ]
        due.sort(key=lambda position: position["Exit Time"])

        for position in due:
            active_positions.remove(position)

            direction = position["Direction"]
            entry = position["Entry"]
            exit_price = position["Exit"]
            quantity = position["Qty"]

            gross_pnl = (
                (exit_price - entry) * quantity
                if direction == "BUY"
                else (entry - exit_price) * quantity
            )

            estimated_cost = (
                entry * quantity * cost_pct / 100
                + exit_price * quantity * cost_pct / 100
            )
            pnl = gross_pnl - estimated_cost
            initial_risk = position["Risk Per Share"] * quantity
            r_multiple = pnl / initial_risk if initial_risk > 0 else 0.0

            position["Gross P&L"] = gross_pnl
            position["Costs"] = estimated_cost
            position["P&L"] = pnl
            position["R"] = r_multiple
            position["Result"] = "WIN" if pnl > 0 else "LOSS"

            capital += pnl
            equity_curve.append(capital)

            peak_equity = max(peak_equity, capital)
            drawdown = (
                (peak_equity - capital) / peak_equity * 100
                if peak_equity > 0
                else 0
            )
            max_drawdown = max(max_drawdown, drawdown)

            completed_trades.append(position)

    for candidate in candidates:
        close_positions_through(candidate["Entry Time"])

        if len(active_positions) >= max_open_positions:
            continue

        open_risk = sum(
            position["Risk Per Share"] * position["Qty"]
            for position in active_positions
        )
        risk_limit = capital * portfolio_risk_limit_pct
        trade_risk_budget = capital * risk_per_trade

        if open_risk >= risk_limit or trade_risk_budget <= 0:
            continue

        risk_per_share = candidate["Risk Per Share"]
        if risk_per_share <= 0:
            continue

        remaining_portfolio_risk = max(risk_limit - open_risk, 0)
        allocated_risk = min(
            trade_risk_budget,
            remaining_portfolio_risk,
        )

        quantity = int(allocated_risk / risk_per_share)
        if quantity <= 0:
            continue

        candidate["Qty"] = quantity
        active_positions.append(candidate)

    close_positions_through(pd.Timestamp.max.tz_localize(IST))

    if not completed_trades:
        return {
            "error": (
                "Signals were found, but no trades passed the "
                "portfolio risk and position limits."
            )
        }, pd.DataFrame(), equity_curve

    trades_df = pd.DataFrame(completed_trades).sort_values(
        "Entry Time"
    ).reset_index(drop=True)

    total_trades = len(trades_df)
    wins = int((trades_df["Result"] == "WIN").sum())
    win_rate = wins / total_trades * 100 if total_trades else 0.0

    gross_profit = float(
        trades_df.loc[trades_df["P&L"] > 0, "P&L"].sum()
    )
    gross_loss = abs(float(
        trades_df.loc[trades_df["P&L"] < 0, "P&L"].sum()
    ))

    if gross_loss > 0:
        profit_factor = gross_profit / gross_loss
    elif gross_profit > 0:
        profit_factor = float("inf")
    else:
        profit_factor = 0.0

    summary = {
        "Strategy": strategy,
        "Total Trades": total_trades,
        "Win Rate": f"{win_rate:.1f}%",
        "Average R": round(float(trades_df["R"].mean()), 3),
        "Expectancy": round(float(trades_df["P&L"].mean()), 2),
        "Total P&L": round(float(trades_df["P&L"].sum()), 2),
        "Final Equity": round(capital, 2),
        "Max Drawdown": f"{max_drawdown:.2f}%",
        "Profit Factor": (
            round(profit_factor, 2)
            if profit_factor != float("inf")
            else "Inf"
        ),
        "Starting Equity": starting_capital,
        "Symbols Requested": len(symbols),
        "Data Errors": len(errors),
    }

    return summary, trades_df, equity_curve