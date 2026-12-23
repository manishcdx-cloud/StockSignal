import time
from datetime import datetime

import pandas as pd
import pytz
import yfinance as yf


IST = pytz.timezone("Asia/Kolkata")


def is_early_session():
    """True during the first ~45 minutes after market open (until 10:00 IST)."""
    now = datetime.now(IST)
    market_open = now.replace(hour=9, minute=15, second=0, microsecond=0)
    early_cutoff = now.replace(hour=10, minute=0, second=0, microsecond=0)
    return market_open <= now < early_cutoff



def get_today_session(hist):
    if hist is None or hist.empty:
        return hist

    if hist.index.tz is None:
        hist = hist.tz_localize("UTC").tz_convert(IST)
    else:
        hist = hist.tz_convert(IST)

    today = datetime.now(IST).date()
    return hist[hist.index.date == today].copy()


def calculate_vwap(hist):
    if hist is None or hist.empty:
        return None

    hist = hist.copy()
    volume = hist["Volume"].fillna(0)
    if volume.sum() <= 0:
        return None

    typical = (
        hist["High"].astype(float)
        + hist["Low"].astype(float)
        + hist["Close"].astype(float)
    ) / 3

    cumulative = (typical * volume).cumsum() / volume.cumsum()
    value = cumulative.iloc[-1]

    if pd.isna(value):
        return None
    return float(value)


def calculate_atr(hist, period=14):
    if hist is None or len(hist) < 5:
        return None
    # Adaptive period: shorter early in the session
    effective_period = min(period, max(5, len(hist) - 1))
    if effective_period < 5:
        return None

    hist = hist.copy()
    high_low = hist["High"] - hist["Low"]
    high_close = (hist["High"] - hist["Close"].shift()).abs()
    low_close = (hist["Low"] - hist["Close"].shift()).abs()

    tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    atr = tr.rolling(effective_period).mean().iloc[-1]

    if pd.isna(atr) or atr <= 0:
        return None
    return float(atr)


def calculate_rsi(series, period=14):
    delta = series.diff()
    gain = delta.where(delta > 0, 0).rolling(period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(period).mean()

    rs = gain / loss
    rsi = 100 - (100 / (1 + rs))
    rsi = rsi.replace([float("inf"), float("-inf")], 100)
    return rsi


def get_opening_range(hist, minutes=15):
    candles = max(1, minutes // 5)

    if hist is None or len(hist) < candles:
        return None, None

    opening = hist.iloc[:candles]
    return (
        float(opening["High"].max()),
        float(opening["Low"].min()),
    )


def get_previous_day_levels(symbol):
    try:
        daily = yf.Ticker(f"{symbol}.NS").history(period="10d", interval="1d")
        if daily is None or len(daily) < 2:
            return None, None

        if daily.index.tz is None:
            daily = daily.tz_localize("UTC").tz_convert(IST)
        else:
            daily = daily.tz_convert(IST)

        previous = daily.iloc[-2]
        return float(previous["High"]), float(previous["Low"])
    except Exception:
        return None, None


def get_cpr(hist):
    if hist is None or hist.empty:
        return None

    high = float(hist["High"].iloc[-1])
    low = float(hist["Low"].iloc[-1])
    close = float(hist["Close"].iloc[-1])

    pivot = (high + low + close) / 3
    bc = (high + low) / 2
    tc = (pivot - bc) + pivot

    cpr_width = abs(tc - bc)
    return pivot, bc, tc, cpr_width


def calculate_relative_volume(today_hist, five_day_hist):
    if today_hist is None or today_hist.empty:
        return 0.0
    if five_day_hist is None or five_day_hist.empty:
        return 0.0

    elapsed = len(today_hist)
    cumulative_today = float(today_hist["Volume"].sum())

    if five_day_hist.index.tz is None:
        prior = five_day_hist.tz_localize("UTC").tz_convert(IST)
    else:
        prior = five_day_hist.tz_convert(IST)

    today = datetime.now(IST).date()
    prior = prior[prior.index.date != today]

    volumes = []
    for date in sorted(set(prior.index.date))[-20:]:
        day = prior[prior.index.date == date]
        if len(day) >= elapsed:
            volumes.append(float(day["Volume"].iloc[:elapsed].sum()))

    if not volumes:
        intraday_avg = today_hist["Volume"].mean()
        return float(cumulative_today / (intraday_avg * elapsed)) if intraday_avg > 0 else 0.0

    average = sum(volumes) / len(volumes)
    return float(cumulative_today / average) if average > 0 else 0.0


def higher_timeframe_bias(hist_5m, direction):
    if hist_5m is None or len(hist_5m) < 6:
        return False

    try:
        df15 = (
            hist_5m.resample("15min")
            .agg({
                "Open": "first",
                "High": "max",
                "Low": "min",
                "Close": "last",
                "Volume": "sum",
            })
            .dropna()
        )

        min_bars = 2 if is_early_session() else 5
        if len(df15) < min_bars:
            return False

        ema9 = df15["Close"].ewm(span=9, adjust=False).mean()
        ema21 = df15["Close"].ewm(span=21, adjust=False).mean()

        if direction == "BUY":
            return bool(
                df15["Close"].iloc[-1] > ema9.iloc[-1]
                and ema9.iloc[-1] >= ema21.iloc[-1]
            )

        return bool(
            df15["Close"].iloc[-1] < ema9.iloc[-1]
            and ema9.iloc[-1] <= ema21.iloc[-1]
        )
    except Exception:
        return False


def get_structure_stop(hist, direction, lookback=12):
    if hist is None or len(hist) < lookback:
        return None

    recent = hist.tail(lookback)

    if direction == "BUY":
        return float(recent["Low"].min())
    return float(recent["High"].max())


def calculate_best_stop(hist, entry, direction, atr_multiplier=1.6,
                        structure_lookback=12):
    if hist is None or len(hist) < 20:
        buffer = entry * 0.012
        return round(
            entry - buffer if direction == "BUY" else entry + buffer,
            2,
        )

    atr = calculate_atr(hist)
    if atr is None:
        atr = entry * 0.008

    structure = get_structure_stop(hist, direction, structure_lookback)

    if direction == "BUY":
        atr_stop = entry - atr * atr_multiplier
        structure_stop = (
            structure - atr * 0.3
            if structure is not None
            else atr_stop
        )
        stop = min(atr_stop, structure_stop)
        stop = max(stop, entry * 0.975)
        stop = min(stop, entry * 0.992)
    else:
        atr_stop = entry + atr * atr_multiplier
        structure_stop = (
            structure + atr * 0.3
            if structure is not None
            else atr_stop
        )
        stop = max(atr_stop, structure_stop)
        stop = min(stop, entry * 1.025)
        stop = max(stop, entry * 1.008)

    return round(float(stop), 2)


def calculate_target(entry, stop_price, direction, target_r=2.0):
    if direction == "BUY":
        risk = entry - stop_price
        if risk <= 0:
            return None
        return round(entry + risk * target_r, 2)

    risk = stop_price - entry
    if risk <= 0:
        return None
    return round(entry - risk * target_r, 2)


def strategy_supertrend(hist, period=10, multiplier=3.0):
    if hist is None or len(hist) < period + 5:
        return None, None

    df = hist.copy()
    hl2 = (df["High"] + df["Low"]) / 2
    atr = calculate_atr(df, period)
    if atr is None:
        return None, None

    df["Upper"] = hl2 + multiplier * atr
    df["Lower"] = hl2 - multiplier * atr

    last = df.iloc[-1]
    prev = df.iloc[-2]

    if last["Close"] > last["Upper"] and prev["Close"] <= prev["Upper"]:
        return "Supertrend Long", "BUY"
    if last["Close"] < last["Lower"] and prev["Close"] >= prev["Lower"]:
        return "Supertrend Short", "SELL"
    return None, None


def strategy_macd(hist):
    if hist is None or len(hist) < 35:
        return None, None

    close = hist["Close"]
    macd = close.ewm(span=12, adjust=False).mean() - close.ewm(
        span=26, adjust=False
    ).mean()
    signal = macd.ewm(span=9, adjust=False).mean()

    if macd.iloc[-1] > signal.iloc[-1] and macd.iloc[-2] <= signal.iloc[-2]:
        return "MACD Cross Long", "BUY"
    if macd.iloc[-1] < signal.iloc[-1] and macd.iloc[-2] >= signal.iloc[-2]:
        return "MACD Cross Short", "SELL"
    return None, None


def strategy_bollinger_rsi(hist):
    if hist is None or len(hist) < 30:
        return None, None

    df = hist.copy()
    sma = df["Close"].rolling(20).mean()
    std = df["Close"].rolling(20).std()
    df["Upper"] = sma + 2 * std
    df["Lower"] = sma - 2 * std
    df["Bandwidth"] = (df["Upper"] - df["Lower"]) / sma
    df["RSI"] = calculate_rsi(df["Close"], 14)

    if df[["Bandwidth", "RSI"]].iloc[-1].isna().any():
        return None, None

    avg_width = df["Bandwidth"].tail(20).mean()
    squeeze = df["Bandwidth"].iloc[-1] < avg_width * 0.7
    if not squeeze:
        return None, None

    last = df.iloc[-1]
    prev = df.iloc[-2]

    bullish_divergence = (
        last["Close"] < prev["Close"]
        and last["RSI"] > prev["RSI"]
        and last["RSI"] < 40
    )
    bearish_divergence = (
        last["Close"] > prev["Close"]
        and last["RSI"] < prev["RSI"]
        and last["RSI"] > 60
    )

    if bullish_divergence:
        return "RSI Divergence + BB Squeeze Long", "BUY"
    if bearish_divergence:
        return "RSI Divergence + BB Squeeze Short", "SELL"
    return None, None


def strategy_ema_crossover(hist):
    if hist is None or len(hist) < 60:
        return None, None

    ema20 = hist["Close"].ewm(span=20, adjust=False).mean()
    ema50 = hist["Close"].ewm(span=50, adjust=False).mean()

    bullish = (
        ema20.iloc[-2] <= ema50.iloc[-2]
        and ema20.iloc[-1] > ema50.iloc[-1]
        and hist["Close"].iloc[-1] > ema20.iloc[-1]
    )
    bearish = (
        ema20.iloc[-2] >= ema50.iloc[-2]
        and ema20.iloc[-1] < ema50.iloc[-1]
        and hist["Close"].iloc[-1] < ema20.iloc[-1]
    )

    if bullish:
        return "EMA 20/50 Crossover Long", "BUY"
    if bearish:
        return "EMA 20/50 Crossover Short", "SELL"
    return None, None


def validate_hist(hist, min_bars=None):
    if hist is None or hist.empty:
        return False
    if min_bars is None:
        min_bars = 4 if is_early_session() else 12
    if len(hist) < min_bars:
        return False
    if hist[["Open", "High", "Low", "Close", "Volume"]].isna().any().any():
        return False
    if (hist["Volume"].fillna(0) < 0).any():
        return False
    return True


def scan_stocks(tickers, strategy="Trade Guru Confluence", min_change=1.5,
                stop_pct=0.6):
    candidates = []
    max_tickers = len(tickers)

    for index, ticker in enumerate(tickers):
        try:
            symbol = str(ticker).replace(".NS", "").strip()
            if not symbol:
                continue

            data = yf.Ticker(f"{symbol}.NS")
            full_hist = data.history(period="5d", interval="5m")

            if not validate_hist(full_hist):
                continue

            if full_hist.index.tz is None:
                full_hist = full_hist.tz_localize("UTC").tz_convert(IST)
            else:
                full_hist = full_hist.tz_convert(IST)

            today_hist = get_today_session(full_hist)
            if not validate_hist(today_hist):
                continue

            ltp = float(today_hist["Close"].iloc[-1])
            open_p = float(today_hist["Open"].iloc[0])
            if ltp <= 0 or open_p <= 0:
                continue

            change_pct = (ltp - open_p) / open_p * 100
            rel_vol = calculate_relative_volume(today_hist, full_hist)

            vwap = calculate_vwap(today_hist)
            if vwap is None:
                continue

            above_vwap = ltp > vwap
            atr = calculate_atr(today_hist)

            if atr is not None:
                max_distance = 2.5 if is_early_session() else 1.8
                if abs(ltp - vwap) / atr > max_distance:
                    continue

            or_high, or_low = get_opening_range(today_hist, 15)
            pdh, pdl = get_previous_day_levels(symbol)

            signal = None
            direction = None
            score = 0
            reasons = []

            if strategy == "Trade Guru Confluence":
                if abs(change_pct) >= min_change:
                    score += 2
                    reasons.append("Momentum")

                if rel_vol > 2.0:
                    score += 2
                    reasons.append("High RelVol")
                elif rel_vol > 1.5:
                    score += 1
                    reasons.append("RelVol")

                if (
                    (change_pct > 0 and above_vwap)
                    or (change_pct < 0 and not above_vwap)
                ):
                    score += 2
                    reasons.append("VWAP")

                if or_high is not None:
                    if ltp > or_high and above_vwap:
                        score += 2
                        reasons.append("ORB15")
                    elif ltp < or_low and not above_vwap:
                        score += 2
                        reasons.append("ORB15")

                if pdh is not None:
                    if ltp > pdh and above_vwap:
                        score += 1
                        reasons.append("PDH Break")
                    elif pdl is not None and ltp < pdl and not above_vwap:
                        score += 1
                        reasons.append("PDL Break")

                st_sig, st_dir = strategy_supertrend(today_hist)
                if st_sig is not None:
                    score += 1
                    reasons.append("Supertrend")

                macd_sig, macd_dir = strategy_macd(full_hist)
                if macd_sig is not None:
                    score += 1
                    reasons.append("MACD")

                proposed_dir = "BUY" if change_pct > 0 else "SELL"
                if higher_timeframe_bias(today_hist, proposed_dir):
                    score += 2
                    reasons.append("HTF")

                if score >= 8:
                    signal = " + ".join(reasons)
                    direction = proposed_dir

            elif strategy == "Momentum + VWAP":
                if abs(change_pct) >= min_change and rel_vol > 1.7:
                    direction = "BUY" if change_pct > 0 else "SELL"
                    if (
                        (direction == "BUY" and above_vwap)
                        or (direction == "SELL" and not above_vwap)
                    ) and higher_timeframe_bias(today_hist, direction):
                        signal = "Momentum + VWAP + HTF"

            elif strategy == "ORB 15min":
                if or_high is not None and or_low is not None:
                    if (
                        ltp > or_high
                        and above_vwap
                        and rel_vol > 1.6
                        and higher_timeframe_bias(today_hist, "BUY")
                    ):
                        signal = "ORB 15 Long"
                        direction = "BUY"
                    elif (
                        ltp < or_low
                        and not above_vwap
                        and rel_vol > 1.6
                        and higher_timeframe_bias(today_hist, "SELL")
                    ):
                        signal = "ORB 15 Short"
                        direction = "SELL"

            elif strategy == "ORB 30min + VWAP":
                or_high, or_low = get_opening_range(today_hist, 30)
                if or_high is not None and or_low is not None:
                    if (
                        ltp > or_high
                        and above_vwap
                        and rel_vol > 1.8
                        and higher_timeframe_bias(today_hist, "BUY")
                    ):
                        signal = "ORB 30 Long"
                        direction = "BUY"
                    elif (
                        ltp < or_low
                        and not above_vwap
                        and rel_vol > 1.8
                        and higher_timeframe_bias(today_hist, "SELL")
                    ):
                        signal = "ORB 30 Short"
                        direction = "SELL"

            elif strategy == "Previous Day High/Low Breakout":
                vol_threshold = 1.2 if is_early_session() else 1.5
                if pdh is not None and pdl is not None:
                    if (
                        ltp > pdh
                        and above_vwap
                        and rel_vol > vol_threshold
                        and higher_timeframe_bias(today_hist, "BUY")
                    ):
                        signal = "PDH Breakout"
                        direction = "BUY"
                    elif (
                        ltp < pdl
                        and not above_vwap
                        and rel_vol > vol_threshold
                        and higher_timeframe_bias(today_hist, "SELL")
                    ):
                        signal = "PDL Breakout"
                        direction = "SELL"

            elif strategy == "Narrow CPR Breakout":
                cpr = get_cpr(today_hist)
                if cpr is not None:
                    pivot, bc, tc, width = cpr
                    width_pct = width / ltp * 100
                    if width_pct < 0.35:
                        if (
                            ltp > max(bc, tc)
                            and above_vwap
                            and rel_vol > 1.5
                        ):
                            signal = "Narrow CPR Upside Breakout"
                            direction = "BUY"
                        elif (
                            ltp < min(bc, tc)
                            and not above_vwap
                            and rel_vol > 1.5
                        ):
                            signal = "Narrow CPR Downside Breakout"
                            direction = "SELL"

            elif strategy == "Gap & Go":
                gap_pct = 0.0
                if len(full_hist) >= 75:
                    previous_close = float(full_hist.iloc[-75]["Close"])
                    gap_pct = (open_p - previous_close) / previous_close * 100

                if abs(gap_pct) >= 0.5:
                    if (
                        gap_pct > 0
                        and ltp > open_p
                        and above_vwap
                        and rel_vol > 1.8
                    ):
                        signal = "Gap & Go Long"
                        direction = "BUY"
                    elif (
                        gap_pct < 0
                        and ltp < open_p
                        and not above_vwap
                        and rel_vol > 1.8
                    ):
                        signal = "Gap & Go Short"
                        direction = "SELL"

            elif strategy == "RSI Divergence + BB Squeeze":
                signal, direction = strategy_bollinger_rsi(today_hist)
                if signal is not None:
                    if not higher_timeframe_bias(today_hist, direction):
                        signal = None
                        direction = None
                    if direction == "BUY" and not above_vwap:
                        signal = None
                        direction = None
                    if direction == "SELL" and above_vwap:
                        signal = None
                        direction = None

            elif strategy == "EMA Crossover (20/50)":
                signal, direction = strategy_ema_crossover(today_hist)
                if signal is not None:
                    if not higher_timeframe_bias(today_hist, direction):
                        signal = None
                        direction = None
                    elif rel_vol < 1.2:
                        signal = None
                        direction = None

            elif strategy == "Supertrend":
                signal, direction = strategy_supertrend(today_hist)
                if signal is not None:
                    if (
                        not higher_timeframe_bias(today_hist, direction)
                        or rel_vol < 1.4
                    ):
                        signal = None
                        direction = None

            elif strategy == "MACD Crossover":
                signal, direction = strategy_macd(today_hist)
                if signal is not None:
                    if (
                        not higher_timeframe_bias(today_hist, direction)
                        or rel_vol < 1.4
                    ):
                        signal = None
                        direction = None

            elif strategy == "Volume Breakout":
                if rel_vol > 2.2 and abs(change_pct) >= min_change:
                    direction = "BUY" if change_pct > 0 else "SELL"
                    if (
                        (direction == "BUY" and above_vwap)
                        or (direction == "SELL" and not above_vwap)
                    ) and higher_timeframe_bias(today_hist, direction):
                        signal = "Volume Breakout"

            if signal and direction:
                stop_price = calculate_best_stop(
                    today_hist,
                    entry=ltp,
                    direction=direction,
                )
                target_price = calculate_target(
                    ltp,
                    stop_price,
                    direction,
                    target_r=2.0,
                )

                if target_price is None:
                    continue

                risk_per_share = abs(ltp - stop_price)
                if risk_per_share <= 0:
                    continue

                candidates.append({
                    "Symbol": symbol,
                    "LTP": round(ltp, 2),
                    "Entry": round(ltp, 2),
                    "Stop Loss": stop_price,
                    "Target": target_price,
                    "Change %": round(change_pct, 2),
                    "Rel Volume": round(rel_vol, 2),
                    "VWAP": round(vwap, 2),
                    "ATR": round(atr, 2) if atr else None,
                    "Risk Per Share": round(risk_per_share, 2),
                    "Signal": signal,
                    "Direction": direction,
                    "Score": score if strategy == "Trade Guru Confluence" else None,
                    "Stop Method": "ATR+Structure",
                    "Data Time": today_hist.index[-1].strftime("%Y-%m-%d %H:%M:%S"),
                })

            if (index + 1) % 25 == 0:
                time.sleep(1)

        except Exception:
            continue

    df = pd.DataFrame(candidates)

    if df.empty:
        return df

    if "Score" in df.columns:
        df = df.sort_values(
            by=["Score", "Rel Volume"],
            ascending=[False, False],
            kind="stable",
        )
    else:
        df = df.sort_values(
            by=["Rel Volume"],
            ascending=[False],
            kind="stable",
        )

    return df.reset_index(drop=True)