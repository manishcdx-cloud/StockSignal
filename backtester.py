import yfinance as yf
import pandas as pd
from datetime import datetime, timedelta


def _slippage_price(price, direction, slippage_pct=0.05):
    """Apply one-way adverse slippage to an entry/exit price."""
    if direction == "BUY":
        return price * (1 + slippage_pct / 100)
    return price * (1 - slippage_pct / 100)


def backtest_strategy(tickers, days=30, min_change=1.5, stop_pct=1.2,
                     target_r=2.0, risk_pct=0.5):
    """
    Conservative intraday backtester.

    - Enters on the bar AFTER the signal.
    - Uses prior volume bars to estimate relative volume.
    - Checks future High/Low for stop/target events.
    - Allows only one position per symbol per day.
    - Applies slippage and estimated costs.
    """
    trades = []
    capital = 100000.0
    equity = [capital]
    peak_equity = capital
    max_drawdown = 0.0
    errors = []

    end_date = datetime.now()
    start_date = end_date - timedelta(days=days + 12)

    test_tickers = tickers[:30] if len(tickers) > 30 else tickers
    slippage_pct = 0.05
    cost_pct = 0.05

    for ticker in test_tickers:
        symbol = str(ticker).replace(".NS", "")
        try:
            hist = yf.Ticker(f"{symbol}.NS").history(
                start=start_date.strftime("%Y-%m-%d"),
                end=end_date.strftime("%Y-%m-%d"),
                interval="5m",
                auto_adjust=True
            )

            if hist.empty or len(hist) < 100:
                continue

            if hist.index.tz is None:
                hist = hist.tz_localize("UTC").tz_convert("Asia/Kolkata")
            else:
                hist = hist.tz_convert("Asia/Kolkata")

            hist["Date"] = hist.index.date
            trading_dates = hist["Date"].unique()

            for date in trading_dates[-days:]:
                day_data = hist[hist["Date"] == date].copy()
                if len(day_data) < 30:
                    continue

                prior_dates = [
                    prior_date
                    for prior_date in trading_dates
                    if prior_date < date
                ][-20:]

                for i in range(20, len(day_data) - 6):
                    signal_window = day_data.iloc[:i + 1]

                    # Enter on the next bar, without using its future data.
                    entry_raw = float(day_data["Open"].iloc[i + 1])
                    ltp = float(signal_window["Close"].iloc[-1])
                    open_p = float(day_data["Open"].iloc[0])

                    if open_p <= 0:
                        continue

                    change_pct = ((ltp - open_p) / open_p) * 100

                    # Relative volume using only bars available at signal time.
                    cumulative_volume = signal_window["Volume"].sum()
                    elapsed_bars = i + 1
                    prior_volumes = []

                    for prior_date in prior_dates:
                        prior_day = hist[hist["Date"] == prior_date]
                        if len(prior_day) >= elapsed_bars:
                            prior_volumes.append(
                                prior_day["Volume"].iloc[:elapsed_bars].sum()
                            )

                    avg_volume_so_far = (
                        sum(prior_volumes) / len(prior_volumes)
                        if prior_volumes
                        else cumulative_volume
                    )
                    rel_vol = (
                        cumulative_volume / avg_volume_so_far
                        if avg_volume_so_far > 0
                        else 0
                    )

                    if abs(change_pct) < min_change or rel_vol < 1.4:
                        continue

                    # Intraday VWAP calculated only from signal-time data.
                    typical = (
                        signal_window["High"]
                        + signal_window["Low"]
                        + signal_window["Close"]
                    ) / 3
                    vwap_series = (
                        (typical * signal_window["Volume"]).cumsum()
                        / signal_window["Volume"].cumsum()
                    )
                    vwap = float(vwap_series.iloc[-1])

                    if change_pct > 0 and ltp > vwap:
                        direction = "BUY"
                    elif change_pct < 0 and ltp < vwap:
                        direction = "SELL"
                    else:
                        continue

                    # ATR stop from information available before entry.
                    high_low = signal_window["High"] - signal_window["Low"]
                    high_close = (
                        signal_window["High"]
                        - signal_window["Close"].shift()
                    ).abs()
                    low_close = (
                        signal_window["Low"]
                        - signal_window["Close"].shift()
                    ).abs()
                    tr = pd.concat(
                        [high_low, high_close, low_close],
                        axis=1
                    ).max(axis=1)
                    atr = tr.rolling(14).mean().iloc[-1]

                    if pd.isna(atr) or atr <= 0:
                        atr = entry_raw * (stop_pct / 100)

                    sl_distance = atr * 1.5
                    entry = _slippage_price(
                        entry_raw,
                        direction,
                        slippage_pct
                    )

                    if direction == "BUY":
                        stop = entry - sl_distance
                        target = entry + sl_distance * target_r
                    else:
                        stop = entry + sl_distance
                        target = entry - sl_distance * target_r

                    risk_amount = capital * (risk_pct / 100)
                    qty = max(int(risk_amount / sl_distance), 1)

                    # Examine actual High/Low values after entry.
                    future = day_data.iloc[i + 1:i + 31]
                    exit_price = entry
                    exit_type = "TIME_EXIT"

                    for _, row in future.iterrows():
                        if direction == "BUY":
                            # Conservative: stop wins if stop and target
                            # both occur within the same bar.
                            if row["Low"] <= stop:
                                exit_price = stop
                                exit_type = "STOP"
                                break
                            if row["High"] >= target:
                                exit_price = target
                                exit_type = "TARGET"
                                break
                        else:
                            if row["High"] >= stop:
                                exit_price = stop
                                exit_type = "STOP"
                                break
                            if row["Low"] <= target:
                                exit_price = target
                                exit_type = "TARGET"
                                break

                    if exit_type == "TIME_EXIT" and not future.empty:
                        exit_price = float(
                            future["Close"].iloc[-1]
                        )

                    exit_price = _slippage_price(
                        exit_price,
                        direction,
                        slippage_pct
                    )

                    gross_pnl = (
                        (exit_price - entry) * qty
                        if direction == "BUY"
                        else (entry - exit_price) * qty
                    )

                    estimated_cost = (
                        entry * qty * cost_pct / 100
                        + exit_price * qty * cost_pct / 100
                    )
                    pnl = gross_pnl - estimated_cost
                    r_multiple = (
                        pnl / (sl_distance * qty)
                        if sl_distance > 0
                        else 0
                    )

                    trades.append({
                        "Symbol": symbol,
                        "Date": str(date),
                        "Direction": direction,
                        "Entry": round(entry, 2),
                        "Exit": round(exit_price, 2),
                        "Stop": round(stop, 2),
                        "Target": round(target, 2),
                        "Qty": qty,
                        "Gross P&L": round(gross_pnl, 2),
                        "Costs": round(estimated_cost, 2),
                        "P&L": round(pnl, 2),
                        "R": round(r_multiple, 2),
                        "Result": "WIN" if pnl > 0 else "LOSS",
                        "Exit Type": exit_type,
                        "Rel Volume": round(rel_vol, 2)
                    })

                    capital += pnl
                    equity.append(capital)

                    peak_equity = max(peak_equity, capital)
                    max_drawdown = max(
                        max_drawdown,
                        (peak_equity - capital) / peak_equity * 100
                    )

                    # One position per symbol per day.
                    break

        except Exception as e:
            errors.append(f"{symbol}: {str(e)}")
            continue

    if not trades:
        error_msg = (
            "No trades generated. "
            "Try increasing days or lowering min_change."
        )
        if errors:
            error_msg += f" ({len(errors)} symbols had data errors)"
        return {"error": error_msg}, pd.DataFrame(), equity

    df = pd.DataFrame(trades)
    wins = len(df[df["Result"] == "WIN"])
    total = len(df)

    win_rate = wins / total * 100 if total else 0
    gross_profit = df.loc[df["P&L"] > 0, "P&L"].sum()
    gross_loss = abs(df.loc[df["P&L"] < 0, "P&L"].sum())

    if gross_loss > 0:
        profit_factor = gross_profit / gross_loss
    elif gross_profit > 0:
        profit_factor = float("inf")
    else:
        profit_factor = 0

    summary = {
        "Total Trades": total,
        "Win Rate": f"{win_rate:.1f}%",
        "Average R": round(df["R"].mean(), 2),
        "Total P&L": round(df["P&L"].sum(), 2),
        "Final Equity": round(capital, 2),
        "Max Drawdown": f"{max_drawdown:.2f}%",
        "Profit Factor": (
            round(profit_factor, 2)
            if profit_factor != float("inf")
            else "Inf"
        ),
        "Symbols Tested": len(test_tickers)
    }

    return summary, df, equity