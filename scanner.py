import logging
import time
from datetime import datetime, time as dt_time, timedelta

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
                columns = ["Open", "High", "Low", "Close", "Volume"]
                if (not set(columns).issubset(data.columns)
                        or not np.isfinite(data[columns].to_numpy()).all()
                        or (data[columns[:4]] <= 0).any().any()
                        or (data["Volume"] < 0).any()
                        or (data["High"] < data["Low"]).any()):
                    logger.warning("Invalid OHLCV data for %s (%s)", ticker, interval)
                    return None
                if data.index.tz is None:
                    data = data.tz_localize(IST)
                else:
                    data = data.tz_convert(IST)
                return data.sort_index()
        except Exception as exc:
            logger.warning("Download failed for %s (%s): %s", ticker, interval, exc)
            if attempt + 1 < retries:
                time.sleep(0.4)
    logger.warning("No %s data available for %s", interval, ticker)
    return None


def calculate_vwap(hist):
    if not np.isfinite(hist[["High", "Low", "Close", "Volume"]].to_numpy()).all():
        return None
    volume = hist["Volume"].sum()
    if not np.isfinite(volume) or volume <= 0:
        return None
    typical = (hist["High"] + hist["Low"] + hist["Close"]) / 3
    return float((typical * hist["Volume"]).sum() / volume)


def calculate_relative_volume(today_hist, full_hist):
    """Compare cumulative volume with the same time of day in earlier sessions."""
    if today_hist.empty:
        return None
    cutoff = today_hist.index[-1].time()
    prior = full_hist[full_hist.index.date < today_hist.index[0].date()]
    volumes = []
    for _, day in prior.groupby(prior.index.date):
        comparable = day[day.index.time <= cutoff]
        if (list(comparable.index.time) == list(today_hist.index.time)
                and np.isfinite(comparable["Volume"]).all()):
            volumes.append(comparable["Volume"].sum())
    if (len(volumes) < 3 or not np.isfinite(today_hist["Volume"]).all()
            or np.mean(volumes[-5:]) <= 0):
        return None
    return float(today_hist["Volume"].sum() / np.mean(volumes[-5:]))


def _levels(direction, entry, risk, target_r):
    sign = 1 if direction == "BUY" else -1
    return entry - sign * risk, entry + sign * risk * target_r


def intraday_signal(strategy, day, prior_days, min_change=1.5, stop_pct=0.8,
                    target_r=2.0, interval="5m"):
    """Evaluate one completed bar using only information available at its close."""
    if strategy not in INTRADAY_STRATEGIES:
        raise ValueError(f"Unsupported intraday strategy: {strategy}")
    if interval not in ("5m", "15m"):
        raise ValueError(f"Unsupported interval: {interval}")
    if len(day) < 5 or len(prior_days) < 3 or stop_pct <= 0 or target_r <= 0:
        return None
    if not np.isfinite(day[["Open", "High", "Low", "Close", "Volume"]].to_numpy()).all():
        return None
    minutes = 15 if interval == "15m" else 5
    expected_index = pd.date_range(day.index[0].normalize() + pd.Timedelta(hours=9, minutes=15),
                                   periods=len(day), freq=f"{minutes}min")
    if not day.index.equals(expected_index):
        return None
    last = day.iloc[-1]
    close, opening = float(last["Close"]), float(day["Open"].iloc[0])
    if not np.isfinite(close) or not np.isfinite(opening) or min(close, opening) <= 0:
        return None
    change = (close / opening - 1) * 100
    if abs(change) < min_change or abs(change) > 8:
        return None
    direction = "BUY" if change > 0 else "SELL"
    sign = 1 if direction == "BUY" else -1
    vwap = calculate_vwap(day)
    relvol = calculate_relative_volume(day, pd.concat(prior_days + [day]))
    if vwap is None or relvol is None or relvol < 1.2:
        return None
    if sign * (close - vwap) <= 0 or sign * (close - float(day["Close"].iloc[-2])) <= 0:
        return None
    candle_range = float(last["High"] - last["Low"])
    if candle_range <= 0 or sign * (close - float(last["Open"])) / candle_range < 0.3:
        return None

    previous = prior_days[-1]
    prior_close = float(previous["Close"].iloc[-1])
    if not np.isfinite(prior_close) or prior_close <= 0:
        return None
    def breaks_opening_range(range_minutes):
        bars = range_minutes // minutes
        if len(day) <= bars:
            return False
        opening_bars = day.iloc[:bars]
        expected = [dt_time(9, 15 + i * minutes) for i in range(bars)]
        if list(opening_bars.index.time) != expected:
            return False
        level = opening_bars["High"].max() if sign == 1 else opening_bars["Low"].min()
        return sign * (close - level) > 0

    pd_level = previous["High"].max() if sign == 1 else previous["Low"].min()
    gap = (opening / prior_close - 1) * 100
    conditions = {
        "Trade Guru Confluence": breaks_opening_range(15) and sign * (close - pd_level) > 0,
        "Momentum + VWAP": breaks_opening_range(15),
        "ORB 15min": breaks_opening_range(15),
        "ORB 30min + VWAP": breaks_opening_range(30),
        "Previous Day High/Low Breakout": sign * (close - pd_level) > 0,
        "Gap & Go": sign * gap >= 0.5 and breaks_opening_range(15),
    }
    if not conditions[strategy]:
        return None
    stop, target = _levels(direction, close, close * stop_pct / 100, target_r)
    return {
        "Direction": direction, "Entry": close, "Stop Loss": stop, "Target": target,
        "Change %": change, "Rel Volume": relvol, "VWAP": vwap,
        "Score": round(abs(change) + relvol, 2), "Signal": strategy,
    }


def swing_signal(strategy, hist, min_change=2.0, target_r=2.5):
    """Evaluate a daily setup after the latest daily candle has closed."""
    if strategy not in SWING_STRATEGIES:
        raise ValueError(f"Unsupported swing strategy: {strategy}")
    if len(hist) < 55 or target_r <= 0:
        return None
    if not np.isfinite(hist[["Open", "High", "Low", "Close", "Volume"]].tail(55).to_numpy()).all():
        return None
    close = hist["Close"]
    price = float(close.iloc[-1])
    base = float(close.iloc[-6])
    if not np.isfinite(price) or not np.isfinite(base) or min(price, base) <= 0:
        return None
    momentum = (price / base - 1) * 100
    ema20 = close.ewm(span=20, adjust=False).mean()
    ema50 = close.ewm(span=50, adjust=False).mean()
    avg_volume = hist["Volume"].iloc[-21:-1].mean()
    if not np.isfinite(avg_volume) or avg_volume <= 0:
        return None
    relvol = float(hist["Volume"].iloc[-1] / avg_volume)
    if momentum < min_change or price <= ema20.iloc[-1] or ema20.iloc[-1] <= ema50.iloc[-1] or relvol < 1:
        return None
    previous_high = hist["High"].iloc[-21:-1].max()
    pullback = (hist["Low"].iloc[-5:] <= ema20.iloc[-5:] * 1.01).any()
    rising = price > float(close.iloc[-2])
    conditions = {
        "Trade Guru Confluence": price > previous_high and rising,
        "Swing EMA Stack + Momentum": rising and ema20.iloc[-1] > ema20.iloc[-2],
        "Swing Pullback to 20 EMA": pullback and rising,
    }
    if not conditions[strategy]:
        return None
    previous_close = close.shift()
    true_range = pd.concat([
        hist["High"] - hist["Low"],
        (hist["High"] - previous_close).abs(),
        (hist["Low"] - previous_close).abs(),
    ], axis=1).max(axis=1)
    atr = float(true_range.tail(14).mean())
    if not np.isfinite(atr) or atr <= 0 or 1.5 * atr >= price:
        return None
    stop, target = _levels("BUY", price, 1.5 * atr, target_r)
    return {
        "Direction": "BUY", "Entry": price, "Stop Loss": stop, "Target": target,
        "Change %": momentum, "Rel Volume": relvol, "ATR": atr,
        "Score": round(momentum + relvol, 2), "Signal": strategy,
    }


def _symbol(ticker):
    return str(ticker).strip().upper().removesuffix(".NS")


def _format_candidate(symbol, signal):
    return {"Symbol": symbol, "LTP": round(signal["Entry"], 2), **{
        key: round(value, 2) if isinstance(value, (float, np.floating)) else value
        for key, value in signal.items()
    }}


def scan_stocks(tickers, strategy="Trade Guru Confluence", min_change=1.5,
                stop_pct=0.8, interval="5m", target_r=2.0):
    if strategy not in INTRADAY_STRATEGIES or interval not in ("5m", "15m"):
        raise ValueError("Unsupported intraday strategy or interval")
    now = datetime.now(IST)
    if now.weekday() >= 5 or not (dt_time(9, 35) <= now.time() <= dt_time(14, 45)):
        return pd.DataFrame()
    duration = timedelta(minutes=int(interval[:-1]))
    candidates = []
    for ticker in tickers:
        symbol = _symbol(ticker)
        if not symbol or symbol in AVOID_LIST:
            continue
        hist = safe_download(f"{symbol}.NS", period="10d", interval=interval)
        if hist is None:
            continue
        now = datetime.now(IST)
        if now.time() > dt_time(14, 45):
            break
        hist = hist[hist.index + duration <= now]
        day = hist[hist.index.date == now.date()]
        if day.empty or now - (day.index[-1] + duration) >= duration:
            continue
        prior = [group for date, group in hist.groupby(hist.index.date) if date < now.date()]
        signal = intraday_signal(strategy, day, prior[-5:], min_change, stop_pct, target_r, interval)
        if signal:
            candidate = _format_candidate(symbol, signal)
            candidate["As Of"] = day.index[-1] + duration
            candidates.append(candidate)
    now = datetime.now(IST)
    candidates = [candidate for candidate in candidates if now - candidate["As Of"] < duration]
    return pd.DataFrame(candidates).sort_values("Score", ascending=False).reset_index(drop=True) if candidates else pd.DataFrame()


def scan_swing_stocks(tickers, strategy="Trade Guru Confluence", min_change=2.0,
                      target_r=2.5, **kwargs):
    if strategy not in SWING_STRATEGIES:
        raise ValueError(f"Unsupported swing strategy: {strategy}")
    now = datetime.now(IST)
    candidates = []
    for ticker in tickers:
        symbol = _symbol(ticker)
        if not symbol or symbol in AVOID_LIST:
            continue
        hist = safe_download(f"{symbol}.NS", period="1y", interval="1d")
        if hist is None:
            continue
        if now.time() < dt_time(15, 30):
            hist = hist[hist.index.date < now.date()]
        signal = swing_signal(strategy, hist, min_change, target_r)
        if signal:
            candidate = _format_candidate(symbol, signal)
            candidate["As Of"] = hist.index[-1] + timedelta(hours=15, minutes=30)
            candidates.append(candidate)
    return pd.DataFrame(candidates).sort_values("Score", ascending=False).reset_index(drop=True) if candidates else pd.DataFrame()
