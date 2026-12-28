from datetime import datetime, time as dt_time, timedelta

import pandas as pd

from scanner import (
    AVOID_LIST, INTRADAY_STRATEGIES, IST, SWING_STRATEGIES, _symbol,
    intraday_signal, safe_download, swing_signal,
)


def _exit_trade(bars, direction, entry, risk, target_r, slippage_pct):
    sign = 1 if direction == "BUY" else -1
    stop = entry - sign * risk
    target = entry + sign * risk * target_r
    for timestamp, bar in bars.iterrows():
        opening, high, low = float(bar["Open"]), float(bar["High"]), float(bar["Low"])
        if (sign == 1 and opening <= stop) or (sign == -1 and opening >= stop):
            price, reason = opening, "Stop"
        elif (sign == 1 and opening >= target) or (sign == -1 and opening <= target):
            price, reason = target, "Target"
        elif (sign == 1 and low <= stop) or (sign == -1 and high >= stop):
            price, reason = stop, "Stop"
        elif (sign == 1 and high >= target) or (sign == -1 and low <= target):
            price, reason = target, "Target"
        else:
            continue
        return timestamp, price * (1 - sign * slippage_pct / 100), reason
    timestamp = bars.index[-1]
    return timestamp, float(bars["Close"].iloc[-1]) * (1 - sign * slippage_pct / 100), "Time"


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
            "Date": str(position["entry_time"].date()), "Symbol": position["symbol"],
            "Direction": position["direction"], "Entry": round(position["entry"], 2),
            "Exit": round(position["exit"], 2), "Qty": position["qty"],
            "Result": "Win" if position["net"] > 0 else "Loss" if position["net"] < 0 else "Flat",
            "Exit Reason": position["reason"], "PnL": round(position["net"], 2),
            "Equity": round(equity, 2), "Signal": position["signal"],
            "Entry Time": position["entry_time"], "Exit Time": position["exit_time"],
        })

    for candidate in sorted(candidates, key=lambda c: (c["entry_time"], c["symbol"])):
        timestamp = candidate["entry_time"]
        closed = sorted((p for p in active if p["exit_time"] < timestamp), key=lambda p: p["exit_time"])
        for position in closed:
            settle(position)
            active.remove(position)
        key = (candidate["symbol"], timestamp.date())
        if (key in traded_days or len(active) >= max_open_positions or equity <= 0
                or any(p["symbol"] == candidate["symbol"] for p in active)):
            continue
        direction = candidate["direction"]
        sign = 1 if direction == "BUY" else -1
        entry = candidate["open"] * (1 + sign * slippage_pct / 100)
        risk = candidate["risk"] if candidate["risk"] is not None else entry * candidate["stop_pct"] / 100
        if entry <= 0 or risk <= 0 or (direction == "BUY" and risk >= entry):
            continue
        available_risk = max(0.0, equity * max_portfolio_risk_pct / 100 - sum(p["risk"] for p in active))
        qty = int(min(equity * risk_pct / 100, available_risk) / risk)
        if qty <= 0:
            continue
        exit_time, exit_price, reason = _exit_trade(
            candidate["bars"], direction, entry, risk, target_r, slippage_pct,
        )
        gross = sign * (exit_price - entry) * qty
        costs = (entry + exit_price) * qty * cost_pct / 100
        active.append({
            **candidate, "entry": entry, "exit": exit_price, "exit_time": exit_time,
            "qty": qty, "risk": qty * risk, "net": gross - costs, "reason": reason,
        })
        traded_days.add(key)

    for position in sorted(active, key=lambda p: p["exit_time"]):
        settle(position)
    wins = sum(t["Result"] == "Win" for t in trades)
    summary = {
        "Total Trades": len(trades),
        "Win Rate %": round(wins / len(trades) * 100, 1) if trades else 0,
        "Total PnL": round(equity - 100000.0, 2),
        "Max Drawdown %": round(max_dd, 2),
        "Final Equity": round(equity, 2),
    }
    return summary, pd.DataFrame(trades), equity


def _validate(days, risk_pct, max_open_positions, max_portfolio_risk_pct,
              target_r, slippage_pct, cost_pct):
    if (days <= 0 or risk_pct <= 0 or max_open_positions < 1 or max_portfolio_risk_pct <= 0
            or target_r <= 0 or slippage_pct < 0 or cost_pct < 0):
        raise ValueError("Backtest periods, risk limits and target must be positive; costs cannot be negative")


def backtest_strategy(
    tickers, days=30, min_change=1.5, stop_pct=0.8, target_r=2.0, risk_pct=0.5,
    strategy="Trade Guru Confluence", max_open_positions=6, max_portfolio_risk_pct=1.0,
    slippage_pct=0.05, cost_pct=0.05, interval="5m", square_off=dt_time(15, 15),
):
    _validate(days, risk_pct, max_open_positions, max_portfolio_risk_pct, target_r, slippage_pct, cost_pct)
    if strategy not in INTRADAY_STRATEGIES or interval not in ("5m", "15m") or stop_pct <= 0:
        raise ValueError("Unsupported strategy, interval, or stop percentage")
    now = datetime.now(IST)
    cutoff = now.date() - timedelta(days=days)
    duration = timedelta(minutes=int(interval[:-1]))
    candidates = []
    for ticker in tickers[:40]:
        symbol = _symbol(ticker)
        if not symbol or symbol in AVOID_LIST:
            continue
        hist = safe_download(f"{symbol}.NS", period=f"{min(days + 15, 59)}d", interval=interval)
        if hist is None:
            continue
        hist = hist[hist.index + duration <= now]
        sessions = list(hist.groupby(hist.index.date))
        for session_index, (date, day) in enumerate(sessions):
            if date < cutoff or session_index < 3:
                continue
            prior = [group for _, group in sessions[max(0, session_index - 5):session_index]]
            day = day[(day.index + duration).time <= square_off]
            for idx in range(4, len(day) - 1):
                completed = day.index[idx] + duration
                if not dt_time(9, 35) <= completed.time() <= dt_time(14, 45):
                    continue
                signal = intraday_signal(strategy, day.iloc[:idx + 1], prior, min_change, stop_pct, target_r, interval)
                if signal:
                    bars = day.iloc[idx + 1:]
                    candidates.append({
                        "symbol": symbol, "direction": signal["Direction"], "signal": signal["Signal"],
                        "entry_time": bars.index[0], "open": float(bars["Open"].iloc[0]),
                        "risk": None, "stop_pct": stop_pct, "bars": bars,
                    })
    return _simulate(candidates, risk_pct, max_open_positions, max_portfolio_risk_pct,
                     target_r, slippage_pct, cost_pct)


def backtest_swing_strategy(
    tickers, days=120, min_change=2.0, target_r=2.5, risk_pct=0.5,
    strategy="Trade Guru Confluence", max_open_positions=6, max_portfolio_risk_pct=1.0,
    max_hold_days=15, slippage_pct=0.05, cost_pct=0.05,
):
    _validate(days, risk_pct, max_open_positions, max_portfolio_risk_pct, target_r, slippage_pct, cost_pct)
    if strategy not in SWING_STRATEGIES or max_hold_days < 1:
        raise ValueError("Unsupported swing strategy or holding period")
    now = datetime.now(IST)
    cutoff = now.date() - timedelta(days=days)
    candidates = []
    for ticker in tickers[:40]:
        symbol = _symbol(ticker)
        if not symbol or symbol in AVOID_LIST:
            continue
        hist = safe_download(f"{symbol}.NS", period=f"{days + 180}d", interval="1d")
        if hist is None:
            continue
        if now.time() < dt_time(15, 30):
            hist = hist[hist.index.date < now.date()]
        for idx in range(54, len(hist) - 1):
            if hist.index[idx + 1].date() < cutoff:
                continue
            signal = swing_signal(strategy, hist.iloc[:idx + 1], min_change, target_r)
            if signal:
                bars = hist.iloc[idx + 1:idx + 1 + max_hold_days]
                candidates.append({
                    "symbol": symbol, "direction": signal["Direction"], "signal": signal["Signal"],
                    "entry_time": bars.index[0], "open": float(bars["Open"].iloc[0]),
                    "risk": signal["Entry"] - signal["Stop Loss"], "stop_pct": None, "bars": bars,
                })
    return _simulate(candidates, risk_pct, max_open_positions, max_portfolio_risk_pct,
                     target_r, slippage_pct, cost_pct)
