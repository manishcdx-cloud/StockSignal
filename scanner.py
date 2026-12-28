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
SWING_STRATEGIES = []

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
                time.sleep(0.4)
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


def is_nifty_bullish():
    try:
        nifty = yf.Ticker("^NSEI").history(period="30d", interval="1d", auto_adjust=True)
        if len(nifty) < 15:
            return None
        ema9 = nifty["Close"].ewm(span=9).mean().iloc[-1]
        ema21 = nifty["Close"].ewm(span=21).mean().iloc[-1]
        return ema9 > ema21
    except Exception:
        return None


def relative_strength_vs_nifty(symbol, direction):
    try:
        stock = safe_download(f"{symbol}.NS", period="5d", interval="5m")
        nifty = safe_download("^NSEI", period="5d", interval="5m")
        if stock is None or nifty is None or len(stock) < 10 or len(nifty) < 10:
            return True  # don't block if data missing
        stock_ret = (stock["Close"].iloc[-1] / stock["Close"].iloc[0] - 1) * 100
        nifty_ret = (nifty["Close"].iloc[-1] / nifty["Close"].iloc[0] - 1) * 100
        if direction == "BUY":
            return stock_ret > nifty_ret
        else:
            return stock_ret < nifty_ret
    except Exception:
        return True


def higher_timeframe_aligned(symbol, direction, interval="5m"):
    try:
        htf = "15m" if interval == "5m" else "30m"
        hist = safe_download(f"{symbol}.NS", period="10d", interval=htf)
        if hist is None or len(hist) < 25:
            return False
        ema9 = hist["Close"].ewm(span=9).mean().iloc[-1]
        ema21 = hist["Close"].ewm(span=21).mean().iloc[-1]
        close = hist["Close"].iloc[-1]
        if direction == "BUY":
            return ema9 > ema21 and close > ema21
        return ema9 < ema21 and close < ema21
    except Exception:
        return False


def is_good_trading_time(ts):
    t = ts.time()
    return (dt_time(9, 45) <= t <= dt_time(11, 30)) or (dt_time(13, 45) <= t <= dt_time(14, 45))


def intraday_signal(strategy, day, prior_days, min_change=1.5, stop_pct=0.7,
                    target_r=1.3, interval="5m", symbol=None):
    if len(day) < 12 or not is_good_trading_time(day.index[-1]):
        return None

    close = float(day["Close"].iloc[-1])
    open_price = float(day["Open"].iloc[0])
    change = (close / open_price - 1) * 100
    if abs(change) < min_change or abs(change) > 6:
        return None

    direction = "BUY" if change > 0 else "SELL"
    sign = 1 if direction == "BUY" else -1

    # Core filters
    vwap = float(calculate_vwap(day).iloc[-1])
    if sign * (close - vwap) <= 0:
        return None

    ema9 = day["Close"].ewm(span=9).mean().iloc[-1]
    ema21 = day["Close"].ewm(span=21).mean().iloc[-1]
    if direction == "BUY" and not (ema9 > ema21 and close > ema21):
        return None
    if direction == "SELL" and not (ema9 < ema21 and close < ema21):
        return None

    if symbol and not higher_timeframe_aligned(symbol, direction, interval):
        return None

    if symbol and not relative_strength_vs_nifty(symbol, direction):
        return None

    relvol = (day["Volume"].sum() / (day["Volume"].mean() * len(day))) if day["Volume"].mean() > 0 else 0
    # Better RVOL calculation using prior days if available
    if len(prior_days) >= 2:
        prior_vols = [d["Volume"].sum() for d in prior_days[-3:]]
        if np.mean(prior_vols) > 0:
            relvol = day["Volume"].sum() / np.mean(prior_vols)
    if relvol < 1.8:
        return None

    rsi = calculate_rsi(day["Close"]).iloc[-1]
    if (direction == "BUY" and rsi < 58) or (direction == "SELL" and rsi > 42):
        return None

    adx = calculate_adx(day).iloc[-1]
    if pd.isna(adx) or adx < 20:
        return None

    body_ratio = abs(close - day["Open"].iloc[-1]) / (day["High"].iloc[-1] - day["Low"].iloc[-1] + 1e-9)
    if body_ratio < 0.55:
        return None

    nifty_bull = is_nifty_bullish()
    if nifty_bull is not None:
        if (direction == "BUY" and not nifty_bull) or (direction == "SELL" and nifty_bull):
            return None

    # Simple strategy gate
    if strategy not in INTRADAY_STRATEGIES:
        return None

    atr = (day["High"] - day["Low"]).rolling(14).mean().iloc[-1]
    risk = atr if not pd.isna(atr) and atr > 0 else close * stop_pct / 100
    stop = close - sign * risk
    target = close + sign * risk * target_r

    score = round(relvol * 2.2 + adx / 7 + abs(change) * 0.8 + rsi / 12, 2)

    return {
        "Direction": direction,
        "Entry": round(close, 2),
        "Stop Loss": round(stop, 2),
        "Target": round(target, 2),
        "Change %": round(change, 2),
        "Rel Volume": round(relvol, 2),
        "RSI": round(rsi, 1),
        "ADX": round(adx, 1),
        "Score": score,
        "Signal": strategy,
    }


def scan_stocks(tickers, strategy="Trade Guru Confluence", min_change=1.5,
                stop_pct=0.7, interval="5m"):
    candidates = []
    for ticker in tickers:
        symbol = str(ticker).replace(".NS", "").strip()
        if not symbol or symbol in AVOID_LIST:
            continue
        hist = safe_download(f"{symbol}.NS", period="5d", interval=interval)
        if hist is None or hist.empty:
            continue
        sessions = list(hist.groupby(hist.index.date))
        if len(sessions) < 3:
            continue
        _, day = sessions[-1]
        prior = [s[1] for s in sessions[-5:-1]]
        signal = intraday_signal(strategy, day, prior, min_change, stop_pct, 1.3, interval, symbol)
        if signal:
            signal["Symbol"] = symbol
            candidates.append(signal)

    if not candidates:
        return pd.DataFrame()

    df = pd.DataFrame(candidates).sort_values("Score", ascending=False)
    return df.head(5).reset_index(drop=True)   # Only top 5


def scan_swing_stocks(*args, **kwargs):
    return pd.DataFrame()