import yfinance as yf
import pandas as pd
from datetime import datetime
import pytz

def get_today_session(hist):
    if hist.empty:
        return hist
    ist = pytz.timezone("Asia/Kolkata")
    today = datetime.now(ist).date()
    hist = hist.tz_convert(ist) if hist.index.tz else hist.tz_localize("UTC").tz_convert(ist)
    return hist[hist.index.date == today]

def calculate_vwap(hist):
    if hist.empty or hist["Volume"].sum() == 0:
        return None
    typical = (hist["High"] + hist["Low"] + hist["Close"]) / 3
    vwap = (typical * hist["Volume"]).cumsum() / hist["Volume"].cumsum()
    return float(vwap.iloc[-1])

def get_opening_range(hist, minutes=15):
    candles = max(1, minutes // 5)
    if len(hist) < candles:
        return None, None
    return float(hist["High"].iloc[:candles].max()), float(hist["Low"].iloc[:candles].min())

def get_previous_day_levels(symbol):
    try:
        daily = yf.Ticker(f"{symbol}.NS").history(period="5d")
        if len(daily) < 2:
            return None, None
        return float(daily["High"].iloc[-2]), float(daily["Low"].iloc[-2])
    except Exception:
        return None, None

def calculate_atr(hist, period=14):
    if hist is None or len(hist) < period + 1:
        return None
    high_low = hist["High"] - hist["Low"]
    high_close = (hist["High"] - hist["Close"].shift()).abs()
    low_close = (hist["Low"] - hist["Close"].shift()).abs()
    tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
    return float(tr.rolling(period).mean().iloc[-1])

def higher_timeframe_bias(hist_5m, side):
    try:
        df15 = hist_5m.resample("15min").agg({
            "Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"
        }).dropna()
        if len(df15) < 5:
            return True
        ema = df15["Close"].ewm(span=9, adjust=False).mean().iloc[-1]
        last_close = df15["Close"].iloc[-1]
        return (last_close > ema) if side == "BUY" else (last_close < ema)
    except Exception:
        return True

def get_structure_stop(hist, direction, lookback=12):
    if hist is None or len(hist) < lookback:
        return None
    recent = hist.tail(lookback)
    if direction == "BUY":
        return float(recent["Low"].min())
    else:
        return float(recent["High"].max())

def calculate_best_stop(hist, entry, direction, atr_multiplier=1.6, structure_lookback=12):
    if hist is None or len(hist) < 20:
        buffer = entry * 0.012
        return round(entry - buffer if direction == "BUY" else entry + buffer, 2)

    atr = calculate_atr(hist, 14)
    if atr is None or atr <= 0:
        atr = entry * 0.008

    structure = get_structure_stop(hist, direction, structure_lookback)

    if direction == "BUY":
        atr_stop = entry - (atr * atr_multiplier)
        if structure:
            structure_buffered = structure - (atr * 0.3)
            stop = min(atr_stop, structure_buffered)
        else:
            stop = atr_stop
        min_allowed = entry * 0.992
        max_allowed = entry * 0.975
        stop = max(min(stop, min_allowed), max_allowed)
    else:
        atr_stop = entry + (atr * atr_multiplier)
        if structure:
            structure_buffered = structure + (atr * 0.3)
            stop = max(atr_stop, structure_buffered)
        else:
            stop = atr_stop
        min_allowed = entry * 1.008
        max_allowed = entry * 1.025
        stop = min(max(stop, min_allowed), max_allowed)

    return round(stop, 2)

def calculate_target(entry, stop_price, direction, target_r=2.0):
    if direction == "BUY":
        risk = entry - stop_price
        if risk <= 0:
            return None
        return round(entry + risk * target_r, 2)
    else:
        risk = stop_price - entry
        if risk <= 0:
            return None
        return round(entry - risk * target_r, 2)

def strategy_supertrend(hist, period=10, multiplier=3.0):
    if len(hist) < period + 5:
        return None, None
    df = hist.copy()
    hl2 = (df["High"] + df["Low"]) / 2
    atr = calculate_atr(df, period)
    if atr is None:
        return None, None
    df["Upper"] = hl2 + multiplier * atr
    df["Lower"] = hl2 - multiplier * atr
    last = df.iloc[-1]
    prev = df.iloc[-2]
    if last["Close"] > last["Upper"] and prev["Close"] <= prev["Upper"]:
        return "Supertrend Long", "BUY"
    if last["Close"] < last["Lower"] and prev["Close"] >= prev["Lower"]:
        return "Supertrend Short", "SELL"
    return None, None

def strategy_macd(hist):
    if len(hist) < 35:
        return None, None
    df = hist.copy()
    exp1 = df["Close"].ewm(span=12, adjust=False).mean()
    exp2 = df["Close"].ewm(span=26, adjust=False).mean()
    macd = exp1 - exp2
    signal_line = macd.ewm(span=9, adjust=False).mean()
    if macd.iloc[-1] > signal_line.iloc[-1] and macd.iloc[-2] <= signal_line.iloc[-2]:
        return "MACD Cross Long", "BUY"
    if macd.iloc[-1] < signal_line.iloc[-1] and macd.iloc[-2] >= signal_line.iloc[-2]:
        return "MACD Cross Short", "SELL"
    return None, None

def scan_stocks(tickers, strategy="Trade Guru Confluence", min_change=1.5, stop_pct=0.6):
    candidates = []
    for ticker in tickers:
        try:
            symbol = str(ticker).replace(".NS", "")
            full_hist = yf.Ticker(f"{symbol}.NS").history(period="5d", interval="5m")
            if full_hist.empty:
                continue

            today_hist = get_today_session(full_hist)
            if len(today_hist) < 12:
                continue

            ltp = float(today_hist["Close"].iloc[-1])
            open_p = float(today_hist["Open"].iloc[0])
            vol_today = int(today_hist["Volume"].sum())

            prev_days = full_hist[full_hist.index.date != today_hist.index[0].date()]
            avg_prev_vol = prev_days["Volume"].mean() * len(today_hist) if len(prev_days) > 0 else today_hist["Volume"].mean() * len(today_hist)
            rel_vol = vol_today / avg_prev_vol if avg_prev_vol > 0 else 0

            change_pct = ((ltp - open_p) / open_p) * 100 if open_p > 0 else 0
            vwap = calculate_vwap(today_hist)
            above_vwap = ltp > vwap if vwap else False

            atr = calculate_atr(today_hist)
            if atr and vwap:
                dist_from_vwap = abs(ltp - vwap) / atr
                if dist_from_vwap > 1.8:
                    continue

            signal = None
            direction = None
            score = 0
            reasons = []

            if strategy == "Trade Guru Confluence":
                if abs(change_pct) >= min_change:
                    score += 2
                    reasons.append("Momentum")
                if rel_vol > 2.0:
                    score += 2
                    reasons.append("High RelVol")
                elif rel_vol > 1.5:
                    score += 1
                    reasons.append("RelVol")
                if (change_pct > 0 and above_vwap) or (change_pct < 0 and not above_vwap):
                    score += 2
                    reasons.append("VWAP")

                or_high, or_low = get_opening_range(today_hist, 15)
                if or_high and ((ltp > or_high and above_vwap) or (ltp < or_low and not above_vwap)):
                    score += 2
                    reasons.append("ORB15")

                pdh, pdl = get_previous_day_levels(symbol)
                if pdh and ((ltp > pdh and above_vwap) or (ltp < pdl and not above_vwap)):
                    score += 1
                    reasons.append("PDH/PDL")

                st_sig, _ = strategy_supertrend(today_hist)
                if st_sig:
                    score += 1
                    reasons.append("Supertrend")

                macd_sig, _ = strategy_macd(full_hist)
                if macd_sig:
                    score += 1
                    reasons.append("MACD")

                proposed_dir = "BUY" if change_pct > 0 else "SELL"
                if higher_timeframe_bias(today_hist, proposed_dir):
                    score += 2
                    reasons.append("HTF")

                if score >= 8:
                    direction = proposed_dir
                    signal = " + ".join(reasons)

            elif strategy == "Supertrend":
                signal, direction = strategy_supertrend(today_hist)
                if signal and (not higher_timeframe_bias(today_hist, direction) or rel_vol < 1.4):
                    signal = None

            elif strategy == "MACD Crossover":
                signal, direction = strategy_macd(full_hist)
                if signal and (not higher_timeframe_bias(today_hist, direction) or rel_vol < 1.4):
                    signal = None

            elif strategy == "Volume Breakout":
                if rel_vol > 2.2 and abs(change_pct) >= min_change:
                    direction = "BUY" if change_pct > 0 else "SELL"
                    if ((direction == "BUY" and above_vwap) or (direction == "SELL" and not above_vwap)) and higher_timeframe_bias(today_hist, direction):
                        signal = "Volume Breakout"

            elif strategy == "ORB 15min":
                or_high, or_low = get_opening_range(today_hist, 15)
                if or_high and ltp > or_high and above_vwap and rel_vol > 1.6 and higher_timeframe_bias(today_hist, "BUY"):
                    signal = "ORB 15 Long"
                    direction = "BUY"
                elif or_low and ltp < or_low and not above_vwap and rel_vol > 1.6 and higher_timeframe_bias(today_hist, "SELL"):
                    signal = "ORB 15 Short"
                    direction = "SELL"

            elif strategy == "Momentum + VWAP":
                if abs(change_pct) >= min_change and rel_vol > 1.7:
                    direction = "BUY" if change_pct > 0 else "SELL"
                    if ((direction == "BUY" and above_vwap) or (direction == "SELL" and not above_vwap)) and higher_timeframe_bias(today_hist, direction):
                        signal = "Momentum + HTF"

            if signal and direction:
                stop_price = calculate_best_stop(
                    today_hist,
                    entry=ltp,
                    direction=direction,
                    atr_multiplier=1.6,
                    structure_lookback=12
                )
                target_price = calculate_target(ltp, stop_price, direction, target_r=2.0)

                if target_price is None:
                    continue

                candidates.append({
                    "Symbol": symbol,
                    "LTP": round(ltp, 2),
                    "Entry": round(ltp, 2),
                    "Stop Loss": stop_price,
                    "Target": target_price,
                    "Change %": round(change_pct, 2),
                    "Rel Volume": round(rel_vol, 2),
                    "VWAP": round(vwap, 2) if vwap else None,
                    "Signal": signal,
                    "Direction": direction,
                    "Score": score if strategy == "Trade Guru Confluence" else None,
                    "Stop Method": "ATR+Structure"
                })

        except Exception:
            continue

    df = pd.DataFrame(candidates)
    if not df.empty and "Score" in df.columns:
        df = df.sort_values(by=["Score", "Rel Volume"], ascending=[False, False])
    elif not df.empty:
        df = df.sort_values(by="Rel Volume", ascending=False)
    return df