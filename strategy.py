#!/usr/bin/env python3
"""Strategy engine: indicators + orderbook + live stream with balanced signals."""
from __future__ import annotations

from typing import Dict, List
from src.strategies.indicators import compute as compute_indicators


class StrategyEngine:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.lookback = cfg.get("strategy", {}).get("lookback", 20)

    def evaluate(self, symbol: str, ohlcv: List, trend_ohlcv: List, orderbook: Dict, live: Dict | None = None) -> Dict:
        if not ohlcv or len(ohlcv) < self.lookback:
            return {"action": "hold", "confidence": 0, "reason": "insufficient_data"}

        closes = [float(c[4]) for c in ohlcv]
        highs = [float(c[2]) for c in ohlcv]
        lows = [float(c[3]) for c in ohlcv]

        current_price = (float(orderbook["asks"][0][0]) + float(orderbook["bids"][0][0])) / 2.0 if orderbook and orderbook.get("asks") and orderbook.get("bids") else (live.get("price") if live else closes[-1])
        ind = compute_indicators(closes, highs, lows, symbol)
        trend = "neutral"
        trend_strength = 0.0
        if trend_ohlcv and len(trend_ohlcv) >= 20:
            t_closes = [float(c[4]) for c in trend_ohlcv]
            sma_fast = sum(t_closes[-10:]) / 10.0
            sma_slow = sum(t_closes[-20:]) / 20.0
            if sma_fast > sma_slow:
                trend = "up"
                trend_strength = (sma_fast - sma_slow) / sma_slow if sma_slow else 0.0
            elif sma_fast < sma_slow:
                trend = "down"
                trend_strength = (sma_slow - sma_fast) / sma_slow if sma_slow else 0.0

        momentum = (closes[-1] - closes[-self.lookback]) / closes[-self.lookback] if closes[-self.lookback] else 0.0
        ob_pressure = 0.0
        if orderbook and orderbook.get("bids") and orderbook.get("asks"):
            bid_vol = sum(float(b[1]) for b in orderbook["bids"][:10])
            ask_vol = sum(float(a[1]) for a in orderbook["asks"][:10])
            total = bid_vol + ask_vol
            if total > 0:
                ob_pressure = (bid_vol - ask_vol) / total

        reasons = []
        score = 0.0
        regime_ok = True
        if trend == "neutral":
            regime_ok = False
        if symbol.upper().startswith("BTC") and trend == "down":
            regime_ok = False

        if trend == "up":
            score += 0.2 * min(trend_strength / 0.02, 1.0)
            reasons.append("trend_up")
        elif trend == "down":
            score -= 0.2 * min(trend_strength / 0.02, 1.0)
            reasons.append("trend_down")

        if momentum > 0.005:
            score += 0.15 * min(momentum / 0.02, 1.0)
            reasons.append("positive_momentum")
        elif momentum < -0.005:
            score -= 0.15 * min(abs(momentum) / 0.02, 1.0)
            reasons.append("negative_momentum")

        if ob_pressure > 0.1:
            score += 0.15
            reasons.append("bid_pressure")
        elif ob_pressure < -0.1:
            score -= 0.15
            reasons.append("ask_pressure")

        if ind["rsi"] is not None:
            if 40 <= ind["rsi"] <= 65:
                score += 0.1
                reasons.append("rsi_neutral_bull")
            elif ind["rsi"] > 75:
                score -= 0.1
                reasons.append("rsi_overbought")

        if ind["macd"] is not None and ind["macd_signal"] is not None:
            if ind["macd"] > ind["macd_signal"] and ind.get("macd_hist", 0) > 0:
                score += 0.1
                reasons.append("macd_bull_rising")
            elif ind["macd"] < ind["macd_signal"] and ind.get("macd_hist", 0) < 0:
                score -= 0.1
                reasons.append("macd_bear_falling")

        if ind["bb_lower"] is not None and ind["bb_upper"] is not None:
            if ind["bb_lower"] < current_price < ind["bb_mid"]:
                score += 0.1
                reasons.append("bb_low_mid")
            elif current_price > ind["bb_upper"]:
                score -= 0.1
                reasons.append("bb_high")

        if not regime_ok:
            return {"action": "hold", "confidence": abs(score), "reason": "regime_filter:" + (",".join(reasons) if reasons else "flat"), "order_type": "market"}

        if score >= 0.45:
            return {"action": "buy", "confidence": score, "reason": ",".join(reasons), "order_type": "market"}
        elif score <= -0.45:
            return {"action": "sell", "confidence": abs(score), "reason": ",".join(reasons), "order_type": "market"}
        return {"action": "hold", "confidence": abs(score), "reason": f"low_confidence:{score:.2f}", "order_type": "market"}
