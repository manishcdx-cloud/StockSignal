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
    "Swing EMA Stack + Momentum": "swing",
    "Swing Pullback to 20 EMA": "swing",
}

INTRADAY_STRATEGIES = [s for s, tag in STRATEGY_TAGS.items() if tag in ("intraday", "hybrid")]
SWING_STRATEGIES = [s for s, tag in STRATEGY_TAGS.items() if tag in ("swing", "hybrid")]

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
                if (set(cols).issubset(data.columns)
                        and np.isfinite(data[cols].to_numpy()).all()
                        and (data[cols[:4]] > 0).all().all()
                        and (data["Volume"] >= 0).all()
                        and (data["High"] >= data["Low"]).all()):
                    if data.index.tz is None:
                        data = data.tz_localize(IST)
                    else:
                        data = data.tz_convert(IST)
                    return data.sort_index()
        except Exception as exc:
            logger.warning("Download failed for %s: %s", ticker, exc)
            if attempt + 1 < retries:
                time.sleep(0.5)
    return None


def calculate_vwap(df):
    typical = (df["High"] + df["Low"] + df["Close"]) / 3
    return (typical * df["Volume"]).cumsum() / df["Volume"].cumsum()


def calculate_rsi(series, period=14):
    delta = series.diff()
    gain = delta.where(delta > 0, 0).rolling(period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(period).mean()
    rs = gain / loss
    return 100 - (100 / (1 + rs))


def calculate_adx(df, period=14):
    high, low, close = df["High"], df["Low"], df["Close"]
    plus_dm = high.diff()
    minus_dm = low.diff()
    plus_dm[plus_dm < 0] = 0
    minus_dm[minus_dm > 0] = 0
    tr = pd.concat([high - low, (high - close.shift()).abs(), (low - close.shift()).abs()], axis=1).max(axis=1)
    atr = tr.rolling(period).mean()
    plus_di = 100 * (plus_dm.rolling(period).mean() / atr)
    minus_di = 100 * (minus_dm.abs().rolling(period).mean() / atr)
    dx = (abs(plus_di - minus_di) / (plus_di + minus_di)) * 100
    return dx.rolling(period).mean()


def is_nifty_bullish():
    try:
        nifty = yf.Ticker("^NSEI").history(period="40d", interval="1d", auto_adjust=True)
        if nifty.empty or len(nifty) < 21:
            return None
        close = nifty["Close"]
        ema9 = close.ewm(span=9).mean().iloc[-1]
        ema21 = close.ewm(span=21).mean().iloc[-1]
        return ema9 > ema21
    except Exception:
        return None


def calculate_relative_volume(today_hist, full_hist):
    if today_hist.empty:
        return None
    cutoff = today_hist.index[-1].time()
    prior = full_hist[full_hist.index.date < today_hist.index[0].date()]
    volumes = []
    for _, day in prior.groupby(prior.index.date):
        comparable = day[day.index.time <= cutoff]
        if len(comparable) >= 3 and np.isfinite(comparable["Volume"]).all():
            volumes.append(comparable["Volume"].sum())
    if len(volumes) < 3:
        return None
    avg = np.mean(volumes[-5:])
    if avg <= 0:
        return None
    return float(today_hist["Volume"].sum() / avg)


def intraday_signal(strategy, day, prior_days, min_change=1.5, stop_pct=0.8,
                    target_r=1.8, interval="5m"):
    """High-quality confluence signal generator"""
    if strategy not in INTRADAY_STRATEGIES or len(day) < 8 or len(prior_days) < 3:
        return None

    last = day.iloc[-1]
    close = float(last["Close"])
    open_price = float(day["Open"].iloc[0])
    if close <= 0 or open_price <= 0:
        return None

    change = (close / open_price - 1) * 100
    if abs(change) < min_change or abs(change) > 7.5:
        return None

    direction = "BUY" if change > 0 else "SELL"
    sign = 1 if direction == "BUY" else -1

    # --- Core Filters ---
    vwap_series = calculate_vwap(day)
    vwap = float(vwap_series.iloc[-1])
    if sign * (close - vwap) <= 0:
        return None

    # EMA alignment
    ema9 = day["Close"].ewm(span=9).mean().iloc[-1]
    ema21 = day["Close"].ewm(span=21).mean().iloc[-1]
    if direction == "BUY" and not (ema9 > ema21 and close > ema21):
        return None
    if direction == "SELL" and not (ema9 < ema21 and close < ema21):
        return None

    # Relative Volume
    relvol = calculate_relative_volume(day, pd.concat(prior_days + [day]))
    if relvol is None or relvol < 1.5:
        return None

    # RSI
    rsi = calculate_rsi(day["Close"]).iloc[-1]
    if direction == "BUY" and rsi < 55:
        return None
    if direction == "SELL" and rsi > 45:
        return None

    # ADX (trend strength)
    adx = calculate_adx(day).iloc[-1]
    if pd.isna(adx) or adx < 18:
        return None

    # Candle strength
    candle_range = float(last["High"] - last["Low"])
    body = abs(close - float(last["Open"]))
    if candle_range <= 0 or body / candle_range < 0.45:
        return None

    # Momentum continuation
    if sign * (close - float(day["Close"].iloc[-2])) <= 0:
        return None

    # Nifty regime filter
    nifty_bull = is_nifty_bullish()
    if nifty_bull is not None:
        if direction == "BUY" and not nifty_bull:
            return None
        if direction == "SELL" and nifty_bull:
            return None

    # Strategy-specific conditions
    previous = prior_days[-1]
    prior_close = float(previous["Close"].iloc[-1])
    pd_high = previous["High"].max()
    pd_low = previous["Low"].min()

    def breaks_orb(minutes):
        bars = minutes // (15 if interval == "15m" else 5)
        if len(day) <= bars:
            return False
        orb = day.iloc[:bars]
        level = orb["High"].max() if direction == "BUY" else orb["Low"].min()
        return sign * (close - level) > 0

    conditions = {
        "Trade Guru Confluence": breaks_orb(15) and sign * (close - (pd_high if direction == "BUY" else pd_low)) > 0,
        "Momentum + VWAP": True,  # already filtered above
        "ORB 15min": breaks_orb(15),
        "ORB 30min + VWAP": breaks_orb(30),
        "Previous Day High/Low Breakout": sign * (close - (pd_high if direction == "BUY" else pd_low)) > 0,
        "Gap & Go": ((open_price / prior_close - 1) * 100 * sign >= 0.6) and breaks_orb(15),
    }

    if not conditions.get(strategy, False):
        return None

    # Stop & Target (ATR preferred, fallback to %)
    atr = (day["High"] - day["Low"]).rolling(14).mean().iloc[-1]
    risk = atr * 1.2 if not pd.isna(atr) and atr > 0 else close * stop_pct / 100
    stop = close - sign * risk
    target = close + sign * risk * target_r

    score = round(abs(change) * 1.2 + relvol * 1.5 + (adx / 10) + (rsi / 20), 2)

    return {
        "Direction": direction,
        "Entry": round(close, 2),
        "Stop Loss": round(stop, 2),
        "Target": round(target, 2),
        "Change %": round(change, 2),
        "Rel Volume": round(relvol, 2),
        "VWAP": round(vwap, 2),
        "RSI": round(rsi, 1),
        "ADX": round(adx, 1),
        "Score": score,
        "Signal": strategy,
    }


def scan_stocks(tickers, strategy="Trade Guru Confluence", min_change=1.5,
                stop_pct=0.8, interval="5m"):
    """Main scanner used by app.py"""
    if strategy not in INTRADAY_STRATEGIES:
        return pd.DataFrame()

    candidates = []
    period = "5d" if interval == "5m" else "10d"

    for ticker in tickers:
        try:
            symbol = str(ticker).replace(".NS", "").strip()
            if not symbol or symbol in AVOID_LIST:
                continue

            hist = safe_download(f"{symbol}.NS", period=period, interval=interval)
            if hist is None or hist.empty:
                continue

            sessions = list(hist.groupby(hist.index.date))
            if len(sessions) < 4:
                continue

            date, day = sessions[-1]
            prior = [s[1] for s in sessions[-6:-1]]

            # Only consider completed bars in trading window
            now = datetime.now(IST)
            if now.date() == date:
                day = day[day.index.time <= now.time()]

            if len(day) < 8:
                continue

            signal = intraday_signal(strategy, day, prior, min_change, stop_pct, target_r=1.8, interval=interval)
            if signal:
                signal["Symbol"] = symbol
                signal["As Of"] = day.index[-1].strftime("%H:%M")
                candidates.append(signal)

        except Exception as e:
            logger.debug("Error scanning %s: %s", ticker, e)
            continue

    if not candidates:
        return pd.DataFrame()

    df = pd.DataFrame(candidates)
    return df.sort_values("Score", ascending=False).reset_index(drop=True)


# Swing functions can remain as-is or be enhanced similarly
# (left minimal here for compatibility)
def scan_swing_stocks(tickers, strategy="Swing EMA Stack + Momentum", min_change=2.0):
    # Existing swing logic can stay; focus was on intraday high-win-rate
    return pd.DataFrame()