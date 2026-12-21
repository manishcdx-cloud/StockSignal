import yfinance as yf
import pandas as pd

def calculate_vwap(hist):
    typical = (hist["High"] + hist["Low"] + hist["Close"]) / 3
    vwap = (typical * hist["Volume"]).cumsum() / hist["Volume"].cumsum()
    return vwap.iloc[-1] if not vwap.empty else None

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

def strategy_rsi_bb_squeeze(hist):
    if len(hist) < 30:
        return None, None
    df = hist.copy()
    df["SMA"] = df["Close"].rolling(20).mean()
    df["STD"] = df["Close"].rolling(20).std()
    df["Upper"] = df["SMA"] + 2 * df["STD"]
    df["Lower"] = df["SMA"] - 2 * df["STD"]
    df["Bandwidth"] = (df["Upper"] - df["Lower"]) / df["SMA"]
    delta = df["Close"].diff()
    gain = delta.where(delta > 0, 0).rolling(14).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(14).mean()
    rs = gain / loss
    df["RSI"] = 100 - (100 / (1 + rs))
    last = df.iloc[-1]
    prev = df.iloc[-2]
    avg_bw = df["Bandwidth"].tail(20).mean()
    is_squeeze = last["Bandwidth"] < avg_bw * 0.7
    bullish_div = (last["Close"] < prev["Close"]) and (last["RSI"] > prev["RSI"]) and last["RSI"] < 40
    bearish_div = (last["Close"] > prev["Close"]) and (last["RSI"] < prev["RSI"]) and last["RSI"] > 60
    if is_squeeze and bullish_div:
        return "RSI+BB Squeeze Long", "BUY"
    if is_squeeze and bearish_div:
        return "RSI+BB Squeeze Short", "SELL"
    return None, None

def strategy_ema_crossover(hist):
    if len(hist) < 60:
        return None, None
    df = hist.copy()
    df["EMA20"] = df["Close"].ewm(span=20, adjust=False).mean()
    df["EMA50"] = df["Close"].ewm(span=50, adjust=False).mean()
    last = df.iloc[-1]
    prev = df.iloc[-2]
    if prev["EMA20"] <= prev["EMA50"] and last["EMA20"] > last["EMA50"] and last["Close"] > last["EMA20"]:
        return "EMA Cross Long", "BUY"
    if prev["EMA20"] >= prev["EMA50"] and last["EMA20"] < last["EMA50"] and last["Close"] < last["EMA20"]:
        return "EMA Cross Short", "SELL"
    return None, None

def scan_stocks(tickers, strategy="Trade Guru Confluence", min_change=1.8):
    candidates = []
    for ticker in tickers:
        try:
            symbol = str(ticker).replace(".NS", "")
            hist = yf.Ticker(f"{symbol}.NS").history(period="1d", interval="5m")
            if len(hist) < 15:
                continue
            ltp = float(hist["Close"].iloc[-1])
            open_p = float(hist["Open"].iloc[0])
            vol = int(hist["Volume"].sum())
            avg_vol = hist["Volume"].mean() * len(hist) if len(hist) > 0 else 1
            rel_vol = vol / avg_vol if avg_vol > 0 else 0
            change_pct = ((ltp - open_p) / open_p) * 100 if open_p > 0 else 0
            vwap = calculate_vwap(hist)
            above_vwap = ltp > vwap if vwap else False
            signal = None
            direction = None
            score_points = 0

            if strategy == "Trade Guru Confluence":
                reasons = []
                if abs(change_pct) >= min_change:
                    score_points += 1
                    reasons.append("Momentum")
                if rel_vol > 1.5:
                    score_points += 1
                    reasons.append("High RelVol")
                if (change_pct > 0 and above_vwap) or (change_pct < 0 and not above_vwap):
                    score_points += 1
                    reasons.append("VWAP")
                or_high, or_low = get_opening_range(hist, 15)
                if or_high and ((ltp > or_high and above_vwap) or (ltp < or_low and not above_vwap)):
                    score_points += 1
                    reasons.append("ORB15")
                pdh, pdl = get_previous_day_levels(symbol)
                if pdh and ((ltp > pdh and above_vwap) or (ltp < pdl and not above_vwap)):
                    score_points += 1
                    reasons.append("PDH/PDL")
                if or_high and or_low:
                    or_range = or_high - or_low
                    day_range = hist["High"].max() - hist["Low"].min()
                    if day_range > 0 and (or_range / day_range) < 0.3:
                        score_points += 1
                        reasons.append("Narrow CPR")
                # New strategies in confluence
                rsi_sig, _ = strategy_rsi_bb_squeeze(hist)
                if rsi_sig:
                    score_points += 1
                    reasons.append("RSI+BB")
                ema_sig, _ = strategy_ema_crossover(hist)
                if ema_sig:
                    score_points += 1
                    reasons.append("EMA Cross")
                if score_points >= 3:
                    direction = "BUY" if change_pct > 0 else "SELL"
                    signal = " + ".join(reasons)

            elif strategy == "Momentum + VWAP":
                if abs(change_pct) >= min_change and rel_vol > 1.5:
                    direction = "BUY" if change_pct > 0 else "SELL"
                    if (direction == "BUY" and above_vwap) or (direction == "SELL" and not above_vwap):
                        signal = "Momentum"

            elif strategy == "ORB 15min":
                or_high, or_low = get_opening_range(hist, 15)
                if or_high and ltp > or_high and above_vwap and rel_vol > 1.3:
                    signal, direction = "ORB 15 Long", "BUY"
                elif or_low and ltp < or_low and not above_vwap and rel_vol > 1.3:
                    signal, direction = "ORB 15 Short", "SELL"

            elif strategy == "ORB 30min + VWAP":
                or_high, or_low = get_opening_range(hist, 30)
                if or_high and ltp > or_high and above_vwap and rel_vol > 1.2:
                    signal, direction = "ORB 30 Long", "BUY"
                elif or_low and ltp < or_low and not above_vwap and rel_vol > 1.2:
                    signal, direction = "ORB 30 Short", "SELL"

            elif strategy == "Previous Day High/Low Breakout":
                pdh, pdl = get_previous_day_levels(symbol)
                if pdh and ltp > pdh and above_vwap and rel_vol > 1.3:
                    signal, direction = "PDH Breakout", "BUY"
                elif pdl and ltp < pdl and not above_vwap and rel_vol > 1.3:
                    signal, direction = "PDL Breakdown", "SELL"

            elif strategy == "Narrow CPR Breakout":
                or_high, or_low = get_opening_range(hist, 15)
                if or_high and or_low:
                    or_range = or_high - or_low
                    day_range = hist["High"].max() - hist["Low"].min()
                    if day_range > 0 and (or_range / day_range) < 0.25 and rel_vol > 1.2:
                        if ltp > or_high and above_vwap:
                            signal, direction = "Narrow CPR Long", "BUY"
                        elif ltp < or_low and not above_vwap:
                            signal, direction = "Narrow CPR Short", "SELL"

            elif strategy == "Gap & Go":
                try:
                    prev_close = yf.Ticker(f"{symbol}.NS").history(period="2d")["Close"].iloc[-2]
                    gap_pct = ((open_p - prev_close) / prev_close) * 100
                    if abs(gap_pct) >= 1.5 and rel_vol > 1.5:
                        if gap_pct > 0 and ltp > open_p and above_vwap:
                            signal, direction = "Gap & Go Long", "BUY"
                        elif gap_pct < 0 and ltp < open_p and not above_vwap:
                            signal, direction = "Gap & Go Short", "SELL"
                except Exception:
                    pass

            elif strategy == "RSI Divergence + BB Squeeze":
                signal, direction = strategy_rsi_bb_squeeze(hist)

            elif strategy == "EMA Crossover (20/50)":
                signal, direction = strategy_ema_crossover(hist)

            if signal and direction:
                candidates.append({
                    "Symbol": symbol,
                    "LTP": round(ltp, 2),
                    "Change %": round(change_pct, 2),
                    "Rel Volume": round(rel_vol, 2),
                    "VWAP": round(vwap, 2) if vwap else None,
                    "Signal": signal,
                    "Direction": direction,
                    "Score": abs(change_pct) * rel_vol + (score_points * 5 if strategy == "Trade Guru Confluence" else 0)
                })
        except Exception:
            continue

    if not candidates:
        return pd.DataFrame()
    df = pd.DataFrame(candidates).sort_values("Score", ascending=False).head(10)
    return df.reset_index(drop=True)