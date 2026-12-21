import yfinance as yf
import pandas as pd
from datetime import datetime
import pytz

def get_opening_range(hist):
    """Returns high and low of the first 15 minutes (approx first 3 candles of 5m)."""
    if len(hist) < 3:
        return None, None
    or_high = hist["High"].iloc[:3].max()
    or_low = hist["Low"].iloc[:3].min()
    return or_high, or_low

def calculate_vwap(hist):
    """Simple session VWAP approximation."""
    typical = (hist["High"] + hist["Low"] + hist["Close"]) / 3
    vwap = (typical * hist["Volume"]).cumsum() / hist["Volume"].cumsum()
    return vwap.iloc[-1] if not vwap.empty else None

def scan_stocks(tickers, min_change=1.8):
    candidates = []
    ist = pytz.timezone("Asia/Kolkata")
    now = datetime.now(ist)

    for ticker in tickers:
        try:
            symbol = str(ticker).replace(".NS", "")
            yf_ticker = f"{symbol}.NS"

            hist = yf.Ticker(yf_ticker).history(period="1d", interval="5m")
            if len(hist) < 10:
                continue

            open_p = float(hist["Open"].iloc[0])
            ltp = float(hist["Close"].iloc[-1])
            vol = int(hist["Volume"].sum())
            avg_vol = hist["Volume"].mean() * len(hist) if len(hist) > 0 else 1

            if open_p <= 0:
                continue

            change_pct = ((ltp - open_p) / open_p) * 100
            rel_volume = vol / avg_vol if avg_vol > 0 else 0

            # VWAP
            vwap = calculate_vwap(hist)
            above_vwap = ltp > vwap if vwap else False

            # Opening Range
            or_high, or_low = get_opening_range(hist)
            orb_signal = None
            if or_high and or_low:
                if ltp > or_high and above_vwap:
                    orb_signal = "ORB Long"
                elif ltp < or_low and not above_vwap:
                    orb_signal = "ORB Short"

            # Filters
            if abs(change_pct) >= min_change and rel_volume > 1.5 and vol > 100000:
                direction = "BUY" if change_pct > 0 else "SELL"
                # VWAP filter: only take trades in direction of VWAP
                if (direction == "BUY" and above_vwap) or (direction == "SELL" and not above_vwap):
                    candidates.append({
                        "Symbol": symbol,
                        "LTP": round(ltp, 2),
                        "Change %": round(change_pct, 2),
                        "Rel Volume": round(rel_volume, 2),
                        "VWAP": round(vwap, 2) if vwap else None,
                        "ORB": orb_signal or "-",
                        "Direction": direction,
                        "Score": abs(change_pct) * rel_volume
                    })
        except Exception:
            continue

    if not candidates:
        return pd.DataFrame()

    df = pd.DataFrame(candidates).sort_values("Score", ascending=False).head(10)
    return df.reset_index(drop=True)