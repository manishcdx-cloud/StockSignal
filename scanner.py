import pandas as pd
import numpy as np
import yfinance as yf
import pytz

IST = pytz.timezone("Asia/Kolkata")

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

INTRADAY_STRATEGIES = [s for s, tag in STRATEGY_TAGS.items() if tag in ("intraday", "hybrid")]
SWING_STRATEGIES = [s for s, tag in STRATEGY_TAGS.items() if tag in ("swing", "hybrid")]
ALL_STRATEGIES = list(STRATEGY_TAGS.keys())


def is_nifty_bullish():
    try:
        nifty = yf.download("^NSEI", period="30d", interval="1d", progress=False, auto_adjust=True)
        if nifty.empty or len(nifty) < 20:
            return True
        ema20 = nifty["Close"].ewm(span=20).mean().iloc[-1]
        return float(nifty["Close"].iloc[-1]) > float(ema20)
    except Exception:
        return True


def calculate_vwap(hist):
    if hist is None or hist.empty:
        return None
    typical = (hist["High"] + hist["Low"] + hist["Close"]) / 3
    cum_vol = hist["Volume"].cumsum()
    if cum_vol.iloc[-1] == 0:
        return None
    return ((typical * hist["Volume"]).cumsum() / cum_vol).iloc[-1]


def calculate_atr(hist, period=14):
    if hist is None or len(hist) < period + 1:
        return None
    high = hist["High"]
    low = hist["Low"]
    close = hist["Close"]
    tr = pd.concat([
        high - low,
        (high - close.shift()).abs(),
        (low - close.shift()).abs()
    ], axis=1).max(axis=1)
    return tr.rolling(period).mean().iloc[-1]


def calculate_relative_volume(today_hist, full_hist):
    if today_hist is None or full_hist is None or today_hist.empty:
        return 0.0
    today_vol = today_hist["Volume"].sum()
    past = full_hist[full_hist.index.date < today_hist.index[0].date()]
    if past.empty:
        return 1.0
    avg = past.groupby(past.index.date)["Volume"].sum().mean()
    return today_vol / avg if avg > 0 else 1.0


def get_opening_range(hist, minutes=15, bar_minutes=5):
    if hist is None or hist.empty:
        return None, None
    bars = max(1, minutes // bar_minutes)
    opening = hist.iloc[:bars]
    return float(opening["High"].max()), float(opening["Low"].min())


def get_previous_day_levels(symbol):
    try:
        data = yf.Ticker(f"{symbol}.NS").history(period="5d", interval="1d")
        if len(data) < 2:
            return None, None
        prev = data.iloc[-2]
        return float(prev["High"]), float(prev["Low"])
    except Exception:
        return None, None


def higher_timeframe_bias(hist, direction):
    if hist is None or len(hist) < 30:
        return False
    try:
        close = hist["Close"]
        ema9 = close.ewm(span=9).mean().iloc[-1]
        ema21 = close.ewm(span=21).mean().iloc[-1]
        if direction == "BUY":
            return ema9 > ema21
        else:
            return ema9 < ema21
    except Exception:
        return False


def strategy_supertrend(hist):
    # Simplified placeholder – keep your original if you have a full implementation
    return None, None


def strategy_macd(hist):
    # Simplified placeholder – keep your original if you have a full implementation
    return None, None


def validate_hist(hist, interval="5m"):
    return hist is not None and not hist.empty and len(hist) >= 5


def get_today_session(hist):
    if hist is None or hist.empty:
        return hist
    today = hist.index[-1].date()
    return hist[hist.index.date == today]


def is_early_session():
    from datetime import datetime
    now = datetime.now(IST)
    return now.hour == 9 and now.minute < 45


def scan_stocks(tickers, strategy="Trade Guru Confluence", min_change=1.5,
                stop_pct=0.6, interval="5m"):
    if strategy not in INTRADAY_STRATEGIES:
        return pd.DataFrame()

    candidates = []
    bar_minutes = 15 if interval == "15m" else 5
    nifty_ok = is_nifty_bullish()

    for ticker in tickers:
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

            or_high, or_low = get_opening_range(today_hist, 15, bar_minutes)
            pdh, pdl = get_previous_day_levels(symbol)

            signal = None
            direction = None
            score = 0
            reasons = []

            if strategy == "Trade Guru Confluence":
                proposed_dir = "BUY" if change_pct > 0 else "SELL"

                if abs(change_pct) >= max(min_change * 0.75, 0.70):
                    score += 2
                    reasons.append("Momentum")

                if rel_vol >= 1.8:
                    score += 2
                    reasons.append("High RelVol")
                elif rel_vol >= 1.3:
                    score += 1
                    reasons.append("RelVol")

                if (change_pct > 0 and above_vwap) or (change_pct < 0 and not above_vwap):
                    score += 2
                    reasons.append("VWAP")

                if or_high is not None:
                    if ltp > or_high and above_vwap:
                        score += 2
                        reasons.append("ORB15")
                    elif ltp < or_low and not above_vwap:
                        score += 2
                        reasons.append("ORB15")

                if pdh is not None and ltp > pdh and above_vwap:
                    score += 1
                    reasons.append("PDH")
                elif pdl is not None and ltp < pdl and not above_vwap:
                    score += 1
                    reasons.append("PDL")

                if higher_timeframe_bias(today_hist, proposed_dir):
                    score += 2
                    reasons.append("HTF")

                st_sig, _ = strategy_supertrend(today_hist)
                if st_sig is not None:
                    score += 1
                    reasons.append("Supertrend")

                macd_sig, _ = strategy_macd(full_hist)
                if macd_sig is not None:
                    score += 1
                    reasons.append("MACD")

                if score >= 5 and abs(change_pct) >= 0.70:
                    # Nifty regime filter for longs
                    if proposed_dir == "BUY" and not nifty_ok:
                        pass
                    else:
                        signal = " + ".join(reasons)
                        direction = proposed_dir

            # Add other strategies here if needed (keep your original blocks)

            if signal and direction:
                stop = ltp * (1 - stop_pct / 100) if direction == "BUY" else ltp * (1 + stop_pct / 100)
                risk = abs(ltp - stop)
                target = ltp + risk * 2 if direction == "BUY" else ltp - risk * 2

                candidates.append({
                    "Symbol": symbol,
                    "LTP": round(ltp, 2),
                    "Change %": round(change_pct, 2),
                    "Rel Volume": round(rel_vol, 2),
                    "Signal": signal,
                    "Direction": direction,
                    "Entry": round(ltp, 2),
                    "Stop Loss": round(stop, 2),
                    "Target": round(target, 2),
                    "Score": score,
                })
        except Exception:
            continue

    return pd.DataFrame(candidates)


# Placeholder for swing scanner – keep your original scan_swing_stocks if needed
def scan_swing_stocks(tickers, strategy="Trade Guru Confluence", min_change=2.0):
    return pd.DataFrame()