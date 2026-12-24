import time
from datetime import datetime

import pandas as pd
import pytz
import yfinance as yf


IST = pytz.timezone("Asia/Kolkata")

# Strategy tags:
# intraday = pure intraday only
# swing    = pure swing only
# hybrid   = can work in both modes
STRATEGY_TAGS = {
    "Trade Guru Confluence": "hybrid",
    "Momentum + VWAP": "hybrid",
    "ORB 15min": "intraday",
    "ORB 30min + VWAP": "intraday",
    "Previous Day High/Low Breakout": "intraday",
    "Narrow CPR Breakout": "intraday",
    "Gap & Go": "intraday",
    "RSI Divergence + BB Squeeze": "hybrid",
    "EMA Crossover (20/50)": "hybrid",
    "Supertrend": "hybrid",
    "MACD Crossover": "hybrid",
    "Volume Breakout": "hybrid",
    "Swing EMA Stack + Relative Strength": "swing",
    "Swing Pullback to 20 EMA": "swing",
}

INTRADAY_STRATEGIES = [
    s for s, tag in STRATEGY_TAGS.items() if tag in ("intraday", "hybrid")
]
SWING_STRATEGIES = [
    s for s, tag in STRATEGY_TAGS.items() if tag in ("swing", "hybrid")
]
ALL_STRATEGIES = list(STRATEGY_TAGS.keys())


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


def get_opening_range(hist, minutes=15, bar_minutes=5):
    candles = max(1, minutes // bar_minutes)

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
        return (
            float(cumulative_today / (intraday_avg * elapsed))
            if intraday_avg > 0
            else 0.0
        )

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


def validate_hist(hist, min_bars=None, interval="5m"):
    if hist is None or hist.empty:
        return False

    if min_bars is None:
        if interval == "15m":
            min_bars = 2 if is_early_session() else 6
        else:
            min_bars = 4 if is_early_session() else 12

    if len(hist) < min_bars:
        return False

    if hist[["Open", "High", "Low", "Close", "Volume"]].isna().any().any():
        return False
    if (hist["Volume"].fillna(0) < 0).any():
        return False
    return True


# ---------------------------------------------------------------------------
# Daily swing helpers
# ---------------------------------------------------------------------------

def _prepare_daily_history(raw):
    if raw is None or raw.empty:
        return pd.DataFrame()

    df = raw.copy()

    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)

    required = ["Open", "High", "Low", "Close", "Volume"]
    if any(c not in df.columns for c in required):
        return pd.DataFrame()

    if df.index.tz is None:
        df.index = df.index.tz_localize("UTC").tz_convert(IST)
    else:
        df.index = df.index.tz_convert(IST)

    for col in required:
        df[col] = pd.to_numeric(df[col], errors="coerce")

    df = df.dropna(subset=["Open", "High", "Low", "Close"])
    df = df[(df["Close"] > 0) & (df["High"] >= df["Low"])]
    df = df[~df.index.duplicated(keep="last")].sort_index()
    df["Volume"] = df["Volume"].fillna(0).clip(lower=0)

    # Drop an incomplete current daily candle during market hours.
    now = datetime.now(IST)
    market_close_time = datetime.strptime("15:30", "%H:%M").time()
    if (
        not df.empty
        and df.index[-1].date() == now.date()
        and now.time() < market_close_time
    ):
        df = df.iloc[:-1]

    return df


def _daily_atr(df, period=14):
    if df is None or len(df) < 5:
        return pd.Series(dtype=float)

    high_low = df["High"] - df["Low"]
    high_close = (df["High"] - df["Close"].shift()).abs()
    low_close = (df["Low"] - df["Close"].shift()).abs()

    tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    return tr.rolling(period, min_periods=max(3, period // 2)).mean()


def _prepare_daily_features(df):
    out = df.copy()
    close = out["Close"].astype(float)

    out["EMA20"] = close.ewm(span=20, adjust=False).mean()
    out["EMA50"] = close.ewm(span=50, adjust=False).mean()
    out["EMA200"] = close.ewm(span=200, adjust=False).mean()
    out["ATR"] = _daily_atr(out, 14)
    out["RSI"] = calculate_rsi(close, 14)

    macd = (
        close.ewm(span=12, adjust=False).mean()
        - close.ewm(span=26, adjust=False).mean()
    )
    out["MACD"] = macd
    out["MACD_Signal"] = macd.ewm(span=9, adjust=False).mean()

    out["VolAvg20"] = out["Volume"].rolling(20, min_periods=5).mean()
    out["High20"] = out["High"].rolling(20, min_periods=10).max().shift(1)
    out["Low20"] = out["Low"].rolling(20, min_periods=10).min().shift(1)
    out["Ret5"] = close.pct_change(5) * 100
    out["Ret20"] = close.pct_change(20) * 100
    out["SwingLow10"] = out["Low"].rolling(10, min_periods=5).min()
    out["SwingHigh10"] = out["High"].rolling(10, min_periods=5).max()

    mid = close.rolling(20, min_periods=10).mean()
    sd = close.rolling(20, min_periods=10).std()
    out["BB_Width"] = (4 * sd / mid).replace(
        [float("inf"), float("-inf")], float("nan")
    )
    out["BB_Squeeze"] = (
        out["BB_Width"]
        < out["BB_Width"].rolling(20, min_periods=10).median() * 0.8
    )

    return out


def get_nifty_20d_return():
    try:
        hist = yf.Ticker("^NSEI").history(period="2mo", interval="1d")
        if hist is None or len(hist) < 21:
            return 0.0
        return float((hist["Close"].iloc[-1] / hist["Close"].iloc[-21] - 1) * 100)
    except Exception:
        return 0.0


def calculate_swing_stop(df, entry, direction, atr_multiplier=1.8,
                         structure_lookback=10):
    row = df.iloc[-1]
    atr = row.get("ATR")
    if pd.isna(atr) or atr is None or atr <= 0:
        atr = entry * 0.03

    recent = df.tail(structure_lookback)

    if direction == "BUY":
        atr_stop = entry - float(atr) * atr_multiplier
        structure = float(recent["Low"].min()) - float(atr) * 0.3
        stop = min(atr_stop, structure)
        stop = max(stop, entry * 0.92)  # max 8% swing risk
        stop = min(stop, entry * 0.98)  # min 2% swing risk
    else:
        atr_stop = entry + float(atr) * atr_multiplier
        structure = float(recent["High"].max()) + float(atr) * 0.3
        stop = max(atr_stop, structure)
        stop = min(stop, entry * 1.08)
        stop = max(stop, entry * 1.02)

    return round(float(stop), 2)


def _evaluate_swing_strategy(df, strategy, min_change, nifty_ret, target_r):
    if df is None or len(df) < 60:
        return None

    last = df.iloc[-1]
    prev = df.iloc[-2] if len(df) >= 2 else last

    if pd.isna(last["EMA20"]) or pd.isna(last["EMA50"]) or pd.isna(last["ATR"]):
        return None

    close = float(last["Close"])
    open_ = float(last["Open"])
    high = float(last["High"])
    low = float(last["Low"])

    ema20 = float(last["EMA20"])
    ema50 = float(last["EMA50"])
    ema200 = None if pd.isna(last["EMA200"]) else float(last["EMA200"])
    atr = float(last["ATR"])

    rsi = 50.0 if pd.isna(last["RSI"]) else float(last["RSI"])
    macd = 0.0 if pd.isna(last["MACD"]) else float(last["MACD"])
    macd_sig = (
        0.0 if pd.isna(last["MACD_Signal"]) else float(last["MACD_Signal"])
    )

    volavg = 0.0 if pd.isna(last["VolAvg20"]) else float(last["VolAvg20"])
    relvol = float(last["Volume"]) / volavg if volavg > 0 else 0.0

    ret5 = 0.0 if pd.isna(last["Ret5"]) else float(last["Ret5"])
    ret20 = 0.0 if pd.isna(last["Ret20"]) else float(last["Ret20"])
    rs = ret20 - float(nifty_ret or 0.0)

    direction = None
    signal = None
    score = None

    if strategy == "Swing EMA Stack + Relative Strength":
        if ema200 is not None:
            if (
                close > ema20 > ema50 > ema200
                and rs > 0
                and ret5 >= min_change
                and rsi > 50
                and relvol >= 1.1
            ):
                direction = "BUY"
                signal = "EMA Stack + RS Long"
                score = 8
            elif (
                close < ema20 < ema50 < ema200
                and rs < 0
                and ret5 <= -min_change
                and rsi < 50
                and relvol >= 1.1
            ):
                direction = "SELL"
                signal = "EMA Stack + RS Short"
                score = 8

    elif strategy == "Swing Pullback to 20 EMA":
        if ema200 is not None:
            near_ema20_buy = low <= ema20 * 1.015 and close >= ema20 * 0.99
            near_ema20_sell = high >= ema20 * 0.985 and close <= ema20 * 1.01

            if (
                close > ema20 > ema50 > ema200
                and close > ema50
                and near_ema20_buy
                and close > open_
                and rsi > 45
                and rs > -0.5
            ):
                direction = "BUY"
                signal = "20 EMA Pullback Long"
                score = 7
            elif (
                close < ema20 < ema50 < ema200
                and close < ema50
                and near_ema20_sell
                and close < open_
                and rsi < 55
                and rs < 0.5
            ):
                direction = "SELL"
                signal = "20 EMA Pullback Short"
                score = 7

    elif strategy == "Trade Guru Confluence":
        proposed = None
        if ema200 is not None:
            if close > ema20 > ema50 > ema200 and ret5 > 0:
                proposed = "BUY"
            elif close < ema20 < ema50 < ema200 and ret5 < 0:
                proposed = "SELL"

        if proposed:
            sc = 0
            if abs(ret5) >= min_change:
                sc += 1
            if relvol >= 1.5:
                sc += 2
            elif relvol >= 1.2:
                sc += 1
            if (proposed == "BUY" and rs > 0) or (
                proposed == "SELL" and rs < 0
            ):
                sc += 2
            if (proposed == "BUY" and rsi > 50) or (
                proposed == "SELL" and rsi < 50
            ):
                sc += 1
            if (proposed == "BUY" and macd > macd_sig) or (
                proposed == "SELL" and macd < macd_sig
            ):
                sc += 1
            if (
                proposed == "BUY"
                and not pd.isna(last["High20"])
                and close > float(last["High20"])
            ):
                sc += 1
            if (
                proposed == "SELL"
                and not pd.isna(last["Low20"])
                and close < float(last["Low20"])
            ):
                sc += 1

            if sc >= 6 and abs(ret5) >= min_change:
                direction = proposed
                signal = f"Daily Confluence ({sc}/9)"
                score = sc

    elif strategy == "Momentum + VWAP":
        trend_up = ema200 is None or ema20 >= ema50
        trend_down = ema200 is None or ema20 <= ema50
        if (
            ret5 >= min_change
            and close > ema20
            and trend_up
            and relvol >= 1.3
        ):
            direction = "BUY"
            signal = "Daily Momentum + 20 EMA Long"
        elif (
            ret5 <= -min_change
            and close < ema20
            and trend_down
            and relvol >= 1.3
        ):
            direction = "SELL"
            signal = "Daily Momentum + 20 EMA Short"

    elif strategy == "RSI Divergence + BB Squeeze":
        if len(df) >= 35:
            squeeze = bool(last.get("BB_Squeeze", False))
            prev_rsi = (
                50.0 if pd.isna(prev["RSI"]) else float(prev["RSI"])
            )
            if squeeze:
                if (
                    close < float(prev["Close"])
                    and rsi > prev_rsi
                    and rsi < 45
                    and (ema50 is None or close > ema50)
                ):
                    direction = "BUY"
                    signal = "Daily RSI Bullish Divergence + BB Squeeze"
                elif (
                    close > float(prev["Close"])
                    and rsi < prev_rsi
                    and rsi > 55
                    and (ema50 is None or close < ema50)
                ):
                    direction = "SELL"
                    signal = "Daily RSI Bearish Divergence + BB Squeeze"

    elif strategy == "EMA Crossover (20/50)":
        prev_ema20 = (
            float("nan")
            if pd.isna(prev["EMA20"])
            else float(prev["EMA20"])
        )
        prev_ema50 = (
            float("nan")
            if pd.isna(prev["EMA50"])
            else float(prev["EMA50"])
        )
        if not pd.isna(prev_ema20) and not pd.isna(prev_ema50):
            if (
                prev_ema20 <= prev_ema50
                and ema20 > ema50
                and close > ema20
            ):
                direction = "BUY"
                signal = "Daily EMA 20/50 Bullish Crossover"
            elif (
                prev_ema20 >= prev_ema50
                and ema20 < ema50
                and close < ema20
            ):
                direction = "SELL"
                signal = "Daily EMA 20/50 Bearish Crossover"

    elif strategy == "Supertrend":
        if len(df) >= 2:
            hl2 = (float(last["High"]) + float(last["Low"])) / 2
            prev_hl2 = (float(prev["High"]) + float(prev["Low"])) / 2
            prev_atr = (
                atr if pd.isna(prev["ATR"]) else float(prev["ATR"])
            )
            upper = hl2 + 3 * atr
            prev_upper = prev_hl2 + 3 * prev_atr
            lower = hl2 - 3 * atr
            prev_lower = prev_hl2 - 3 * prev_atr

            if close > upper and float(prev["Close"]) <= prev_upper:
                direction = "BUY"
                signal = "Daily Supertrend Bullish Flip"
            elif close < lower and float(prev["Close"]) >= prev_lower:
                direction = "SELL"
                signal = "Daily Supertrend Bearish Flip"

    elif strategy == "MACD Crossover":
        if len(df) >= 2 and not pd.isna(prev["MACD"]) and not pd.isna(prev["MACD_Signal"]):
            prev_macd = float(prev["MACD"])
            prev_sig = float(prev["MACD_Signal"])
            if prev_macd <= prev_sig and macd > macd_sig:
                direction = "BUY"
                signal = "Daily MACD Bullish Crossover"
            elif prev_macd >= prev_sig and macd < macd_sig:
                direction = "SELL"
                signal = "Daily MACD Bearish Crossover"

    elif strategy == "Volume Breakout":
        if relvol >= 1.8 and abs(ret5) >= min_change:
            if ret5 > 0 and close > ema20:
                direction = "BUY"
                signal = "Daily Volume Breakout Long"
            elif ret5 < 0 and close < ema20:
                direction = "SELL"
                signal = "Daily Volume Breakout Short"

    if not direction or not signal:
        return None

    stop = calculate_swing_stop(df, close, direction)
    target = calculate_target(close, stop, direction, target_r=float(target_r))

    if target is None:
        return None

    risk = abs(close - stop)
    if risk <= 0:
        return None

    return {
        "Entry": round(close, 2),
        "Stop Loss": stop,
        "Target": target,
        "Direction": direction,
        "Signal": signal,
        "Score": score,
        "ATR": round(atr, 2),
        "Rel Volume": round(relvol, 2),
        "Change %": round(ret5, 2),
        "RS": round(rs, 2),
        "Risk Per Share": round(risk, 2),
    }


# ---------------------------------------------------------------------------
# Intraday scan
# ---------------------------------------------------------------------------

def scan_stocks(tickers, strategy="Trade Guru Confluence", min_change=1.5,
                stop_pct=0.6, interval="5m"):
    if strategy not in INTRADAY_STRATEGIES:
        return pd.DataFrame()

    candidates = []
    bar_minutes = 15 if interval == "15m" else 5

    for index, ticker in enumerate(tickers):
        try:
            symbol = str(ticker).replace(".NS", "").strip()
            if not symbol:
                continue

            data = yf.Ticker(f"{symbol}.NS")
            period = "5d" if interval == "5m" else "10d"
            full_hist = data.history(period=period, interval=interval)

            if not validate_hist(full_hist, interval=interval):
                continue

            if full_hist.index.tz is None:
                full_hist = full_hist.tz_localize("UTC").tz_convert(IST)
            else:
                full_hist = full_hist.tz_convert(IST)

            today_hist = get_today_session(full_hist)
            if not validate_hist(today_hist, interval=interval):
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

            or_high, or_low = get_opening_range(
                today_hist, 15, bar_minutes
            )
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
                or_high, or_low = get_opening_range(
                    today_hist, 30, bar_minutes
                )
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
                    gap_pct = (
                        (open_p - previous_close) / previous_close * 100
                    )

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
                    "Stop Method": "ATR+Structure (Intraday)",
                    "Data Time": today_hist.index[-1].strftime("%Y-%m-%d %H:%M:%S"),
                    "Mode": "Intraday",
                    "Timeframe": interval,
                    "Target R": 2.0,
                })

            if (index + 1) % 25 == 0:
                time.sleep(1)

        except Exception:
            continue

    df = pd.DataFrame(candidates)
    if df.empty:
        return df

    if "Score" in df.columns and df["Score"].notna().any():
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


# ---------------------------------------------------------------------------
# Swing scan
# ---------------------------------------------------------------------------

def scan_swing_stocks(tickers, strategy="Swing EMA Stack + Relative Strength",
                      min_change=2.0, target_r=2.5):
    if strategy not in SWING_STRATEGIES:
        return pd.DataFrame()

    candidates = []
    nifty_ret = get_nifty_20d_return()

    for index, ticker in enumerate(tickers):
        try:
            symbol = str(ticker).replace(".NS", "").strip()
            if not symbol:
                continue

            raw = yf.Ticker(f"{symbol}.NS").history(
                period="2y",
                interval="1d",
                auto_adjust=True,
                actions=False,
            )
            hist = _prepare_daily_history(raw)
            if hist is None or len(hist) < 60:
                continue

            features = _prepare_daily_features(hist)
            info = _evaluate_swing_strategy(
                features,
                strategy=strategy,
                min_change=float(min_change),
                nifty_ret=nifty_ret,
                target_r=float(target_r),
            )

            if info is not None:
                candidates.append({
                    "Symbol": symbol,
                    "LTP": info["Entry"],
                    "Entry": info["Entry"],
                    "Stop Loss": info["Stop Loss"],
                    "Target": info["Target"],
                    "Change %": info["Change %"],
                    "Rel Volume": info["Rel Volume"],
                    "VWAP": None,
                    "ATR": info["ATR"],
                    "Risk Per Share": info["Risk Per Share"],
                    "Signal": info["Signal"],
                    "Direction": info["Direction"],
                    "Score": info["Score"],
                    "Stop Method": "Daily ATR+Structure (2%-8%)",
                    "Data Time": features.index[-1].strftime("%Y-%m-%d %H:%M:%S"),
                    "Mode": "Swing",
                    "Timeframe": "1d",
                    "Target R": target_r,
                    "RS vs Nifty": info.get("RS", 0.0),
                })

            if (index + 1) % 25 == 0:
                time.sleep(1)

        except Exception:
            continue

    df = pd.DataFrame(candidates)
    if df.empty:
        return df

    if "Score" in df.columns and df["Score"].notna().any():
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