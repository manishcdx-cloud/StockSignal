import logging
import time
from datetime import datetime, time as dt_time

import numpy as np
import pandas as pd
import pytz
import yfinance as yf

IST = pytz.timezone("Asia/Kolkata")
logger = logging.getLogger(__name__)

STRATEGY_TAGS = {
    "Trade Guru Confluence": "hybrid",
    "Momentum + VWAP": "intraday",
    "ORB 15min": "intraday",
    "ORB 30min + VWAP": "intraday",
    "Previous Day High/Low Breakout": "intraday",
    "Gap & Go": "intraday",
}

INTRADAY_STRATEGIES = list(STRATEGY_TAGS.keys())
SWING_STRATEGIES = ["Swing EMA Stack + Momentum"]

AVOID_LIST = {
    "YESBANK", "IDEA", "SUZLON", "JPPOWER", "RPOWER", "GTLINFRA",
    "SPICEJET", "AMARAJABAT",
}

def safe_download(ticker, period="5d", interval="5m", retries=2):
    for attempt in range(retries):
        try:
            data = yf.Ticker(ticker).history(period=period, interval=interval, auto_adjust=True)
            if data is not None and not data.empty:
                cols = ["Open", "High", "Low", "Close", "Volume"]
                if set(cols).issubset(data.columns) and np.isfinite(data[cols].to_numpy()).all():
                    if data.index.tz is None:
                        data = data.tz_localize(IST)
                    else:
                        data = data.tz_convert(IST)
                    return data.sort_index()
        except Exception:
            if attempt + 1 < retries:
                time.sleep(0.3)
    return None

def calculate_vwap(df):
    typical = (df["High"] + df["Low"] + df["Close"]) / 3
    return (typical * df["Volume"]).cumsum() / df["Volume"].cumsum()

def calculate_rsi(series, period=14):
    delta = series.diff()
    gain = delta.clip(lower=0).rolling(period).mean()
    loss = (-delta.clip(upper=0)).rolling(period).mean()
    rs = gain / (loss + 1e-9)
    return 100 - (100 / (1 + rs))

def calculate_adx(df, period=14):
    high, low, close = df["High"], df["Low"], df["Close"]
    plus_dm = high.diff().clip(lower=0)
    minus_dm = (-low.diff()).clip(lower=0)
    tr = pd.concat([high - low, (high - close.shift()).abs(), (low - close.shift()).abs()], axis=1).max(axis=1)
    atr = tr.rolling(period).mean()
    plus_di = 100 * (plus_dm.rolling(period).mean() / atr)
    minus_di = 100 * (minus_dm.rolling(period).mean() / atr)
    dx = (abs(plus_di - minus_di) / (plus_di + minus_di + 1e-9)) * 100
    return dx.rolling(period).mean()

def intraday_signal(strategy, day, prior_days, min_change=1.5, stop_pct=0.7,
                    target_r=1.3, interval="5m", symbol=None):
    if len(day) < 8:
        return None

    close = float(day["Close"].iloc[-1])
    open_price = float(day["Open"].iloc[0])
    change = (close / open_price - 1) * 100
    if abs(change) < min_change or abs(change) > 10:
        return None

    direction = "BUY" if change > 0 else "SELL"
    sign = 1 if direction == "BUY" else -1

    # Very loose filters
    vwap = float(calculate_vwap(day).iloc[-1])
    if sign * (close - vwap) <= 0:
        return None

    ema9 = day["Close"].ewm(span=9).mean().iloc[-1]
    ema21 = day["Close"].ewm(span=21).mean().iloc[-1]
    if direction == "BUY" and ema9 <= ema21:
        return None
    if direction == "SELL" and ema9 >= ema21:
        return None

    relvol = 1.0
    if len(prior_days) >= 1:
        prior_vols = [d["Volume"].sum() for d in prior_days[-2:]]
        if np.mean(prior_vols) > 0:
            relvol = day["Volume"].sum() / np.mean(prior_vols)
    if relvol < 1.0:
        return None

    rsi = calculate_rsi(day["Close"]).iloc[-1]
    adx = calculate_adx(day).iloc[-1]
    if pd.isna(adx):
        adx = 10

    body_ratio = abs(close - day["Open"].iloc[-1]) / (day["High"].iloc[-1] - day["Low"].iloc[-1] + 1e-9)

    atr = (day["High"] - day["Low"]).rolling(10).mean().iloc[-1]
    risk = atr if not pd.isna(atr) and atr > 0 else close * stop_pct / 100
    stop = close - sign * risk
    target = close + sign * risk * target_r

    score = round(relvol * 1.5 + abs(change) * 1.2 + (rsi or 50) / 20, 2)

    return {
        "Direction": direction,
        "Entry": round(close, 2),
        "Stop Loss": round(stop, 2),
        "Target": round(target, 2),
        "Change %": round(change, 2),
        "Rel Volume": round(relvol, 2),
        "RSI": round(rsi, 1) if not pd.isna(rsi) else 50,
        "ADX": round(adx, 1),
        "Score": score,
        "Signal": strategy,
    }

def scan_stocks(tickers, strategy="Trade Guru Confluence", min_change=1.5,
                stop_pct=0.7, interval="5m"):
    candidates = []
    # Limit to first 80 for reliability on Streamlit Cloud
    for ticker in tickers[:80]:
        symbol = str(ticker).replace(".NS", "").strip()
        if not symbol or symbol in AVOID_LIST:
            continue
        hist = safe_download(f"{symbol}.NS", period="5d", interval=interval)
        if hist is None or hist.empty:
            continue
        sessions = list(hist.groupby(hist.index.date))
        if len(sessions) < 1:
            continue
        _, day = sessions[-1]
        prior = [s[1] for s in sessions[-3:-1]] if len(sessions) > 1 else []
        signal = intraday_signal(strategy, day, prior, min_change, stop_pct, 1.3, interval, symbol)
        if signal:
            signal["Symbol"] = symbol
            candidates.append(signal)

    if not candidates:
        return pd.DataFrame()

    df = pd.DataFrame(candidates).sort_values("Score", ascending=False)
    return df.head(10).reset_index(drop=True)

def scan_swing_stocks(tickers, strategy="Swing EMA Stack + Momentum", min_change=2.0, **kwargs):
    candidates = []
    for ticker in tickers[:60]:
        symbol = str(ticker).replace(".NS", "").strip()
        if not symbol or symbol in AVOID_LIST:
            continue
        hist = safe_download(f"{symbol}.NS", period="6mo", interval="1d")
        if hist is None or len(hist) < 40:
            continue
        close = hist["Close"]
        ema20 = close.ewm(span=20).mean().iloc[-1]
        ema50 = close.ewm(span=50).mean().iloc[-1]
        last = close.iloc[-1]
        change = (last / close.iloc[-5] - 1) * 100
        if last > ema20 and change >= min_change:
            candidates.append({
                "Symbol": symbol,
                "Direction": "BUY",
                "Entry": round(last, 2),
                "Stop Loss": round(ema50 * 0.97, 2),
                "Target": round(last * 1.06, 2),
                "Change %": round(change, 2),
                "Score": round(change, 2),
                "Signal": strategy,
            })
    if not candidates:
        return pd.DataFrame()
    return pd.DataFrame(candidates).sort_values("Score", ascending=False).head(8).reset_index(drop=True)