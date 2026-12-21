import pandas as pd
import numpy as np

def calculate_vwap(df):
    typical = (df["High"] + df["Low"] + df["Close"]) / 3
    return (typical * df["Volume"]).cumsum() / df["Volume"].cumsum()

def calculate_rsi(series, period=14):
    delta = series.diff()
    gain = delta.where(delta > 0, 0).rolling(window=period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(window=period).mean()
    rs = gain / loss
    return 100 - (100 / (1 + rs))

def calculate_bollinger(df, period=20, std=2):
    df = df.copy()
    df["SMA"] = df["Close"].rolling(period).mean()
    df["STD"] = df["Close"].rolling(period).std()
    df["Upper"] = df["SMA"] + std * df["STD"]
    df["Lower"] = df["SMA"] - std * df["STD"]
    df["Bandwidth"] = (df["Upper"] - df["Lower"]) / df["SMA"]
    return df

def get_quality_score(df):
    """Original VWAP + momentum strategy"""
    if df is None or len(df) < 20:
        return None

    df = df.copy()
    df["VWAP"] = calculate_vwap(df)
    last = df.iloc[-1]
    prev = df.iloc[-2]

    score = 0
    direction = None

    if last["Close"] > last["VWAP"]:
        score += 3
        direction = "BUY"
    elif last["Close"] < last["VWAP"]:
        score += 3
        direction = "SELL"
    else:
        return None

    if direction == "BUY" and last["Close"] > prev["Close"]:
        score += 2
    elif direction == "SELL" and last["Close"] < prev["Close"]:
        score += 2

    avg_vol = df["Volume"].tail(10).mean()
    if last["Volume"] > avg_vol * 1.2:
        score += 2

    recent_high = df["High"].tail(15).max()
    recent_low = df["Low"].tail(15).min()
    if direction == "BUY" and last["Close"] < recent_high * 0.995:
        score += 1
    if direction == "SELL" and last["Close"] > recent_low * 1.005:
        score += 1

    if abs(last["Close"] - last["Open"]) > (last["High"] - last["Low"]) * 0.5:
        score += 1

    if score < 7:
        return None

    if direction == "BUY":
        entry = last["Close"]
        stop = df["Low"].tail(5).min()
        risk = entry - stop
        target = entry + risk * 1.8
    else:
        entry = last["Close"]
        stop = df["High"].tail(5).max()
        risk = stop - entry
        target = entry - risk * 1.8

    if risk <= 0:
        return None

    return score, direction, entry, stop, target, "VWAP Momentum"

def strategy_rsi_bb_squeeze(df):
    """RSI Divergence + Bollinger Band Squeeze"""
    if df is None or len(df) < 30:
        return None

    df = calculate_bollinger(df)
    df["RSI"] = calculate_rsi(df["Close"])

    last = df.iloc[-1]
    prev = df.iloc[-2]

    avg_bandwidth = df["Bandwidth"].tail(20).mean()
    is_squeeze = last["Bandwidth"] < avg_bandwidth * 0.7

    price_higher = last["Close"] > prev["Close"]
    rsi_lower = last["RSI"] < prev["RSI"]
    price_lower = last["Close"] < prev["Close"]
    rsi_higher = last["RSI"] > prev["RSI"]

    bullish_div = price_lower and rsi_higher and last["RSI"] < 40
    bearish_div = price_higher and rsi_lower and last["RSI"] > 60

    if not is_squeeze:
        return None

    score = 7
    if bullish_div:
        direction = "BUY"
        score += 2
        entry = last["Close"]
        stop = df["Low"].tail(5).min()
        target = entry + (entry - stop) * 1.8
    elif bearish_div:
        direction = "SELL"
        score += 2
        entry = last["Close"]
        stop = df["High"].tail(5).max()
        target = entry - (stop - entry) * 1.8
    else:
        return None

    if abs(entry - stop) <= 0:
        return None

    return score, direction, entry, stop, target, "RSI + BB Squeeze"

def strategy_ema_crossover(df):
    """Multi-Timeframe EMA Crossover (20 & 50)"""
    if df is None or len(df) < 60:
        return None

    df = df.copy()
    df["EMA20"] = df["Close"].ewm(span=20, adjust=False).mean()
    df["EMA50"] = df["Close"].ewm(span=50, adjust=False).mean()

    last = df.iloc[-1]
    prev = df.iloc[-2]

    bullish_cross = prev["EMA20"] <= prev["EMA50"] and last["EMA20"] > last["EMA50"]
    bearish_cross = prev["EMA20"] >= prev["EMA50"] and last["EMA20"] < last["EMA50"]

    if bullish_cross and last["Close"] > last["EMA20"]:
        direction = "BUY"
        score = 8
        entry = last["Close"]
        stop = last["EMA50"]
        target = entry + (entry - stop) * 1.6
    elif bearish_cross and last["Close"] < last["EMA20"]:
        direction = "SELL"
        score = 8
        entry = last["Close"]
        stop = last["EMA50"]
        target = entry - (stop - entry) * 1.6
    else:
        return None

    if abs(entry - stop) < 0.5:
        return None

    return score, direction, entry, stop, target, "EMA Crossover"