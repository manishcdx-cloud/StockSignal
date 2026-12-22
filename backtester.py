import yfinance as yf
import pandas as pd
from datetime import datetime, timedelta
import pytz

def backtest_strategy(tickers, days=30, min_change=1.5, stop_pct=1.2, target_r=2.0, risk_pct=0.5):
    """
    Improved backtester with better error handling and ATR-aware stops.
    """
    trades = []
    capital = 100000.0
    equity = [capital]
    errors = []

    end_date = datetime.now()
    start_date = end_date - timedelta(days=days + 5)  # buffer for weekends

    # Limit number of tickers for reasonable runtime
    test_tickers = tickers[:30] if len(tickers) > 30 else tickers

    for ticker in test_tickers:
        try:
            symbol = str(ticker).replace(".NS", "")
            yf_ticker = f"{symbol}.NS"

            hist = yf.Ticker(yf_ticker).history(
                start=start_date.strftime("%Y-%m-%d"),
                end=end_date.strftime("%Y-%m-%d"),
                interval="5m",
                auto_adjust=True
            )

            if hist.empty or len(hist) < 100:
                continue

            # Convert to IST if needed
            if hist.index.tz is None:
                hist = hist.tz_localize("UTC").tz_convert("Asia/Kolkata")
            else:
                hist = hist.tz_convert("Asia/Kolkata")

            # Group by date for daily sessions
            hist["Date"] = hist.index.date
            unique_dates = hist["Date"].unique()

            for date in unique_dates[-days:]:  # last N days
                day_data = hist[hist["Date"] == date]
                if len(day_data) < 30:
                    continue

                for i in range(20, len(day_data) - 5):
                    window = day_data.iloc[:i+1]
                    ltp = float(window["Close"].iloc[-1])
                    open_p = float(day_data["Open"].iloc[0])

                    if open_p <= 0:
                        continue

                    change_pct = ((ltp - open_p) / open_p) * 100
                    vol = window["Volume"].sum()
                    avg_vol = day_data["Volume"].mean() * len(window)
                    rel_vol = vol / avg_vol if avg_vol > 0 else 0

                    # Simple VWAP
                    typical = (window["High"] + window["Low"] + window["Close"]) / 3
                    vwap_series = (typical * window["Volume"]).cumsum() / window["Volume"].cumsum()
                    vwap = float(vwap_series.iloc[-1])
                    above_vwap = ltp > vwap

                    # Basic valid setup (momentum + volume + VWAP)
                    if abs(change_pct) < min_change or rel_vol < 1.4:
                        continue

                    direction = "BUY" if change_pct > 0 and above_vwap else "SELL" if change_pct < 0 and not above_vwap else None
                    if not direction:
                        continue

                    entry = ltp

                    # ATR-based stop (fallback to % if ATR fails)
                    try:
                        high_low = window["High"] - window["Low"]
                        high_close = (window["High"] - window["Close"].shift()).abs()
                        low_close = (window["Low"] - window["Close"].shift()).abs()
                        tr = pd.concat([high_low, high_close, low_close], axis=1).max(axis=1)
                        atr = tr.rolling(14).mean().iloc[-1]
                        if pd.isna(atr) or atr <= 0:
                            atr = entry * (stop_pct / 100)
                    except:
                        atr = entry * (stop_pct / 100)

                    sl_distance = atr * 1.5  # 1.5x ATR
                    if direction == "BUY":
                        stop = entry - sl_distance
                        target = entry + sl_distance * target_r
                    else:
                        stop = entry + sl_distance
                        target = entry - sl_distance * target_r

                    # Position size
                    risk_amount = capital * (risk_pct / 100)
                    qty = max(int(risk_amount / sl_distance), 1)

                    # Look ahead for exit
                    future = day_data.iloc[i+1:i+30]
                    exit_price = entry
                    result = "OPEN"

                    for _, row in future.iterrows():
                        price = row["Close"]
                        if direction == "BUY":
                            if price >= target:
                                exit_price = target
                                result = "WIN"
                                break
                            if price <= stop:
                                exit_price = stop
                                result = "LOSS"
                                break
                        else:
                            if price <= target:
                                exit_price = target
                                result = "WIN"
                                break
                            if price >= stop:
                                exit_price = stop
                                result = "LOSS"
                                break

                    if result == "OPEN" and not future.empty:
                        exit_price = future["Close"].iloc[-1]
                        if direction == "BUY":
                            result = "WIN" if exit_price > entry else "LOSS"
                        else:
                            result = "WIN" if exit_price < entry else "LOSS"

                    pnl = (exit_price - entry) * qty if direction == "BUY" else (entry - exit_price) * qty
                    r_multiple = pnl / (sl_distance * qty) if sl_distance > 0 else 0

                    trades.append({
                        "Symbol": symbol,
                        "Date": str(date),
                        "Direction": direction,
                        "Entry": round(entry, 2),
                        "Exit": round(exit_price, 2),
                        "Stop": round(stop, 2),
                        "Target": round(target, 2),
                        "Qty": qty,
                        "P&L": round(pnl, 2),
                        "R": round(r_multiple, 2),
                        "Result": result
                    })

                    capital += pnl
                    equity.append(capital)

        except Exception as e:
            errors.append(f"{symbol}: {str(e)}")
            continue

    if not trades:
        error_msg = "No trades generated. Try increasing days or lowering min_change."
        if errors:
            error_msg += f" (Some data errors: {len(errors)} symbols)"
        return {"error": error_msg}, pd.DataFrame(), equity

    df = pd.DataFrame(trades)
    wins = len(df[df["Result"] == "WIN"])
    total = len(df)
    win_rate = (wins / total * 100) if total > 0 else 0
    avg_r = df["R"].mean() if total > 0 else 0
    total_pnl = df["P&L"].sum()

    summary = {
        "Total Trades": total,
        "Win Rate": f"{win_rate:.1f}%",
        "Average R": round(avg_r, 2),
        "Total P&L": round(total_pnl, 2),
        "Final Equity": round(capital, 2),
        "Symbols Tested": len(test_tickers)
    }

    return summary, df, equity