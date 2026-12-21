import yfinance as yf
import pandas as pd
from datetime import datetime, timedelta

def backtest_strategy(tickers, days=30, min_change=1.8, stop_pct=0.8, target_r=2.0, risk_pct=1.0):
    """
    Simple backtest of the current strategy on historical 5-minute data.
    Returns summary stats and list of trades.
    """
    trades = []
    capital = 100000.0
    equity = [capital]

    end_date = datetime.now()
    start_date = end_date - timedelta(days=days)

    for ticker in tickers[:50]:  # Limit for speed (you can increase later)
        try:
            symbol = str(ticker).replace(".NS", "")
            yf_ticker = f"{symbol}.NS"

            hist = yf.Ticker(yf_ticker).history(start=start_date, end=end_date, interval="5m")
            if len(hist) < 50:
                continue

            for i in range(20, len(hist) - 10):
                window = hist.iloc[:i+1]
                if len(window) < 15:
                    continue

                open_p = float(window["Open"].iloc[0])
                ltp = float(window["Close"].iloc[-1])
                vol = int(window["Volume"].sum())
                avg_vol = window["Volume"].mean() * len(window)

                if open_p <= 0:
                    continue

                change_pct = ((ltp - open_p) / open_p) * 100
                rel_vol = vol / avg_vol if avg_vol > 0 else 0

                # VWAP
                typical = (window["High"] + window["Low"] + window["Close"]) / 3
                vwap = (typical * window["Volume"]).cumsum() / window["Volume"].cumsum()
                current_vwap = vwap.iloc[-1]
                above_vwap = ltp > current_vwap

                direction = "BUY" if change_pct > 0 else "SELL"
                valid = abs(change_pct) >= min_change and rel_vol > 1.5 and vol > 50000
                valid = valid and ((direction == "BUY" and above_vwap) or (direction == "SELL" and not above_vwap))

                if valid:
                    entry = ltp
                    risk_amount = capital * (risk_pct / 100)
                    sl_distance = entry * (stop_pct / 100)
                    qty = int(risk_amount / sl_distance) if sl_distance > 0 else 1
                    qty = max(qty, 1)

                    # Look ahead for exit (next 20 candles or end)
                    future = hist.iloc[i+1:i+21]
                    exit_price = entry
                    result = "OPEN"

                    for _, row in future.iterrows():
                        price = row["Close"]
                        if direction == "BUY":
                            stop = entry * (1 - stop_pct / 100)
                            target = entry + (entry - stop) * target_r
                            if price >= target:
                                exit_price = target
                                result = "WIN"
                                break
                            if price <= stop:
                                exit_price = stop
                                result = "LOSS"
                                break
                        else:
                            stop = entry * (1 + stop_pct / 100)
                            target = entry - (stop - entry) * target_r
                            if price <= target:
                                exit_price = target
                                result = "WIN"
                                break
                            if price >= stop:
                                exit_price = stop
                                result = "LOSS"
                                break

                    if result == "OPEN":
                        exit_price = future["Close"].iloc[-1] if not future.empty else entry
                        result = "WIN" if (exit_price > entry and direction == "BUY") or (exit_price < entry and direction == "SELL") else "LOSS"

                    pnl = (exit_price - entry) * qty if direction == "BUY" else (entry - exit_price) * qty
                    r_multiple = pnl / (sl_distance * qty) if sl_distance > 0 else 0

                    trades.append({
                        "Symbol": symbol,
                        "Direction": direction,
                        "Entry": round(entry, 2),
                        "Exit": round(exit_price, 2),
                        "P&L": round(pnl, 2),
                        "R": round(r_multiple, 2),
                        "Result": result
                    })

                    capital += pnl
                    equity.append(capital)

        except Exception:
            continue

    if not trades:
        return {"error": "No trades generated"}, pd.DataFrame(), equity

    df = pd.DataFrame(trades)
    wins = len(df[df["Result"] == "WIN"])
    total = len(df)
    win_rate = wins / total * 100 if total > 0 else 0
    avg_r = df["R"].mean()
    total_pnl = df["P&L"].sum()

    summary = {
        "Total Trades": total,
        "Win Rate": f"{win_rate:.1f}%",
        "Average R": round(avg_r, 2),
        "Total P&L": round(total_pnl, 2),
        "Final Equity": round(capital, 2)
    }

    return summary, df, equity