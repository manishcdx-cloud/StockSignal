import pandas as pd
import numpy as np
import yfinance as yf
import pytz
import time
from datetime import datetime

IST = pytz.timezone("Asia/Kolkata")

# Cleaned strategy list — only higher-edge options
STRATEGY_TAGS = {
    "Trade Guru Confluence": "hybrid",
    "Momentum + VWAP": "hybrid",
    "ORB 15min": "intraday",
    "ORB 30min + VWAP": "intraday",
    "Previous Day High/Low Breakout": "intraday",
    "Gap & Go": "intraday",
    "Swing EMA Stack + Relative Strength": "swing",
    "Swing Pullback to 20 EMA": "swing",
}

INTRADAY_STRATEGIES = [s for s, tag in STRATEGY_TAGS.items() if tag in ("intraday", "hybrid")]
SWING_STRATEGIES = [s for s, tag in STRATEGY_TAGS.items() if tag in ("swing", "hybrid")]

# Simple avoid list (illiquid / problematic names — expand as needed)
AVOID_LIST = {
    "YESBANK", "IDEA", "SUZLON", "JPPOWER", "RPOWER", "GTLINFRA",
    "SPICEJET", "AMARAJABAT",  # add more low-liquidity names
}


def is_nifty_bullish():
    try:
        nifty = yf.download("^NSEI", period="40d", interval="1d", progress=False, auto_adjust=True)
        if nifty.empty or len(nifty) < 20:
            return True
        ema20 = nifty["Close"].ewm(span=20).mean().iloc[-1]
        return float(nifty["Close"].iloc[-1]) > float(ema20)
    except Exception:
        return True


def get_nifty_change():
    try:
        nifty = yf.download("^NSEI", period="5d", interval="1d", progress=False, auto_adjust=True)
        if nifty.empty or len(nifty) < 2:
            return 0.0
        return float((nifty["Close"].iloc[-1] / nifty["Close"].iloc[-2] - 1) * 100)
    except Exception:
        return 0.0


def is_good_time():
    """Time-of-day quality tiers. Best windows only."""
    now = datetime.now(IST)
    t = now.time()
    morning = datetime.strptime("09:35", "%H:%M").time() <= t <= datetime.strptime("11:30", "%H:%M").time()
    afternoon = datetime.strptime("13:30", "%H:%M").time() <= t <= datetime.strptime("14:45", "%H:%M").time()
    return morning or afternoon


def safe_download(ticker, period="5d", interval="5m", retries=2):
    for _ in range(retries):
        try:
            data = yf.Ticker(ticker).history(period=period, interval=interval, auto_adjust=True)
            if data is not None and not data.empty and len(data) >= 5:
                return data
        except Exception:
            time.sleep(0.4)
    return None


def calculate_vwap(hist):
    if hist is None or hist.empty:
        return None
    typical = (hist["High"] + hist["Low"] + hist["Close"]) / 3.0
    vol = hist["Volume"].replace(0, np.nan)
    if vol.sum() == 0 or vol.isna().all():
        return None
    return float(((typical * vol).cumsum() / vol.cumsum()).iloc[-1])


def calculate_relative_volume(today_hist, full_hist):
    try:
        today_vol = today_hist["Volume"].sum()
        past = full_hist[full_hist.index.date < today_hist.index[0].date()]
        if past.empty:
            return 1.0
        avg = past.groupby(past.index.date)["Volume"].sum().mean()
        return today_vol / avg if avg > 0 else 1.0
    except Exception:
        return 1.0


def get_opening_range(hist, minutes=15, bar_minutes=5):
    try:
        bars = max(1, minutes // bar_minutes)
        opening = hist.iloc[:bars]
        return float(opening["High"].max()), float(opening["Low"].min())
    except Exception:
        return None, None


def get_previous_day_levels(symbol):
    try:
        data = safe_download(f"{symbol}.NS", period="5d", interval="1d")
        if data is None or len(data) < 2:
            return None, None
        prev = data.iloc[-2]
        return float(prev["High"]), float(prev["Low"])
    except Exception:
        return None, None


def higher_timeframe_bias(hist, direction):
    """Multi-timeframe confirmation using EMA stack."""
    try:
        if len(hist) < 30:
            return False
        close = hist["Close"]
        ema9 = close.ewm(span=9, adjust=False).mean().iloc[-1]
        ema21 = close.ewm(span=21, adjust=False).mean().iloc[-1]
        price = close.iloc[-1]
        if direction == "BUY":
            return ema9 > ema21 and price > ema21
        return ema9 < ema21 and price < ema21
    except Exception:
        return False


def scan_stocks(tickers, strategy="Trade Guru Confluence", min_change=1.5,
                stop_pct=0.8, interval="5m"):
    if strategy not in INTRADAY_STRATEGIES:
        return pd.DataFrame()

    if not is_good_time():
        return pd.DataFrame()

    candidates = []
    bar_minutes = 15 if interval == "15m" else 5
    nifty_ok = is_nifty_bullish()
    nifty_change = get_nifty_change()
    period = "5d" if interval == "5m" else "10d"

    for ticker in tickers:
        try:
            symbol = str(ticker).replace(".NS", "").strip().upper()
            if not symbol or symbol in AVOID_LIST:
                continue

            full_hist = safe_download(f"{symbol}.NS", period=period, interval=interval)
            if full_hist is None:
                continue

            if full_hist.index.tz is None:
                full_hist = full_hist.tz_localize("UTC").tz_convert(IST)
            else:
                full_hist = full_hist.tz_convert(IST)

            today = full_hist.index[-1].date()
            today_hist = full_hist[full_hist.index.date == today]
            if today_hist.empty or len(today_hist) < 5:
                continue

            ltp = float(today_hist["Close"].iloc[-1])
            open_p = float(today_hist["Open"].iloc[0])
            if ltp <= 0 or open_p <= 0:
                continue

            change_pct = (ltp - open_p) / open_p * 100
            # Skip extreme gaps that often reverse (simple avoid filter)
            if abs(change_pct) > 8.0:
                continue

            rel_vol = calculate_relative_volume(today_hist, full_hist)
            vwap = calculate_vwap(today_hist)
            if vwap is None:
                continue

            above_vwap = ltp > vwap
            or_high, or_low = get_opening_range(today_hist, 15, bar_minutes)
            pdh, pdl = get_previous_day_levels(symbol)

            score = 0
            reasons = []
            proposed_dir = "BUY" if change_pct > 0 else "SELL"

            # Relative strength vs Nifty (sector/market proxy)
            rs = change_pct - nifty_change
            if (proposed_dir == "BUY" and rs > 0.5) or (proposed_dir == "SELL" and rs < -0.5):
                score += 2
                reasons.append("RS")

            if abs(change_pct) >= max(min_change * 0.75, 0.8):
                score += 2
                reasons.append("Momentum")

            if rel_vol >= 2.0:
                score += 3
                reasons.append("High RelVol")
            elif rel_vol >= 1.5:
                score += 2
                reasons.append("RelVol")
            else:
                continue  # enforce strong volume

            if (change_pct > 0 and above_vwap) or (change_pct < 0 and not above_vwap):
                score += 2
                reasons.append("VWAP")

            if or_high and ltp > or_high and above_vwap:
                score += 2
                reasons.append("ORB15")
            elif or_low and ltp < or_low and not above_vwap:
                score += 2
                reasons.append("ORB15")

            if pdh and ltp > pdh and above_vwap:
                score += 1
                reasons.append("PDH")
            elif pdl and ltp < pdl and not above_vwap:
                score += 1
                reasons.append("PDL")

            if higher_timeframe_bias(today_hist, proposed_dir):
                score += 2
                reasons.append("HTF")

            # Stricter final gate
            min_score = 8
            if score < min_score:
                continue

            # Market regime gate
            if proposed_dir == "BUY" and not nifty_ok:
                continue

            stop = ltp * (1 - stop_pct / 100) if proposed_dir == "BUY" else ltp * (1 + stop_pct / 100)
            risk = abs(ltp - stop)
            if risk / ltp < 0.004:
                continue

            target = ltp + risk * 2.0 if proposed_dir == "BUY" else ltp - risk * 2.0
            risk_adjusted = round(score / (risk / ltp * 100 + 0.1), 2)

            candidates.append({
                "Symbol": symbol,
                "LTP": round(ltp, 2),
                "Change %": round(change_pct, 2),
                "Rel Volume": round(rel_vol, 2),
                "RS vs Nifty": round(rs, 2),
                "Signal": " + ".join(reasons),
                "Direction": proposed_dir,
                "Entry": round(ltp, 2),
                "Stop Loss": round(stop, 2),
                "Target": round(target, 2),
                "Score": score,
                "Risk Adj Score": risk_adjusted,
            })
        except Exception:
            continue

    if not candidates:
        return pd.DataFrame()

    df = pd.DataFrame(candidates)
    # Risk-adjusted ranking
    df = df.sort_values(["Risk Adj Score", "Score", "Rel Volume"], ascending=False).reset_index(drop=True)
    return df


def scan_swing_stocks(tickers, strategy="Trade Guru Confluence", min_change=2.0,
                      target_r=2.5, **kwargs):
    """Placeholder — replace with your original swing logic if needed."""
    return pd.DataFrame()