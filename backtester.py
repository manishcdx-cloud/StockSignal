"""
StockSignal intraday + swing backtester.

Intraday:
    backtest_strategy(...)

Swing:
    backtest_swing_strategy(...)

Data:
    Intraday: yfinance 5-minute / 15-minute NSE candles (Yahoo limits ~60 days)
    Swing:    yfinance daily NSE candles
"""
from datetime import datetime, timedelta
import logging
import math
import time

import pandas as pd
import pytz
import yfinance as yf

try:
    from scanner import (
        INTRADAY_STRATEGIES,
        SWING_STRATEGIES,
        _prepare_daily_history,
        _prepare_daily_features,
        _evaluate_swing_strategy,
    )
except Exception:
    INTRADAY_STRATEGIES = [
        "Trade Guru Confluence",
        "Momentum + VWAP",
        "ORB 15min",
        "ORB 30min + VWAP",
        "Previous Day High/Low Breakout",
        "Narrow CPR Breakout",
        "Gap & Go",
        "RSI Divergence + BB Squeeze",
        "EMA Crossover (20/50)",
        "Supertrend",
        "MACD Crossover",
        "Volume Breakout",
    ]
    SWING_STRATEGIES = [
        "Swing EMA Stack + Relative Strength",
        "Swing Pullback to 20 EMA",
        "Trade Guru Confluence",
        "Momentum + VWAP",
        "RSI Divergence + BB Squeeze",
        "EMA Crossover (20/50)",
        "Supertrend",
        "MACD Crossover",
        "Volume Breakout",
    ]
    _prepare_daily_history = None
    _prepare_daily_features = None
    _evaluate_swing_strategy = None


IST = "Asia/Kolkata"
IST_TZ = pytz.timezone(IST)
LOGGER = logging.getLogger(__name__)

STRATEGIES = list(dict.fromkeys(INTRADAY_STRATEGIES + SWING_STRATEGIES))

REQUIRED = ["Open", "High", "Low", "Close", "Volume"]


def _to_ist(frame):
    frame = frame.copy()
    if frame.index.tz is None:
        frame.index = frame.index.tz_localize("UTC")
    frame.index = frame.index.tz_convert(IST)
    return frame


def _clean_history(frame):
    if frame is None or frame.empty:
        return pd.DataFrame(columns=REQUIRED)

    if isinstance(frame.columns, pd.MultiIndex):
        frame.columns = frame.columns.get_level_values(0)

    missing = [c for c in REQUIRED if c not in frame.columns]
    if missing:
        raise ValueError("Missing OHLCV columns: " + ", ".join(missing))

    frame = _to_ist(frame[REQUIRED])

    for col in REQUIRED:
        frame[col] = pd.to_numeric(frame[col], errors="coerce")

    frame = frame.dropna(subset=["Open", "High", "Low", "Close"])
    frame = frame[(frame["Close"] > 0) & (frame["High"] >= frame["Low"])]
    frame = frame[~frame.index.duplicated(keep="last")].sort_index()
    frame["Volume"] = frame["Volume"].fillna(0).clip(lower=0)

    # Restrict to regular NSE cash-market session.
    frame = frame.between_time("09:15", "15:30")
    return frame


def _atr(frame, period=14):
    prev = frame["Close"].shift(1)
    tr = pd.concat([
        frame["High"] - frame["Low"],
        (frame["High"] - prev).abs(),
        (frame["Low"] - prev).abs(),
    ], axis=1).max(axis=1)

    return tr.rolling(period, min_periods=max(3, period // 2)).mean()


def _rsi(close, period=14):
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(
        alpha=1 / period, adjust=False, min_periods=period
    ).mean()
    loss = (-delta.clip(upper=0)).ewm(
        alpha=1 / period, adjust=False, min_periods=period
    ).mean()

    rs = gain / loss.replace(0, float("nan"))
    result = 100 - 100 / (1 + rs)
    result = result.mask((loss == 0) & (gain > 0), 100)
    result = result.mask((gain == 0) & (loss > 0), 0)
    return result


def _day_vwap(day):
    vol = day["Volume"].fillna(0)
    total = vol.cumsum().replace(0, float("nan"))
    typical = (day["High"] + day["Low"] + day["Close"]) / 3
    return (typical * vol).cumsum() / total


def _relative_volume(day, idx, prior_days):
    """Cumulative volume through this bar vs same elapsed bars on prior days."""
    elapsed = idx + 1
    current = float(day["Volume"].iloc[:elapsed].sum())

    samples = []
    for prior in prior_days:
        if len(prior) >= elapsed:
            samples.append(float(prior["Volume"].iloc[:elapsed].sum()))

    baseline = sum(samples) / len(samples) if samples else 0.0
    if baseline > 0:
        return current / baseline
    return 0.0


def _signal(strategy, day, idx, prior_days, min_change, stop_pct, target_r):
    """Evaluate intraday signal using candles up to idx only."""
    upto = day.iloc[:idx + 1]
    if len(upto) < 3:
        return None

    close = float(upto["Close"].iloc[-1])
    day_open = float(day["Open"].iloc[0])
    if close <= 0 or day_open <= 0:
        return None

    change = (close / day_open - 1) * 100

    vwap_series = _day_vwap(upto)
    vwap = vwap_series.iloc[-1]
    if pd.isna(vwap):
        return None

    above_vwap = close > float(vwap)
    relvol = _relative_volume(day, idx, prior_days)

    prior = prior_days[-1] if prior_days else None
    pdh = float(prior["High"].max()) if prior is not None else None
    pdl = float(prior["Low"].min()) if prior is not None else None
    prev_close = float(prior["Close"].iloc[-1]) if prior is not None else None

    direction = signal_name = None
    score = None

    c = upto["Close"]
    ema20 = c.ewm(span=20, adjust=False).mean()
    ema50 = c.ewm(span=50, adjust=False).mean()
    macd = (
        c.ewm(span=12, adjust=False).mean()
        - c.ewm(span=26, adjust=False).mean()
    )
    macd_sig = macd.ewm(span=9, adjust=False).mean()
    rsi = _rsi(c)
    atr = _atr(upto).iloc[-1]
    if pd.isna(atr) or atr <= 0:
        atr = close * 0.008

    mins = {"ORB 15min": 3, "ORB 30min + VWAP": 6}
    if strategy in mins:
        n = mins[strategy]
        if idx < n:
            return None
        opening = day.iloc[:n]
        range_high = float(opening["High"].max())
        range_low = float(opening["Low"].min())
        vol_threshold = 1.5 if n == 3 else 1.7

        if close > range_high and above_vwap and relvol >= vol_threshold:
            direction, signal_name = "BUY", f"ORB {n * 5} Long"
        elif close < range_low and not above_vwap and relvol >= vol_threshold:
            direction, signal_name = "SELL", f"ORB {n * 5} Short"

    elif strategy == "Trade Guru Confluence":
        proposed = "BUY" if change > 0 else "SELL"
        aligned = (
            (proposed == "BUY" and above_vwap)
            or (proposed == "SELL" and not above_vwap)
        )

        score = 2 if abs(change) >= min_change else 0
        score += 2 if relvol >= 2 else (1 if relvol >= 1.5 else 0)
        score += 2 if aligned else 0

        if pdh is not None and (
            (proposed == "BUY" and close > pdh)
            or (proposed == "SELL" and close < pdl)
        ):
            score += 1

        if len(upto) >= 27:
            if (
                (proposed == "BUY" and macd.iloc[-1] > macd_sig.iloc[-1])
                or (proposed == "SELL" and macd.iloc[-1] < macd_sig.iloc[-1])
            ):
                score += 1

        if score >= 6 and aligned and abs(change) >= min_change:
            direction = proposed
            signal_name = "Confluence (" + str(score) + "/8)"

    elif strategy == "Momentum + VWAP":
        proposed = "BUY" if change > 0 else "SELL"
        if abs(change) >= min_change and relvol >= 1.5 and (
            (proposed == "BUY" and above_vwap)
            or (proposed == "SELL" and not above_vwap)
        ):
            direction, signal_name = proposed, "Momentum + VWAP"

    elif strategy == "Previous Day High/Low Breakout":
        if pdh is not None and close > pdh and above_vwap and relvol >= 1.2:
            direction, signal_name = "BUY", "Previous Day High Breakout"
        elif pdl is not None and close < pdl and not above_vwap and relvol >= 1.2:
            direction, signal_name = "SELL", "Previous Day Low Breakout"

    elif strategy == "Narrow CPR Breakout" and prior is not None:
        high = float(prior["High"].max())
        low = float(prior["Low"].min())
        prevc = prev_close
        pivot = (high + low + prevc) / 3
        bc = (high + low) / 2
        tc = 2 * pivot - (high + low) / 2

        if abs(tc - bc) / close * 100 < 0.5:
            if close > max(bc, tc) and above_vwap and relvol >= 1.2:
                direction, signal_name = "BUY", "Narrow CPR Upside Breakout"
            elif close < min(bc, tc) and not above_vwap and relvol >= 1.2:
                direction, signal_name = "SELL", "Narrow CPR Downside Breakout"

    elif strategy == "Gap & Go" and prev_close and prev_close > 0:
        gap = (day_open / prev_close - 1) * 100
        if gap >= 0.5 and close > day_open and above_vwap and relvol >= 1.2:
            direction, signal_name = "BUY", "Gap & Go Long"
        elif gap <= -0.5 and close < day_open and not above_vwap and relvol >= 1.2:
            direction, signal_name = "SELL", "Gap & Go Short"

    elif strategy == "RSI Divergence + BB Squeeze" and len(upto) >= 35:
        mid = c.rolling(20).mean()
        sd = c.rolling(20).std()
        bandwidth = (4 * sd / mid).replace(
            [float("inf"), -float("inf")], float("nan")
        )
        squeezed = bandwidth.iloc[-1] < bandwidth.tail(20).median() * 0.8
        if squeezed and len(rsi.dropna()) >= 2:
            if (
                c.iloc[-1] < c.iloc[-2]
                and rsi.iloc[-1] > rsi.iloc[-2]
                and rsi.iloc[-1] < 45
                and above_vwap
            ):
                direction, signal_name = (
                    "BUY",
                    "RSI Bullish Divergence + BB Squeeze",
                )
            elif (
                c.iloc[-1] > c.iloc[-2]
                and rsi.iloc[-1] < rsi.iloc[-2]
                and rsi.iloc[-1] > 55
                and not above_vwap
            ):
                direction, signal_name = (
                    "SELL",
                    "RSI Bearish Divergence + BB Squeeze",
                )

    elif strategy == "EMA Crossover (20/50)" and len(upto) >= 55:
        if (
            ema20.iloc[-2] <= ema50.iloc[-2]
            and ema20.iloc[-1] > ema50.iloc[-1]
            and close > ema20.iloc[-1]
        ):
            direction, signal_name = "BUY", "EMA 20/50 Bullish Crossover"
        elif (
            ema20.iloc[-2] >= ema50.iloc[-2]
            and ema20.iloc[-1] < ema50.iloc[-1]
            and close < ema20.iloc[-1]
        ):
            direction, signal_name = "SELL", "EMA 20/50 Bearish Crossover"

    elif strategy == "Supertrend" and len(upto) >= 15:
        mid = (upto["High"] + upto["Low"]) / 2
        upper = mid + 3 * _atr(upto)
        lower = mid - 3 * _atr(upto)

        if close > upper.iloc[-1] and float(c.iloc[-2]) <= float(upper.iloc[-2]):
            direction, signal_name = "BUY", "Supertrend Bullish Flip"
        elif close < lower.iloc[-1] and float(c.iloc[-2]) >= float(lower.iloc[-2]):
            direction, signal_name = "SELL", "Supertrend Bearish Flip"

    elif strategy == "MACD Crossover" and len(upto) >= 35:
        if macd.iloc[-2] <= macd_sig.iloc[-2] and macd.iloc[-1] > macd_sig.iloc[-1]:
            direction, signal_name = "BUY", "MACD Bullish Crossover"
        elif macd.iloc[-2] >= macd_sig.iloc[-2] and macd.iloc[-1] < macd_sig.iloc[-1]:
            direction, signal_name = "SELL", "MACD Bearish Crossover"

    elif strategy == "Volume Breakout":
        proposed = "BUY" if change > 0 else "SELL"
        if relvol >= 1.8 and abs(change) >= min_change and (
            (proposed == "BUY" and above_vwap)
            or (proposed == "SELL" and not above_vwap)
        ):
            direction, signal_name = proposed, "Volume Breakout"

    if not direction:
        return None

    stop_distance = max(
        close * max(float(stop_pct), 0.05) / 100,
        float(atr) * 0.8,
    )
    stop_distance = min(stop_distance, close * 0.03)

    if direction == "BUY":
        stop = close - stop_distance
        target = close + stop_distance * float(target_r)
    else:
        stop = close + stop_distance
        target = close - stop_distance * float(target_r)

    if target <= 0:
        return None

    return {
        "Direction": direction,
        "Signal": signal_name,
        "Score": score,
        "Signal Close": close,
        "Stop": stop,
        "Target": target,
        "ATR": float(atr),
        "Rel Volume": float(relvol),
        "VWAP": float(vwap),
        "Change %": float(change),
    }


def _slipped(price, side, slippage_pct):
    factor = max(0.0, float(slippage_pct)) / 100
    return price * (1 + factor) if side == "BUY" else price * (1 - factor)


def _simulate_exit(day, entry_idx, direction, stop, target,
                   max_hold_bars, slippage_pct):
    end = min(len(day), entry_idx + max(1, int(max_hold_bars)))

    for i in range(entry_idx, end):
        row = day.iloc[i]
        op = float(row.Open)
        hi = float(row.High)
        lo = float(row.Low)

        if direction == "BUY":
            if op <= stop:
                return i, _slipped(op, "SELL", slippage_pct), "STOP_GAP"
            if op >= target:
                return i, _slipped(target, "SELL", slippage_pct), "TARGET"
            hit_stop, hit_target = lo <= stop, hi >= target
        else:
            if op >= stop:
                return i, _slipped(op, "BUY", slippage_pct), "STOP_GAP"
            if op <= target:
                return i, _slipped(target, "BUY", slippage_pct), "TARGET"
            hit_stop, hit_target = hi >= stop, lo <= target

        # Conservative assumption: stop executes before target.
        if hit_stop:
            side = "SELL" if direction == "BUY" else "BUY"
            return i, _slipped(stop, side, slippage_pct), "STOP"
        if hit_target:
            side = "SELL" if direction == "BUY" else "BUY"
            return i, _slipped(target, side, slippage_pct), "TARGET"

    last = max(entry_idx, end - 1)
    raw = float(day["Close"].iloc[last])
    side = "SELL" if direction == "BUY" else "BUY"
    return last, _slipped(raw, side, slippage_pct), "TIME_EXIT"


def backtest_strategy(
    tickers,
    days=30,
    min_change=1.5,
    stop_pct=1.2,
    target_r=2.0,
    risk_pct=0.5,
    strategy="Trade Guru Confluence",
    slippage_pct=0.05,
    cost_pct=0.05,
    max_hold_bars=30,
    max_open_positions=6,
    max_portfolio_risk_pct=1.0,
    max_symbols=30,
    **kwargs
):
    if strategy not in INTRADAY_STRATEGIES:
        return {"error": f"Unknown intraday strategy: {strategy}"}, pd.DataFrame(), [100000.0]
    if not tickers:
        return {"error": "No symbols supplied to the backtester."}, pd.DataFrame(), [100000.0]
    if int(days) < 1 or int(max_symbols) < 1:
        return {"error": "Backtest days and max_symbols must be positive."}, pd.DataFrame(), [100000.0]

    starting_capital = 100000.0
    equity = starting_capital
    equity_curve = [equity]
    peak = equity
    max_dd = 0.0

    candidates, errors = [], []

    symbols = list(dict.fromkeys(
        str(t).replace(".NS", "").strip()
        for t in tickers
        if str(t).strip()
    ))[:int(max_symbols)]

    end_dt = datetime.now()
    calendar_days = min(59, max(int(days) * 2 + 15, 30))
    start_dt = end_dt - timedelta(days=calendar_days)
    selected_days_count = int(days)

    for symbol in symbols:
        try:
            raw = yf.Ticker(f"{symbol}.NS").history(
                start=start_dt.strftime("%Y-%m-%d"),
                end=(end_dt + timedelta(days=1)).strftime("%Y-%m-%d"),
                interval="5m",
                auto_adjust=True,
                actions=False,
                timeout=20,
                raise_errors=True,
            )

            history = _clean_history(raw)
            if history.empty:
                errors.append(f"{symbol}: no 5-minute data returned")
                continue

            history = history.copy()
            history["_session"] = history.index.date
            dates = sorted(history["_session"].unique())
            if not dates:
                errors.append(f"{symbol}: no valid NSE sessions")
                continue

            sessions = {
                d: history.loc[history["_session"] == d, REQUIRED].copy()
                for d in dates
            }
            selected = dates[-selected_days_count:]

            for date in selected:
                day = sessions[date]
                if len(day) < 4:
                    continue

                prior_dates = [d for d in dates if d < date][-10:]
                prior = [
                    sessions[d]
                    for d in prior_dates
                    if len(sessions[d]) >= 4
                ]

                for idx in range(2, len(day) - 1):
                    info = _signal(
                        strategy,
                        day,
                        idx,
                        prior,
                        float(min_change),
                        float(stop_pct),
                        float(target_r),
                    )
                    if info is None:
                        continue

                    entry_idx = idx + 1
                    raw_entry = float(day["Open"].iloc[entry_idx])
                    if not math.isfinite(raw_entry) or raw_entry <= 0:
                        continue

                    direction = info["Direction"]
                    entry_side = "BUY" if direction == "BUY" else "SELL"
                    entry = _slipped(raw_entry, entry_side, slippage_pct)

                    stop_dist = abs(info["Signal Close"] - info["Stop"])
                    target_dist = abs(info["Target"] - info["Signal Close"])

                    if stop_dist <= 0 or target_dist <= 0:
                        continue

                    if direction == "BUY":
                        stop = entry - stop_dist
                        target = entry + target_dist
                    else:
                        stop = entry + stop_dist
                        target = entry - target_dist

                    if target <= 0:
                        continue

                    exit_idx, exit_price, exit_type = _simulate_exit(
                        day,
                        entry_idx,
                        direction,
                        stop,
                        target,
                        max_hold_bars,
                        slippage_pct,
                    )

                    candidates.append({
                        "Symbol": symbol,
                        "Strategy": strategy,
                        "Mode": "Intraday",
                        "Date": str(date),
                        "Signal Time": day.index[idx],
                        "Entry Time": day.index[entry_idx],
                        "Exit Time": day.index[exit_idx],
                        "Direction": direction,
                        "Signal": info["Signal"],
                        "Score": info["Score"],
                        "Signal Close": info["Signal Close"],
                        "Entry": entry,
                        "Exit": exit_price,
                        "Stop": stop,
                        "Target": target,
                        "Risk Per Share": abs(entry - stop),
                        "Rel Volume": info["Rel Volume"],
                        "VWAP": info["VWAP"],
                        "Change %": info["Change %"],
                        "ATR": info["ATR"],
                        "Exit Type": exit_type,
                    })

                    # One trade per symbol/session avoids overlapping signals.
                    break

        except Exception as exc:
            errors.append(f"{symbol}: {type(exc).__name__}: {exc}")
            LOGGER.exception("Backtest data error for %s", symbol)

    if not candidates:
        diagnostics = {
            "error": "No trades generated for this strategy and date range.",
            "Strategy": strategy,
            "Requested Symbols": len(symbols),
            "Data Errors": len(errors),
            "Data Error Samples": errors[:5],
            "Hint": (
                "Check yfinance access, NSE ticker symbols, selected strategy "
                "filters, and available 5-minute history (Yahoo limits ~60 days)."
            ),
        }
        return diagnostics, pd.DataFrame(), equity_curve

    candidates.sort(key=lambda x: (x["Entry Time"], x["Symbol"]))

    active, completed = [], []

    def close_through(ts):
        nonlocal equity, peak, max_dd, equity_curve

        due = sorted(
            [p for p in active if p["Exit Time"] <= ts],
            key=lambda p: p["Exit Time"],
        )

        for pos in due:
            active.remove(pos)

            sign = 1 if pos["Direction"] == "BUY" else -1
            gross = (pos["Exit"] - pos["Entry"]) * pos["Qty"] * sign
            costs = (
                (pos["Entry"] + pos["Exit"])
                * pos["Qty"]
                * max(0, float(cost_pct))
                / 100
            )
            pnl = gross - costs
            initial_risk = pos["Risk Per Share"] * pos["Qty"]

            pos.update({
                "Gross P&L": gross,
                "Costs": costs,
                "P&L": pnl,
                "R": pnl / initial_risk if initial_risk else 0.0,
                "Result": "WIN" if pnl > 0 else "LOSS",
            })

            equity += pnl
            equity_curve.append(equity)
            peak = max(peak, equity)
            max_dd = max(
                max_dd,
                (peak - equity) / peak * 100 if peak > 0 else 0,
            )
            completed.append(pos)

    for candidate in candidates:
        close_through(candidate["Entry Time"])

        if len(active) >= int(max_open_positions):
            continue

        open_risk = sum(
            p["Risk Per Share"] * p["Qty"] for p in active
        )
        risk_cap = equity * max(0.0, float(max_portfolio_risk_pct)) / 100

        budget = min(
            equity * max(0.0, float(risk_pct)) / 100,
            max(0.0, risk_cap - open_risk),
        )

        qty = (
            int(budget / candidate["Risk Per Share"])
            if candidate["Risk Per Share"] > 0
            else 0
        )
        if qty <= 0:
            continue

        candidate["Qty"] = qty
        active.append(candidate)

    close_through(pd.Timestamp.max.tz_localize(IST))

    if not completed:
        return {
            "error": "Signals were found, but none passed the portfolio risk/position-size limits.",
            "Signals Found": len(candidates),
            "Starting Capital": starting_capital,
        }, pd.DataFrame(), equity_curve

    trades = pd.DataFrame(completed).sort_values("Entry Time").reset_index(drop=True)

    wins = int((trades["Result"] == "WIN").sum())
    gross_profit = float(trades.loc[trades["P&L"] > 0, "P&L"].sum())
    gross_loss = abs(float(trades.loc[trades["P&L"] < 0, "P&L"].sum()))

    pf = (
        gross_profit / gross_loss
        if gross_loss
        else (float("inf") if gross_profit else 0.0)
    )

    summary = {
        "Strategy": strategy,
        "Total Trades": len(trades),
        "Win Rate": f"{wins / len(trades) * 100:.1f}%",
        "Average R": round(float(trades["R"].mean()), 3),
        "Expectancy": round(float(trades["P&L"].mean()), 2),
        "Total P&L": round(float(trades["P&L"].sum()), 2),
        "Final Equity": round(equity, 2),
        "Max Drawdown": f"{max_dd:.2f}%",
        "Profit Factor": round(pf, 2) if math.isfinite(pf) else "Inf",
        "Starting Equity": starting_capital,
        "Symbols Requested": len(symbols),
        "Data Errors": len(errors),
        "Data Error Samples": errors[:5],
        "Signals Found": len(candidates),
        "Backtest Sessions": selected_days_count,
    }

    return summary, trades, equity_curve


# ---------------------------------------------------------------------------
# Swing backtester
# ---------------------------------------------------------------------------

def _nifty_20d_return_series():
    try:
        raw = yf.Ticker("^NSEI").history(
            period="3y",
            interval="1d",
            auto_adjust=True,
            actions=False,
            timeout=20,
        )
        if _prepare_daily_history is not None:
            df = _prepare_daily_history(raw)
        else:
            df = raw.copy()
            if df.index.tz is None:
                df.index = df.index.tz_localize("UTC").tz_convert(IST)
            else:
                df.index = df.index.tz_convert(IST)

        if df is None or df.empty:
            return {}

        ret = df["Close"].pct_change(20) * 100
        return {
            idx.date(): float(val)
            for idx, val in ret.dropna().items()
        }
    except Exception:
        return {}


def _simulate_daily_exit(df, entry_idx, direction, stop, target,
                         max_hold_days, slippage_pct):
    end = min(len(df), entry_idx + max(1, int(max_hold_days)))

    for i in range(entry_idx, end):
        row = df.iloc[i]
        op = float(row["Open"])
        hi = float(row["High"])
        lo = float(row["Low"])

        if direction == "BUY":
            if op <= stop:
                return i, _slipped(op, "SELL", slippage_pct), "STOP_GAP"
            if op >= target:
                return i, _slipped(target, "SELL", slippage_pct), "TARGET"
            if lo <= stop:
                return i, _slipped(stop, "SELL", slippage_pct), "STOP"
            if hi >= target:
                return i, _slipped(target, "SELL", slippage_pct), "TARGET"
        else:
            if op >= stop:
                return i, _slipped(op, "BUY", slippage_pct), "STOP_GAP"
            if op <= target:
                return i, _slipped(target, "BUY", slippage_pct), "TARGET"
            if hi >= stop:
                return i, _slipped(stop, "BUY", slippage_pct), "STOP"
            if lo <= target:
                return i, _slipped(target, "BUY", slippage_pct), "TARGET"

    last = max(entry_idx, end - 1)
    side = "SELL" if direction == "BUY" else "BUY"
    return (
        last,
        _slipped(float(df["Close"].iloc[last]), side, slippage_pct),
        "TIME_EXIT",
    )


def backtest_swing_strategy(
    tickers,
    days=120,
    min_change=2.0,
    target_r=2.5,
    risk_pct=0.5,
    strategy="Swing EMA Stack + Relative Strength",
    max_hold_days=15,
    slippage_pct=0.05,
    cost_pct=0.05,
    max_open_positions=6,
    max_portfolio_risk_pct=1.0,
    max_symbols=30,
    **kwargs
):
    if strategy not in SWING_STRATEGIES:
        return {"error": f"Unknown swing strategy: {strategy}"}, pd.DataFrame(), [100000.0]

    if not tickers:
        return {"error": "No symbols supplied to the backtester."}, pd.DataFrame(), [100000.0]

    if int(days) < 20 or int(max_symbols) < 1:
        return {"error": "Swing backtest days must be >= 20 and max_symbols >= 1."}, pd.DataFrame(), [100000.0]

    if _prepare_daily_history is None or _prepare_daily_features is None or _evaluate_swing_strategy is None:
        return {"error": "Scanner daily swing helpers could not be imported."}, pd.DataFrame(), [100000.0]

    starting_capital = 100000.0
    equity = starting_capital
    equity_curve = [equity]
    peak = equity
    max_dd = 0.0

    candidates, errors = [], []
    nifty_series = _nifty_20d_return_series()

    symbols = list(dict.fromkeys(
        str(t).replace(".NS", "").strip()
        for t in tickers
        if str(t).strip()
    ))[:int(max_symbols)]

    selected_days_count = int(days)

    for symbol in symbols:
        try:
            raw = yf.Ticker(f"{symbol}.NS").history(
                period="3y",
                interval="1d",
                auto_adjust=True,
                actions=False,
                timeout=20,
                raise_errors=True,
            )

            history = _prepare_daily_history(raw)
            if history is None or len(history) < 230:
                errors.append(f"{symbol}: insufficient daily history for 200 EMA warmup")
                continue

            features = _prepare_daily_features(history)
            start_idx = max(200, len(features) - selected_days_count - 1)

            idx = start_idx
            while idx < len(features) - 1:
                nifty_ret = nifty_series.get(features.index[idx].date(), 0.0)

                info = _evaluate_swing_strategy(
                    features.iloc[:idx + 1],
                    strategy=strategy,
                    min_change=float(min_change),
                    nifty_ret=nifty_ret,
                    target_r=float(target_r),
                )

                if info is None:
                    idx += 1
                    continue

                entry_idx = idx + 1
                raw_entry = float(history["Open"].iloc[entry_idx])

                if not math.isfinite(raw_entry) or raw_entry <= 0:
                    idx += 1
                    continue

                direction = info["Direction"]
                entry_side = "BUY" if direction == "BUY" else "SELL"
                entry = _slipped(raw_entry, entry_side, slippage_pct)

                stop_dist = abs(info["Entry"] - info["Stop Loss"])
                target_dist = abs(info["Target"] - info["Entry"])

                if stop_dist <= 0 or target_dist <= 0:
                    idx += 1
                    continue

                if direction == "BUY":
                    stop = entry - stop_dist
                    target = entry + target_dist
                else:
                    stop = entry + stop_dist
                    target = entry - target_dist

                if target <= 0:
                    idx += 1
                    continue

                exit_idx, exit_price, exit_type = _simulate_daily_exit(
                    history,
                    entry_idx,
                    direction,
                    stop,
                    target,
                    max_hold_days,
                    slippage_pct,
                )

                candidates.append({
                    "Symbol": symbol,
                    "Strategy": strategy,
                    "Mode": "Swing",
                    "Date": str(features.index[idx].date()),
                    "Signal Time": features.index[idx],
                    "Entry Time": features.index[entry_idx],
                    "Exit Time": features.index[exit_idx],
                    "Direction": direction,
                    "Signal": info["Signal"],
                    "Score": info["Score"],
                    "Signal Close": info["Entry"],
                    "Entry": entry,
                    "Exit": exit_price,
                    "Stop": stop,
                    "Target": target,
                    "Risk Per Share": abs(entry - stop),
                    "Rel Volume": info["Rel Volume"],
                    "VWAP": None,
                    "Change %": info["Change %"],
                    "ATR": info["ATR"],
                    "Exit Type": exit_type,
                    "Holding Days": max(0, exit_idx - entry_idx),
                })

                # Avoid overlapping trades on the same symbol.
                idx = max(idx + 1, exit_idx + 1)

        except Exception as exc:
            errors.append(f"{symbol}: {type(exc).__name__}: {exc}")
            LOGGER.exception("Swing backtest data error for %s", symbol)

    if not candidates:
        diagnostics = {
            "error": "No swing trades generated for this strategy and date range.",
            "Strategy": strategy,
            "Requested Symbols": len(symbols),
            "Data Errors": len(errors),
            "Data Error Samples": errors[:5],
            "Hint": (
                "Ensure sufficient daily history (200 EMA warmup), valid NSE "
                "tickers, and realistic min_change / max holding filters."
            ),
        }
        return diagnostics, pd.DataFrame(), equity_curve

    candidates.sort(key=lambda x: (x["Entry Time"], x["Symbol"]))

    active, completed = [], []

    def close_through(ts):
        nonlocal equity, peak, max_dd, equity_curve

        due = sorted(
            [p for p in active if p["Exit Time"] <= ts],
            key=lambda p: p["Exit Time"],
        )

        for pos in due:
            active.remove(pos)

            sign = 1 if pos["Direction"] == "BUY" else -1
            gross = (pos["Exit"] - pos["Entry"]) * pos["Qty"] * sign
            costs = (
                (pos["Entry"] + pos["Exit"])
                * pos["Qty"]
                * max(0, float(cost_pct))
                / 100
            )
            pnl = gross - costs
            initial_risk = pos["Risk Per Share"] * pos["Qty"]

            pos.update({
                "Gross P&L": gross,
                "Costs": costs,
                "P&L": pnl,
                "R": pnl / initial_risk if initial_risk else 0.0,
                "Result": "WIN" if pnl > 0 else "LOSS",
            })

            equity += pnl
            equity_curve.append(equity)
            peak = max(peak, equity)
            max_dd = max(
                max_dd,
                (peak - equity) / peak * 100 if peak > 0 else 0,
            )
            completed.append(pos)

    for candidate in candidates:
        close_through(candidate["Entry Time"])

        if len(active) >= int(max_open_positions):
            continue

        open_risk = sum(
            p["Risk Per Share"] * p["Qty"] for p in active
        )
        risk_cap = equity * max(0.0, float(max_portfolio_risk_pct)) / 100

        budget = min(
            equity * max(0.0, float(risk_pct)) / 100,
            max(0.0, risk_cap - open_risk),
        )

        qty = (
            int(budget / candidate["Risk Per Share"])
            if candidate["Risk Per Share"] > 0
            else 0
        )
        if qty <= 0:
            continue

        candidate["Qty"] = qty
        active.append(candidate)

    close_through(pd.Timestamp.max.tz_localize(IST))

    if not completed:
        return {
            "error": "Swing signals were found, but none passed portfolio risk/position-size limits.",
            "Signals Found": len(candidates),
            "Starting Capital": starting_capital,
        }, pd.DataFrame(), equity_curve

    trades = pd.DataFrame(completed).sort_values("Entry Time").reset_index(drop=True)

    wins = int((trades["Result"] == "WIN").sum())
    gross_profit = float(trades.loc[trades["P&L"] > 0, "P&L"].sum())
    gross_loss = abs(float(trades.loc[trades["P&L"] < 0, "P&L"].sum()))

    pf = (
        gross_profit / gross_loss
        if gross_loss
        else (float("inf") if gross_profit else 0.0)
    )

    summary = {
        "Strategy": strategy,
        "Mode": "Swing",
        "Total Trades": len(trades),
        "Win Rate": f"{wins / len(trades) * 100:.1f}%",
        "Average R": round(float(trades["R"].mean()), 3),
        "Expectancy": round(float(trades["P&L"].mean()), 2),
        "Total P&L": round(float(trades["P&L"].sum()), 2),
        "Final Equity": round(equity, 2),
        "Max Drawdown": f"{max_dd:.2f}%",
        "Profit Factor": round(pf, 2) if math.isfinite(pf) else "Inf",
        "Starting Equity": starting_capital,
        "Symbols Requested": len(symbols),
        "Data Errors": len(errors),
        "Data Error Samples": errors[:5],
        "Signals Found": len(candidates),
        "Backtest Sessions": selected_days_count,
    }

    return summary, trades, equity_curve