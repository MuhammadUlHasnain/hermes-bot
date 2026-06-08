#!/usr/bin/env python3
"""Concrete strategy template combining RSI, ATR, Bollinger Bands, MACD."""

from indicators import compute_rsi, compute_atr, compute_bollinger_bands, compute_macd


def evaluate(symbol: str, ohlcv: list, trend_ohlcv: list, orderbook: dict, live: dict = None) -> dict:
    """Return action + reason for one symbol.

    Parameters match what strategy.StrategyEngine.evaluate already passes, so
    this function can be dropped into the existing loop with minimal glue.
    """
    closes = [c[4] for c in ohlcv]
    highs = [c[2] for c in ohlcv]
    lows = [c[3] for c in ohlcv]

    # Try live price first, fall back to last close
    price = live.get("last") if live and live.get("last") else closes[-1]

    rsi = compute_rsi(closes, 14)
    atr = compute_atr(highs, lows, closes, 14)
    bb = compute_bollinger_bands(closes, 20, 2.0)
    macd_line, signal_line, _ = compute_macd(closes, 12, 26, 9)

    action = "hold"
    order_type = "market"
    reason = []

    # --- Mean-reversion long ---
    if rsi < 30 and closes[-1] < bb["lower"]:
        action = "buy"
        order_type = "limit"
        reason.append("RSI oversold + price below lower BB")

    # --- Trend-following long ---
    elif macd_line[-1] > signal_line[-1] and closes[-1] > bb["middle"]:
        action = "buy"
        order_type = "market"
        reason.append("MACD bullish crossover above BB middle")

    # --- Mean-reversion short ---
    elif rsi > 70 and closes[-1] > bb["upper"]:
        action = "sell"
        order_type = "limit"
        reason.append("RSI overbought + price above upper BB")

    # --- Trend-following short ---
    elif macd_line[-1] < signal_line[-1] and closes[-1] < bb["middle"]:
        action = "sell"
        order_type = "market"
        reason.append("MACD bearish crossover below BB middle")

    confidence = 0.0
    if action != "hold":
        confidence = min(1.0, 0.3 + (30 if rsi < 30 or rsi > 70 else 0) / 100)

    return {
        "action": action,
        "side": action,
        "order_type": order_type,
        "reason": "; ".join(reason) if reason else "no signal",
        "indicators": {
            "rsi": rsi,
            "atr": atr,
            "bb": bb,
            "macd_line": macd_line[-1],
            "signal_line": signal_line[-1],
            "price": price,
        },
        "confidence": confidence,
    }
