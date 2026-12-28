import pandas as pd
import numpy as np
import yfinance as yf
import pytz

IST = pytz.timezone("Asia/Kolkata")


def is_nifty_bullish():
    try:
        nifty = yf.download("^NSEI", period="30d", interval="1d", progress=False, auto_adjust=True)
        if nifty.empty or len(nifty) < 20:
            return True
        ema20 = nifty["Close"].ewm(span=20).mean().iloc[-1]
        return float(nifty["Close"].iloc[-1]) > float(ema20)
    except Exception:
        return True


def _day_vwap(upto):
    typical = (upto["High"] + upto["Low"] + upto["Close"]) / 3
    return (typical * upto["Volume"]).cumsum() / upto["Volume"].cumsum()


def _relative_volume(day, idx, prior_days):
    today_vol = day["Volume"].iloc[:idx+1].sum()
    if not prior_days:
        return 1.0
    avg = np.mean([d["Volume"].sum() for d in prior_days[-5:]])
    return today_vol / avg if avg > 0 else 1.0


def _atr(upto, period=14):
    high = upto["High"]
    low = upto["Low"]
    close = upto["Close"]
    tr = pd.concat([
        high - low,
        (high - close.shift()).abs(),
        (low - close.shift()).abs()
    ], axis=1).max(axis=1)
    return tr.rolling(period).mean()


def _rsi(series, period=14):
    delta = series.diff()
    gain = delta.where(delta > 0, 0).rolling(period).mean()
    loss = (-delta.where(delta < 0, 0)).rolling(period).mean()
    rs = gain / loss
    return 100 - (100 / (1 + rs))


def _signal(strategy, day, idx, prior_days, min_change, stop_pct, target_r):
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

    direction = signal_name = None

    c = upto["Close"]
    macd = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    macd_sig = macd.ewm(span=9, adjust=False).mean()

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

        if pdh is not None and (
            (proposed == "BUY" and close > pdh) or
            (proposed == "SELL" and close < pdl)
        ):
            score += 1

        if len(upto) >= 27:
            if (
                (proposed == "BUY" and macd.iloc[-1] > macd_sig.iloc[-1])
                or (proposed == "SELL" and macd.iloc[-1] < macd_sig.iloc[-1])
            ):
                score += 1

        if score >= 5 and aligned and abs(change) >= 0.70:
            if proposed == "BUY" and not is_nifty_bullish():
                return None
            direction = proposed
            signal_name = f"Confluence ({score})"

    # Keep other strategy blocks from your original file here

    if not direction:
        return None

    return direction, signal_name


def backtest_strategy(tickers, days=30, min_change=1.5, stop_pct=1.2, target_r=2.0,
                      risk_pct=0.5, strategy="Trade Guru Confluence",
                      slippage_pct=0.05, cost_pct=0.05, max_hold_bars=30,
                      max_open_positions=6, max_portfolio_risk_pct=1.0, max_symbols=30):
    """
    Core backtest function – keep your original trade simulation, position sizing,
    equity curve, and cost logic. Only the signal generation uses the updated _signal().
    """
    # Your original implementation of data download, loop, trade simulation, etc. goes here.
    # The only change needed is that it calls the updated _signal() above.
    pass


def backtest_swing_strategy(*args, **kwargs):
    # Keep your original swing backtester
    pass