import pandas as pd
import numpy as np
from datetime import datetime
import pytz

IST = pytz.timezone("Asia/Kolkata")


def calculate_vwap(df):
    typical = (df["High"] + df["Low"] + df["Close"]) / 3
    vol = df["Volume"].replace(0, np.nan)
    return (typical * vol).cumsum() / vol.cumsum()


def calculate_rsi(series, period=14):
    delta = series.diff()
    gain = delta.where(delta > 0, 0).rolling(window=period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
    rs = gain / loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def is_good_time():
    """Avoid first 15 min and last 25 min of the session."""
    now = datetime.now(IST)
    t = now.time()
    return datetime.strptime("09:30", "%H:%M").time() <= t <= datetime.strptime("15:05", "%H:%M").time()


def higher_tf_aligned(df, direction):
    """Simple higher-timeframe bias using EMA stack on the same data."""
    if len(df) < 30:
        return False
    close = df["Close"]
    ema9 = close.ewm(span=9, adjust=False).mean().iloc[-1]
    ema21 = close.ewm(span=21, adjust=False).mean().iloc[-1]
    if direction == "BUY":
        return ema9 > ema21 and close.iloc[-1] > ema21
    return ema9 < ema21 and close.iloc[-1] < ema21


def get_quality_score(df):
    """Tightened VWAP Momentum strategy — only high-confluence setups."""
    if df is None or len(df) < 25 or not is_good_time():
        return None

    df = df.copy()
    df["VWAP"] = calculate_vwap(df)
    last = df.iloc[-1]
    prev = df.iloc[-2]

    direction = "BUY" if last["Close"] > last["VWAP"] else "SELL"
    if last["Close"] == last["VWAP"]:
        return None

    # Require higher-timeframe alignment
    if not higher_tf_aligned(df, direction):
        return None

    score = 0
    if direction == "BUY":
        score += 3
    else:
        score += 3

    # Momentum confirmation
    if (direction == "BUY" and last["Close"] > prev["Close"]) or \
       (direction == "SELL" and last["Close"] < prev["Close"]):
        score += 2

    # Stronger volume filter
    avg_vol = df["Volume"].tail(10).mean()
    if last["Volume"] > avg_vol * 1.5:
        score += 3
    elif last["Volume"] > avg_vol * 1.2:
        score += 1
    else:
        return None  # reject weak volume

    # Price location
    recent_high = df["High"].tail(20).max()
    recent_low = df["Low"].tail(20).min()
    if direction == "BUY" and last["Close"] > recent_high * 0.997:
        score += 1
    if direction == "SELL" and last["Close"] < recent_low * 1.003:
        score += 1

    # Strong candle body
    candle_range = last["High"] - last["Low"]
    if candle_range > 0 and abs(last["Close"] - last["Open"]) / candle_range > 0.55:
        score += 1

    # Higher minimum score
    if score < 8:
        return None

    entry = last["Close"]
    if direction == "BUY":
        stop = df["Low"].tail(5).min()
        risk = entry - stop
        target = entry + risk * 1.8
    else:
        stop = df["High"].tail(5).max()
        risk = stop - entry
        target = entry - risk * 1.8

    if risk <= 0 or risk / entry < 0.003:  # avoid tiny stops
        return None

    return score, direction, float(entry), float(stop), float(target), "VWAP Momentum"


def strategy_rsi_bb_squeeze(df):
    """Disabled — low edge in live conditions. Returns None."""
    return None


def strategy_ema_crossover(df):
    """Disabled — too many false crosses. Returns None."""
    return None