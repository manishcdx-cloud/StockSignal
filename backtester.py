import pandas as pd
import numpy as np
import yfinance as yf
import pytz
import time
from datetime import datetime, timedelta

IST = pytz.timezone("Asia/Kolkata")


def is_nifty_bullish():
    try:
        nifty = yf.download("^NSEI", period="40d", interval="1d", progress=False, auto_adjust=True)
        if nifty.empty or len(nifty) < 20:
            return True
        return float(nifty["Close"].iloc[-1]) > float(nifty["Close"].ewm(span=20).mean().iloc[-1])
    except Exception:
        return True


def safe_history(symbol, period="60d", interval="5m"):
    for _ in range(2):
        try:
            data = yf.Ticker(symbol).history(period=period, interval=interval, auto_adjust=True)
            if data is not None and not data.empty and len(data) > 10:
                if data.index.tz is None:
                    data = data.tz_localize("UTC").tz_convert(IST)
                else:
                    data = data.tz_convert(IST)
                return data
        except Exception:
            time.sleep(0.6)
    return None


def _day_vwap(upto):
    typical = (upto["High"] + upto["Low"] + upto["Close"]) / 3
    vol = upto["Volume"].replace(0, np.nan)
    return (typical * vol).cumsum() / vol.cumsum()


def _relative_volume(day, idx, prior_days):
    try:
        today_vol = day["Volume"].iloc[:idx + 1].sum()
        if not prior_days:
            return 1.0
        avg = np.mean([d["Volume"].sum() for d in prior_days[-5:]])
        return today_vol / avg if avg > 0 else 1.0
    except Exception:
        return 1.0


def _signal(strategy, day, idx, prior_days, min_change, stop_pct, target_r):
    try:
        upto = day.iloc[:idx + 1]
        if len(upto) < 4:
            return None

        close = float(upto["Close"].iloc[-1])
        day_open = float(day["Open"].iloc[0])
        if close <= 0 or day_open <= 0:
            return None

        change = (close / day_open - 1) * 100
        vwap = _day_vwap(upto).iloc[-1]
        if pd.isna(vwap):
            return None

        above_vwap = close > float(vwap)
        relvol = _relative_volume(day, idx, prior_days)

        prior = prior_days[-1] if prior_days else None
        pdh = float(prior["High"].max()) if prior is not None else None
        pdl = float(prior["Low"].min()) if prior is not None else None

        if strategy == "Trade Guru Confluence":
            proposed = "BUY" if change > 0 else "SELL"
            aligned = (proposed == "BUY" and above_vwap) or (proposed == "SELL" and not above_vwap)

            score = 0
            if abs(change) >= max(min_change * 0.75, 0.70):
                score += 2
            if relvol >= 1.8:
                score += 2
            elif relvol >= 1.3:
                score += 1
            if aligned:
                score += 2
            if pdh is not None and ((proposed == "BUY" and close > pdh) or (proposed == "SELL" and close < pdl)):
                score += 1

            if score >= 5 and aligned and abs(change) >= 0.70:
                if proposed == "BUY" and not is_nifty_bullish():
                    return None
                return proposed, f"Confluence ({score})"

        return None
    except Exception:
        return None


def backtest_strategy(
    tickers,
    days=30,
    min_change=1.5,
    stop_pct=1.2,
    target_r=2.0,
    risk_pct=0.5,
    strategy="Trade Guru Confluence",
    max_open_positions=6,
    max_portfolio_risk_pct=1.0,
    slippage_pct=0.05,
    cost_pct=0.05,
):
    """Compatible with app.py call signature."""
    trades = []
    equity = 100000.0
    peak = equity
    max_dd = 0.0

    end = datetime.now()
    start = end - timedelta(days=days + 10)

    for symbol in tickers[:40]:  # limit to avoid rate limits
        try:
            hist = safe_history(f"{symbol}.NS", period=f"{days+15}d", interval="5m")
            if hist is None or hist.empty:
                continue

            # Group by day
            hist["date"] = hist.index.date
            days_list = sorted(hist["date"].unique())

            for d in days_list[-days:]:
                day = hist[hist["date"] == d].copy()
                if len(day) < 10:
                    continue

                prior_days = [hist[hist["date"] == pd] for pd in days_list if pd < d][-5:]

                for idx in range(5, len(day) - 1):
                    sig = _signal(strategy, day, idx, prior_days, min_change, stop_pct, target_r)
                    if not sig:
                        continue

                    direction, signal_name = sig
                    entry_price = float(day["Open"].iloc[idx + 1])
                    if direction == "BUY":
                        entry_price *= (1 + slippage_pct / 100)
                    else:
                        entry_price *= (1 - slippage_pct / 100)

                    risk_per_share = entry_price * (stop_pct / 100)
                    if risk_per_share <= 0:
                        continue

                    qty = int((equity * risk_pct / 100) / risk_per_share)
                    if qty <= 0:
                        continue

                    # Simple exit simulation (next few bars)
                    exit_price = entry_price
                    result = "Time"
                    for j in range(idx + 1, min(idx + 25, len(day))):
                        high = day["High"].iloc[j]
                        low = day["Low"].iloc[j]
                        if direction == "BUY":
                            if low <= entry_price * (1 - stop_pct / 100):
                                exit_price = entry_price * (1 - stop_pct / 100)
                                result = "Loss"
                                break
                            if high >= entry_price * (1 + stop_pct / 100 * target_r):
                                exit_price = entry_price * (1 + stop_pct / 100 * target_r)
                                result = "Win"
                                break
                        else:
                            if high >= entry_price * (1 + stop_pct / 100):
                                exit_price = entry_price * (1 + stop_pct / 100)
                                result = "Loss"
                                break
                            if low <= entry_price * (1 - stop_pct / 100 * target_r):
                                exit_price = entry_price * (1 - stop_pct / 100 * target_r)
                                result = "Win"
                                break
                    else:
                        exit_price = float(day["Close"].iloc[min(idx + 20, len(day) - 1)])

                    if direction == "SELL":
                        exit_price *= (1 - slippage_pct / 100)
                    else:
                        exit_price *= (1 + slippage_pct / 100)

                    gross = (exit_price - entry_price) * qty if direction == "BUY" else (entry_price - exit_price) * qty
                    costs = (entry_price + exit_price) * qty * cost_pct / 100
                    net = gross - costs

                    equity += net
                    peak = max(peak, equity)
                    dd = (peak - equity) / peak * 100
                    max_dd = max(max_dd, dd)

                    trades.append({
                        "Date": str(d),
                        "Symbol": symbol,
                        "Direction": direction,
                        "Entry": round(entry_price, 2),
                        "Exit": round(exit_price, 2),
                        "Qty": qty,
                        "Result": result,
                        "PnL": round(net, 2),
                        "Equity": round(equity, 2),
                        "Signal": signal_name,
                    })
                    break  # one trade per symbol per day
        except Exception:
            continue

    summary = {
        "Total Trades": len(trades),
        "Win Rate %": round(len([t for t in trades if t["Result"] == "Win"]) / len(trades) * 100, 1) if trades else 0,
        "Total PnL": round(sum(t["PnL"] for t in trades), 2),
        "Max Drawdown %": round(max_dd, 2),
        "Final Equity": round(equity, 2),
    }

    trades_df = pd.DataFrame(trades)
    return summary, trades_df, equity


def backtest_swing_strategy(
    tickers,
    days=120,
    min_change=2.0,
    target_r=2.5,
    risk_pct=0.5,
    strategy="Trade Guru Confluence",
    max_open_positions=6,
    max_portfolio_risk_pct=1.0,
    max_hold_days=15,
):
    """Simple swing backtester placeholder that returns compatible structure."""
    return {
        "Total Trades": 0,
        "Win Rate %": 0,
        "Total PnL": 0,
        "Max Drawdown %": 0,
        "Final Equity": 100000,
    }, pd.DataFrame(), 100000