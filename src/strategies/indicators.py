#!/usr/bin/env python3
"""Technical indicators from OHLCV arrays."""
from __future__ import annotations

from typing import Dict, Optional


def _sma(series, length: int):
    if len(series) < length:
        return None
    return sum(series[-length:]) / length


def _ema(series, length: int):
    if len(series) < length:
        return None
    k = 2 / (length + 1)
    ema = sum(series[:length]) / length
    for value in series[length:]:
        ema = value * k + ema * (1 - k)
    return ema


def _rsi(closes, length: int = 14):
    if len(closes) < length + 1:
        return None
    deltas = [closes[i] - closes[i - 1] for i in range(1, len(closes))]
    avg_gain = sum(max(d, 0) for d in deltas[:length]) / length
    avg_loss = sum(max(-d, 0) for d in deltas[:length]) / length
    for d in deltas[length:]:
        gain, loss = max(d, 0), max(-d, 0)
        avg_gain = (avg_gain * (length - 1) + gain) / length
        avg_loss = (avg_loss * (length - 1) + loss) / length
    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))


def _atr(highs, lows, closes, length: int = 14):
    if len(closes) < length + 1:
        return None
    trs = []
    for i in range(1, len(closes)):
        tr = max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        )
        trs.append(tr)
    if len(trs) < length:
        return None
    return sum(trs[-length:]) / length


def _bollinger(closes, length: int = 20, mult: float = 2.0):
    if len(closes) < length:
        return None, None, None
    recent = closes[-length:]
    sma = sum(recent) / length
    variance = sum((p - sma) ** 2 for p in recent) / length
    std = variance ** 0.5
    return sma, sma - mult * std, sma + mult * std


def _macd(closes, fast: int = 12, slow: int = 26, signal: int = 9):
    if len(closes) < slow + signal:
        return None, None, None
    fast_ema = _ema(closes, fast)
    slow_ema = _ema(closes, slow)
    if fast_ema is None or slow_ema is None:
        return None, None, None
    last_macd = fast_ema - slow_ema
    macd_values = []
    if len(closes) >= fast and len(closes) >= slow:
        prev_fast = _ema(closes[:fast], fast)
        prev_slow = _ema(closes[:slow], slow)
        if prev_fast is not None and prev_slow is not None:
            macd_values.append(prev_fast - prev_slow)
        for i in range(fast, len(closes)):
            f_now = _ema(closes[: i + 1], fast)
            s_now = _ema(closes[: i + 1], slow)
            if f_now is None or s_now is None:
                continue
            macd_values.append(f_now - s_now)
    if len(macd_values) < signal:
        return last_macd, None, None
    signal_line = _ema(macd_values, signal)
    hist = last_macd - signal_line if signal_line is not None else None
    return last_macd, signal_line, hist


def compute(closes, highs, lows, symbol: str) -> Dict[str, Optional[float]]:
    # Bollinger bands computed once
    bb_mid, bb_lower, bb_upper = _bollinger(closes)

    return {
        "symbol": symbol,
        "rsi": _rsi(closes),
        "atr": _atr(highs, lows, closes),
        "bb_mid": bb_mid,
        "bb_lower": bb_lower,
        "bb_upper": bb_upper,
        "macd": _macd(closes)[0],
        "macd_signal": _macd(closes)[1],
        "macd_hist": _macd(closes)[2],
    }