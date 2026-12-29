from datetime import datetime, time as dt_time, timedelta
import pandas as pd
from scanner import AVOID_LIST, INTRADAY_STRATEGIES, IST, intraday_signal, safe_download


def _symbol(ticker):
    return str(ticker).replace(".NS", "").strip()


def _exit_trade(bars, direction, entry, risk, target_r, slippage_pct):
    """Exit logic with breakeven after 0.8R"""
    sign = 1 if direction == "BUY" else -1
    stop = entry - sign * risk
    target = entry + sign * risk * target_r
    breakeven_triggered = False

    for timestamp, bar in bars.iterrows():
        high, low, close = float(bar["High"]), float(bar["Low"]), float(bar["Close"])

        # Check if 0.8R reached → move stop to breakeven
        if not breakeven_triggered:
            if direction == "BUY" and high >= entry + risk * 0.8:
                stop = entry
                breakeven_triggered = True
            elif direction == "SELL" and low <= entry - risk * 0.8:
                stop = entry
                breakeven_triggered = True

        # Normal exit checks
        if (direction == "BUY" and low <= stop) or (direction == "SELL" and high >= stop):
            price = stop
            reason = "Breakeven" if breakeven_triggered else "Stop"
            return timestamp, price * (1 - sign * slippage_pct / 100), reason
        if (direction == "BUY" and high >= target) or (direction == "SELL" and low <= target):
            return timestamp, target * (1 - sign * slippage_pct / 100), "Target"

    # Time exit
    return bars.index[-1], float(bars["Close"].iloc[-1]) * (1 - sign * slippage_pct / 100), "Time"


def _simulate(candidates, risk_pct, max_open_positions, max_portfolio_risk_pct,
              target_r, slippage_pct, cost_pct):
    equity, peak, max_dd = 100000.0, 100000.0, 0.0
    active, trades = [], []
    traded_days = set()

    def settle(position):
        nonlocal equity, peak, max_dd
        equity += position["net"]
        peak = max(peak, equity)
        max_dd = max(max_dd, (peak - equity) / peak * 100)
        trades.append({
            "Date": str(position["entry_time"].date()),
            "Symbol": position["symbol"],
            "Direction": position["direction"],
            "Entry": round(position["entry"], 2),
            "Exit": round(position["exit"], 2),
            "Qty": position["qty"],
            "Result": "Win" if position["net"] > 0 else "Loss" if position["net"] < 0 else "Flat",
            "Exit Reason": position["reason"],
            "PnL": round(position["net"], 2),
            "Equity": round(equity, 2),
            "Signal": position["signal"],
        })

    for candidate in sorted(candidates, key=lambda c: c["entry_time"]):
        ts = candidate["entry_time"]
        # close expired positions
        closed = [p for p in active if p["exit_time"] <= ts]
        for p in closed:
            settle(p)
            active.remove(p)

        if len(active) >= max_open_positions or any(p["symbol"] == candidate["symbol"] for p in active):
            continue

        direction = candidate["direction"]
        sign = 1 if direction == "BUY" else -1
        entry = candidate["open"] * (1 + sign * slippage_pct / 100)
        risk = candidate.get("risk") or entry * 0.007

        if risk <= 0:
            continue

        qty = int(min(equity * risk_pct / 100, equity * max_portfolio_risk_pct / 100) / risk)
        if qty <= 0:
            continue

        exit_time, exit_price, reason = _exit_trade(
            candidate["bars"], direction, entry, risk, target_r, slippage_pct
        )
        gross = sign * (exit_price - entry) * qty
        costs = (entry + exit_price) * qty * cost_pct / 100

        active.append({
            **candidate, "entry": entry, "exit": exit_price, "exit_time": exit_time,
            "qty": qty, "net": gross - costs, "reason": reason
        })

    for p in active:
        settle(p)

    wins = sum(t["Result"] == "Win" for t in trades)
    summary = {
        "Total Trades": len(trades),
        "Win Rate %": round(wins / len(trades) * 100, 1) if trades else 0,
        "Total PnL": round(equity - 100000, 2),
        "Max Drawdown %": round(max_dd, 2),
        "Final Equity": round(equity, 2),
    }
    return summary, pd.DataFrame(trades), equity


def backtest_strategy(tickers, days=30, min_change=1.5, stop_pct=0.7, target_r=1.3,
                      risk_pct=0.5, strategy="Trade Guru Confluence", max_open_positions=5,
                      max_portfolio_risk_pct=1.0, slippage_pct=0.05, cost_pct=0.05,
                      interval="5m", square_off=dt_time(15, 15)):
    if strategy not in INTRADAY_STRATEGIES:
        return {}, pd.DataFrame(), 100000

    now = datetime.now(IST)
    cutoff = now.date() - timedelta(days=days)
    candidates = []

    for ticker in tickers[:30]:
        symbol = _symbol(ticker)
        if not symbol or symbol in AVOID_LIST:
            continue
        hist = safe_download(f"{symbol}.NS", period=f"{min(days+10, 50)}d", interval=interval)
        if hist is None:
            continue
        sessions = list(hist.groupby(hist.index.date))
        for i, (date, day) in enumerate(sessions):
            if date < cutoff or i < 3:
                continue
            prior = [g for _, g in sessions[max(0, i-5):i]]
            day = day[day.index.time <= square_off]
            for idx in range(12, len(day)-1):
                # Fixed call — matches scanner.py signature
                sig = intraday_signal(
                    day.iloc[:idx+1],
                    min_change=min_change,
                    stop_pct=stop_pct,
                    target_r=target_r,
                    strategy=strategy,
                    symbol=symbol
                )
                if sig:
                    bars = day.iloc[idx+1:]
                    candidates.append({
                        "symbol": symbol, "direction": sig["Direction"], "signal": strategy,
                        "entry_time": bars.index[0], "open": float(bars["Open"].iloc[0]),
                        "risk": abs(sig["Entry"] - sig["Stop Loss"]), "bars": bars
                    })

    return _simulate(candidates, risk_pct, max_open_positions, max_portfolio_risk_pct, target_r, slippage_pct, cost_pct)


def backtest_swing_strategy(*args, **kwargs):
    return {"Total Trades": 0, "Win Rate %": 0, "Total PnL": 0, "Max Drawdown %": 0, "Final Equity": 100000}, pd.DataFrame(), 100000