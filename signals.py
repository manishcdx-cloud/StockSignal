import pandas as pd

def calculate_vwap(df):
    typical = (df["High"] + df["Low"] + df["Close"]) / 3
    return (typical * df["Volume"]).cumsum() / df["Volume"].cumsum()

def get_quality_score(df):
    """
    Strict scoring (0-10).
    Only return setups with score >= 7.
    """
    if df is None or len(df) < 20:
        return 0, None, None, None

    df = df.copy()
    df["VWAP"] = calculate_vwap(df)
    last = df.iloc[-1]
    prev = df.iloc[-2]

    score = 0
    direction = None

    # 1. Bias / Trend (price vs VWAP)
    if last["Close"] > last["VWAP"]:
        score += 3
        direction = "BUY"
    elif last["Close"] < last["VWAP"]:
        score += 3
        direction = "SELL"
    else:
        return 0, None, None, None

    # 2. Momentum
    if direction == "BUY" and last["Close"] > prev["Close"]:
        score += 2
    elif direction == "SELL" and last["Close"] < prev["Close"]:
        score += 2

    # 3. Volume confirmation
    avg_vol = df["Volume"].tail(10).mean()
    if last["Volume"] > avg_vol * 1.2:
        score += 2

    # 4. Structure (not extended)
    recent_high = df["High"].tail(15).max()
    recent_low = df["Low"].tail(15).min()
    if direction == "BUY" and last["Close"] < recent_high * 0.995:
        score += 1
    if direction == "SELL" and last["Close"] > recent_low * 1.005:
        score += 1

    # 5. Clean candle
    if abs(last["Close"] - last["Open"]) > (last["High"] - last["Low"]) * 0.5:
        score += 1

    if score < 7:
        return score, None, None, None

    # Risk-reward levels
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
        return 0, None, None, None

    return score, direction, entry, stop, target