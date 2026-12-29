import time
from datetime import datetime

import numpy as np
import pandas as pd
import pytz
import yfinance as yf
import streamlit as st

IST = pytz.timezone("Asia/Kolkata")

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
    """Compatibility function used by backtester.py"""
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

def batch_download(symbols, period="5d", interval="5m", batch_size=20):
    """Download in small batches to reduce rate-limit issues."""
    if not symbols:
        return {}
    result = {}
    total = len(symbols)
    progress = st.progress(0, text="Downloading data...")

    for i in range(0, total, batch_size):
        batch = symbols[i:i + batch_size]
        tickers = [f"{s}.NS" for s in batch]
        try:
            data = yf.download(
                tickers=tickers,
                period=period,
                interval=interval,
                group_by="ticker",
                auto_adjust=True,
                threads=False,
                progress=False,
            )
            if data is not None and not data.empty:
                for sym in batch:
                    key = f"{sym}.NS"
                    if hasattr(data.columns, "levels") and key in data.columns.levels[0]:
                        df = data[key].dropna(how="all")
                        if not df.empty and len(df) >= 4:
                            if df.index.tz is None:
                                df = df.tz_localize(IST)
                            else:
                                df = df.tz_convert(IST)
                            result[sym] = df
        except Exception:
            pass

        progress.progress(min((i + batch_size) / total, 1.0), text=f"Downloaded {min(i + batch_size, total)}/{total}")
        time.sleep(0.6)

    progress.empty()
    return result

def calculate_vwap(df):
    typical = (df["High"] + df["Low"] + df["Close"]) / 3
    return (typical * df["Volume"]).cumsum() / df["Volume"].cumsum()

def intraday_signal(day=None, min_change=1.0, stop_pct=0.7, target_r=1.3, strategy=None, symbol=None, *args, **kwargs):
    """Flexible signature that works with both scanner and backtester."""
    # Handle cases where backtester passes arguments in different order
    if day is None and args:
        day = args[0]
    if not isinstance(day, pd.DataFrame) or len(day) < 6:
        return None

    close = float(day["Close"].iloc[-1])
    open_price = float(day["Open"].iloc[0])
    change = (close / open_price - 1) * 100
    if abs(change) < min_change:
        return None

    direction = "BUY" if change > 0 else "SELL"
    sign = 1 if direction == "BUY" else -1

    vwap = float(calculate_vwap(day).iloc[-1])
    if sign * (close - vwap) <= 0:
        return None

    ema9 = day["Close"].ewm(span=9).mean().iloc[-1]
    ema21 = day["Close"].ewm(span=21).mean().iloc[-1]
    if direction == "BUY" and ema9 <= ema21:
        return None
    if direction == "SELL" and ema9 >= ema21:
        return None

    atr = (day["High"] - day["Low"]).rolling(8).mean().iloc[-1]
    risk = atr if not pd.isna(atr) and atr > 0 else close * stop_pct / 100
    stop = close - sign * risk
    target = close + sign * risk * target_r

    return {
        "Direction": direction,
        "Entry": round(close, 2),
        "Stop Loss": round(stop, 2),
        "Target": round(target, 2),
        "Change %": round(change, 2),
        "Score": round(abs(change) * 1.5, 2),
        "Signal": strategy or "Momentum + VWAP",
    }

def scan_stocks(tickers, strategy="Momentum + VWAP", min_change=1.0,
                stop_pct=0.7, interval="5m"):
    symbols = [str(t).replace(".NS", "").strip() for t in tickers if str(t).strip()]
    symbols = [s for s in symbols if s and s not in AVOID_LIST]

    data_dict = batch_download(symbols, period="5d", interval=interval, batch_size=20)

    candidates = []
    for symbol in symbols:
        df = data_dict.get(symbol)
        if df is None or df.empty:
            continue
        sessions = list(df.groupby(df.index.date))
        if not sessions:
            continue
        _, day = sessions[-1]
        signal = intraday_signal(day, min_change, stop_pct, strategy=strategy, symbol=symbol)
        if signal:
            signal["Symbol"] = symbol
            candidates.append(signal)

    if not candidates:
        return pd.DataFrame()
    return pd.DataFrame(candidates).sort_values("Score", ascending=False).head(15).reset_index(drop=True)

def scan_swing_stocks(tickers, strategy="Swing EMA Stack + Momentum", min_change=2.0, **kwargs):
    symbols = [str(t).replace(".NS", "").strip() for t in tickers if str(t).strip()]
    symbols = [s for s in symbols if s and s not in AVOID_LIST]

    data_dict = batch_download(symbols[:250], period="6mo", interval="1d", batch_size=25)

    candidates = []
    for symbol, hist in data_dict.items():
        if len(hist) < 40:
            continue
        close = hist["Close"]
        ema20 = close.ewm(span=20).mean().iloc[-1]
        last = close.iloc[-1]
        change = (last / close.iloc[-5] - 1) * 100
        if last > ema20 and change >= min_change:
            candidates.append({
                "Symbol": symbol,
                "Direction": "BUY",
                "Entry": round(last, 2),
                "Stop Loss": round(ema20 * 0.97, 2),
                "Target": round(last * 1.05, 2),
                "Change %": round(change, 2),
                "Score": round(change, 2),
                "Signal": strategy,
            })
    if not candidates:
        return pd.DataFrame()
    return pd.DataFrame(candidates).sort_values("Score", ascending=False).head(10).reset_index(drop=True)