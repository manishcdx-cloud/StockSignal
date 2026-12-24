
"""Market regime analysis and defined-risk options calculations."""

from dataclasses import dataclass
from typing import Optional

import pandas as pd
import yfinance as yf


SYMBOLS = {
    "NIFTY": "^NSEI",
    "BANK NIFTY": "^NSEBANK",
}


@dataclass
class MarketSnapshot:
    index: str
    last: float
    ema20: float
    ema50: float
    rsi: float
    atr_pct: float
    bb_width_pct: float
    regime: str
    bias: str
    rationale: str


def fetch_underlying_history(index: str, period: str = "6mo"):
    ticker = SYMBOLS.get(index)

    if not ticker:
        raise ValueError(f"Unsupported index: {index}")

    data = yf.Ticker(ticker).history(
        period=period,
        interval="1d"
    )

    if data is None or data.empty:
        raise RuntimeError("Unable to fetch index history.")

    if isinstance(data.columns, pd.MultiIndex):
        data.columns = data.columns.get_level_values(0)

    return data.dropna(
        subset=["High", "Low", "Close"]
    ).copy()


def analyse_market(
    index: str,
    frame: Optional[pd.DataFrame] = None
) -> MarketSnapshot:

    data = (
        frame.copy()
        if frame is not None
        else fetch_underlying_history(index)
    )

    if len(data) < 55:
        raise RuntimeError("At least 55 candles required.")

    close = data["Close"].astype(float)
    high = data["High"].astype(float)
    low = data["Low"].astype(float)

    ema20 = close.ewm(span=20, adjust=False).mean()
    ema50 = close.ewm(span=50, adjust=False).mean()

    delta = close.diff()

    gain = delta.clip(lower=0).ewm(
        alpha=1 / 14,
        adjust=False
    ).mean()

    loss = (-delta.clip(upper=0)).ewm(
        alpha=1 / 14,
        adjust=False
    ).mean()

    rs = gain / loss.replace(0, float("nan"))

    rsi = (
        100 - (100 / (1 + rs))
    ).fillna(50)

    previous_close = close.shift(1)

    tr = pd.concat(
        [
            high - low,
            (high - previous_close).abs(),
            (low - previous_close).abs()
        ],
        axis=1
    ).max(axis=1)

    atr = tr.rolling(14).mean()

    atr_pct = float(
        atr.iloc[-1] / close.iloc[-1] * 100
    )

    middle = close.rolling(20).mean()
    std = close.rolling(20).std()

    bb_width = float(
        (
            ((middle + 2 * std) -
             (middle - 2 * std)).iloc[-1]
            / middle.iloc[-1]
        ) * 100
    )

    last = float(close.iloc[-1])
    e20 = float(ema20.iloc[-1])
    e50 = float(ema50.iloc[-1])
    rsi_now = float(rsi.iloc[-1])

    aligned_up = last > e20 > e50
    aligned_down = last < e20 < e50

    if atr_pct >= 2.2:
        regime = "HIGH VOLATILITY"
        bias = "UNSTABLE"
        rationale = "Elevated volatility. Avoid forced trades."

    elif aligned_up and rsi_now >= 50:
        regime = "BULLISH TREND"
        bias = "BULLISH"
        rationale = "Price and moving averages indicate bullish momentum."

    elif aligned_down and rsi_now <= 50:
        regime = "BEARISH TREND"
        bias = "BEARISH"
        rationale = "Price and moving averages indicate bearish momentum."

    elif bb_width <= 5 and 40 <= rsi_now <= 60:
        regime = "SIDEWAYS"
        bias = "NEUTRAL"
        rationale = "Compressed volatility and neutral momentum."

    else:
        regime = "MIXED MARKET"
        bias = "UNCLEAR"
        rationale = "No sufficiently clear trading direction."

    return MarketSnapshot(
        index=index,
        last=last,
        ema20=e20,
        ema50=e50,
        rsi=rsi_now,
        atr_pct=atr_pct,
        bb_width_pct=bb_width,
        regime=regime,
        bias=bias,
        rationale=rationale
    )


def recommend_strategy(snapshot: MarketSnapshot):

    strategies = {
        "BULLISH": (
            "Bull Put Credit Spread",
            "Sell a put and buy a lower-strike put."
        ),
        "BEARISH": (
            "Bear Call Credit Spread",
            "Sell a call and buy a higher-strike call."
        ),
        "NEUTRAL": (
            "Iron Condor",
            "Use protective wings on both sides."
        )
    }

    if snapshot.bias not in strategies:
        return {
            "strategy": "NO TRADE",
            "structure": "Wait for a clear setup.",
            "status": "WAIT",
            "reason": snapshot.rationale
        }

    name, structure = strategies[snapshot.bias]

    return {
        "strategy": name,
        "structure": structure,
        "status": "RESEARCH SETUP",
        "reason": snapshot.rationale
    }


def credit_spread_payoff(
    short_premium: float,
    long_premium: float,
    width: float,
    lot_size: int,
    lots: int = 1
):

    if min(short_premium, long_premium) < 0:
        raise ValueError("Premium cannot be negative.")

    if width <= 0 or lot_size <= 0 or lots <= 0:
        raise ValueError("Invalid spread parameters.")

    credit = short_premium - long_premium

    if credit <= 0 or credit > width:
        raise ValueError("Invalid net credit.")

    quantity = lot_size * lots

    max_profit = credit * quantity
    max_loss = (width - credit) * quantity

    return {
        "net_credit": credit,
        "quantity": quantity,
        "max_profit": max_profit,
        "max_loss": max_loss,
        "risk_reward": (
            max_profit / max_loss
            if max_loss else None
        )
    }


def debit_spread_payoff(
    long_premium: float,
    short_premium: float,
    width: float,
    lot_size: int,
    lots: int = 1
):

    debit = long_premium - short_premium

    if debit <= 0 or width <= debit:
        raise ValueError("Invalid debit spread.")

    if lot_size <= 0 or lots <= 0:
        raise ValueError("Invalid quantity.")

    quantity = lot_size * lots

    return {
        "quantity": quantity,
        "max_loss": debit * quantity,
        "max_profit": (width - debit) * quantity,
        "risk_reward": (width - debit) / debit
    }


def iron_condor_payoff(
    put_credit: float,
    call_credit: float,
    put_width: float,
    call_width: float,
    lot_size: int,
    lots: int = 1
):

    if min(put_credit, call_credit) < 0:
        raise ValueError("Credits cannot be negative.")

    if min(put_width, call_width) <= 0:
        raise ValueError("Wing widths must be positive.")

    if lot_size <= 0 or lots <= 0:
        raise ValueError("Invalid quantity.")

    total_credit = put_credit + call_credit

    max_loss_unit = (
        max(put_width, call_width) - total_credit
    )

    if max_loss_unit <= 0:
        raise ValueError("Invalid Iron Condor structure.")

    quantity = lot_size * lots

    return {
        "quantity": quantity,
        "max_profit": total_credit * quantity,
        "max_loss": max_loss_unit * quantity
    }
