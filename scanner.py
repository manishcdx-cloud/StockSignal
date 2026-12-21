import yfinance as yf
import pandas as pd

def scan_stocks(tickers, min_change=1.8):
    """
    Scans the given list of tickers and returns the top 10 setups
    based on % change and relative volume.
    """
    candidates = []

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

            # Strict filters
            if abs(change_pct) >= min_change and rel_volume > 1.5 and vol > 100000:
                candidates.append({
                    "Symbol": symbol,
                    "LTP": round(ltp, 2),
                    "Change %": round(change_pct, 2),
                    "Rel Volume": round(rel_volume, 2),
                    "Volume": vol,
                    "Direction": "BUY" if change_pct > 0 else "SELL",
                    "Score": abs(change_pct) * rel_volume
                })
        except Exception:
            continue

    if not candidates:
        return pd.DataFrame()

    df = pd.DataFrame(candidates)
    df = df.sort_values("Score", ascending=False).head(10)
    return df.reset_index(drop=True)