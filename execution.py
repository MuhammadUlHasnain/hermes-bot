#!/usr/bin/env python3
"""CCXT executor: spot + futures orders, balance, OHLCV."""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List

import ccxt.async_support as ccxt
import yaml

LOG = logging.getLogger(__name__)


def _order_error_text(error: Exception) -> str:
    msg = str(error)
    if hasattr(error, "args") and error.args:
        msg = str(error.args[0]) if isinstance(error.args[0], str) else msg
    return msg


def _coerce_order_error(error: Exception):
    text = _order_error_text(error).lower()
    retry = any(token in text for token in ["req_timestamp", "invalidnonce", "invalid request", "timestamp"])
    return _order_error_text(error), retry


class ExchangeExecutor:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.exchange: ccxt.Exchange = None

    async def connect(self):
        ex_cfg = self.cfg["exchange"]
        klass = getattr(ccxt, ex_cfg["id"])
        self.exchange = klass({
            "apiKey": ex_cfg.get("apiKey", ""),
            "secret": ex_cfg.get("secret", ""),
            "enableRateLimit": True,
            "options": {
                "defaultType": "linear",
                "adjustForTimeDifference": True,
                "recvWindow": 60000,
            },
        })
        if ex_cfg.get("type") == "demo" and hasattr(self.exchange, "enable_demo_trading"):
            self.exchange.enable_demo_trading(True)
        for attempt in range(3):
            try:
                await self.exchange.load_time_diff()
                break
            except Exception as e:
                if attempt >= 2:
                    LOG.warning("load_time_diff failed after retries: %s", e)
                else:
                    await asyncio.sleep(2 ** attempt)
        try:
            await self.exchange.load_markets()
        except Exception as e:
            raise RuntimeError(f"load_markets failed: {e}")
        try:
            self.exchange.options["adjustForTimeDifference"] = True
        except Exception:
            pass
        try:
            await self.exchange.fetch_time()
        except Exception as e:
            LOG.warning("time-sync probe failed: %s", e)

    async def fetch_balance(self, category: str = "linear") -> Dict:
        try:
            if category == "linear":
                bal = await self.exchange.fetch_balance({"category": "linear"})
            else:
                bal = await self.exchange.fetch_balance({"type": "spot"})
            return bal.get("total", {})
        except Exception:
            return {}

    async def fetch_ohlcv(self, symbol: str, timeframe: str = "15m", limit: int = 100) -> List:
        LOG.info("[OHLCV][ENTER] symbol=%s timeframe=%s limit=%s", symbol, timeframe, limit)
        candidates = []
        if '/' not in symbol:
            candidates.extend([symbol, symbol.replace('USDT:USDT', 'USDT'), symbol.replace('/', '')])
        else:
            candidates.extend([symbol, symbol.replace('/USDT:USDT', '/USDT'), symbol.replace('/USDT:USDT', 'USDT'), symbol.replace('/', '')])
        param_variants = [
            {},
            {"category": "linear"},
            {"type": "swap"},
            {"market": "linear"},
        ]
        seen = set()
        for market_symbol in candidates:
            if market_symbol in seen:
                continue
            seen.add(market_symbol)
            for params in param_variants:
                for attempt in range(2):
                    try:
                        data = await self.exchange.fetch_ohlcv(market_symbol, timeframe=timeframe, limit=limit, params=params)
                        LOG.info("[OHLCV] symbol=%s timeframe=%s params=%s returned_type=%s len=%s first=%s last=%s", market_symbol, timeframe, params, type(data).__name__, len(data) if isinstance(data, list) else -1, data[0] if isinstance(data, list) and data else None, data[-1] if isinstance(data, list) and data else None)
                        if isinstance(data, list) and data:
                            return data
                        if isinstance(data, list):
                            LOG.info("[OHLCV] empty retrying symbol=%s timeframe=%s params=%s attempt=%s", market_symbol, timeframe, params, attempt + 1)
                            break
                    except Exception as e:
                        LOG.info("[OHLCV] exception symbol=%s timeframe=%s params=%s attempt=%s error=%s", market_symbol, timeframe, params, attempt + 1, e)
                        if attempt < 1:
                            await asyncio.sleep(0.4)
        return []

    async def fetch_orderbook(self, symbol: str, limit: int = 20) -> Dict:
        ob = await self.exchange.fetch_order_book(symbol, limit=limit)
        return {"bids": ob.get("bids", []), "asks": ob.get("asks", [])}

    _TIMESTAMP_PARAM = "recv_window"

    async def _signed_params(self, extra=None):
        params = {"recvWindow": 60000, "timestamp": int(time.time() * 1000)}
        if extra:
            params.update(extra)
        return params

    async def _ts_params(self, extra=None, timeout: int = 8, prewarm: bool = True):
        try:
            if prewarm and hasattr(self.exchange, "load_time_diff"):
                await self.exchange.load_time_diff()
            server_time = await asyncio.wait_for(
                self.exchange.fetch_time(),
                timeout=timeout,
            )
            if server_time and server_time > 1e12:
                server_time = server_time / 1000
            local_time = time.time()
            offset = (server_time or local_time) * 1000 - (local_time * 1000)
            self.exchange.options["timeDifference"] = offset
        except Exception:
            self.exchange.options["adjustTimeDifference"] = True
        params = {"recvWindow": 50000}
        if extra:
            params.update(extra)
        return params

    def _normalize_symbol(self, symbol: str, mode: str = "futures") -> str:
        raw = str(symbol)
        if mode == "spot":
            return raw.replace('/USDT:USDT', '/USDT')
        return raw if '/' in raw else raw.replace('USDT', '/USDT:USDT')

    async def _normalize_amount(self, symbol: str, amount: float) -> float:
        normalized_symbol = self._normalize_symbol(symbol, "futures" if ":" in symbol else "spot")
        amount_f = float(self.exchange.amount_to_precision(normalized_symbol, amount))
        market = self.exchange.market(normalized_symbol)
        limits = market.get("limits", {}).get("amount", {})
        min_amount = limits.get("min")
        max_amount = limits.get("max")
        if max_amount is not None and amount_f > max_amount:
            amount_f = float(self.exchange.amount_to_precision(normalized_symbol, max_amount))
        if min_amount is not None and amount_f < float(min_amount):
            amount_f = float(min_amount)
        return amount_f

    async def execute(self, symbol: str, side: str, amount: float, order_type: str = "market", price: float = None, cfg: dict = None, mode: str = "futures") -> Dict:
        params = {"category": "linear"}
        normalized_symbol = self._normalize_symbol(symbol, mode)
        if mode == "spot":
            params = {"type": "spot"}
        try:
            if order_type == "market":
                ob = await self.fetch_orderbook(normalized_symbol, 1)
                ref_price = ob["asks"][0][0] if side == "buy" and ob["asks"] else (ob["bids"][0][0] if ob["bids"] else price)
                amount_f = await self._normalize_amount(normalized_symbol, amount)
                if amount_f <= 0:
                    return {"status": "rejected", "reason": "amount rounded to zero", "mode": cfg.get("mode", "live") if isinstance(cfg, dict) else "live", "order_type": mode}
                signed = dict(params)
                signed.update(await self._signed_params())
                order = await self.exchange.create_order(normalized_symbol, "market", side, amount_f, params=signed)
            else:
                if price is None:
                    return {"status": "rejected", "reason": "Limit orders require a price", "mode": cfg.get("mode", "live") if isinstance(cfg, dict) else "live", "order_type": mode}
                amount_f = float(self.exchange.amount_to_precision(normalized_symbol, amount))
                price_f = float(self.exchange.price_to_precision(normalized_symbol, price))
                if amount_f <= 0:
                    return {"status": "rejected", "reason": "amount rounded to zero", "mode": cfg.get("mode", "live") if isinstance(cfg, dict) else "live", "order_type": mode}
                signed = dict(params)
                signed.update(await self._signed_params())
                order = await self.exchange.create_order(normalized_symbol, order_type, side, amount_f, price_f, params=signed)
            order = await self._enrich_order(order, normalized_symbol)
            return {"status": "filled", "order": order, "mode": cfg.get("mode", "live") if isinstance(cfg, dict) else "live", "order_type": mode}
        except Exception as e:
            msg, should_retry = _coerce_order_error(e)
            if should_retry:
                try:
                    await asyncio.sleep(0.5)
                    signed = dict(params)
                    signed.update(await self._signed_params())
                    if order_type == "market":
                        order = await self.exchange.create_order(normalized_symbol, "market", side, amount_f, params=signed)
                    else:
                        order = await self.exchange.create_order(normalized_symbol, order_type, side, amount_f, price_f, params=signed)
                    order = await self._enrich_order(order, normalized_symbol)
                    return {"status": "filled", "order": order, "mode": cfg.get("mode", "live") if isinstance(cfg, dict) else "live", "order_type": mode}
                except Exception as e2:
                    msg = _coerce_order_error(e2)[0]
            return {"status": "rejected", "reason": msg, "mode": cfg.get("mode", "live") if isinstance(cfg, dict) else "live", "order_type": mode}

    async def _enrich_order(self, order, symbol):
        if not isinstance(order, dict):
            return order
        if order.get("average") and order.get("price"):
            return order
        order_id = order.get("id")
        if not order_id:
            return order
        fetched = await self.fetch_order_safe(order_id, symbol)
        if isinstance(fetched, dict):
            merged = {**order, **fetched}
            return merged
        return order

    async def fetch_order_safe(self, order_id: str, symbol: str):
        for _ in range(3):
            try:
                return await self.exchange.fetch_order(order_id, symbol)
            except Exception:
                await asyncio.sleep(0.6)

    async def fetch_positions(self) -> Dict:
        for _ in range(3):
            try:
                params = {"category": "linear", **await self._ts_params()}
                result = await self.exchange.fetch_positions(params=params)
                if isinstance(result, list):
                    return result
                return result.get("result", []) if isinstance(result, dict) else []
            except Exception:
                await asyncio.sleep(0.5)
        return []

    async def fetch_last_closed_orders(self, symbol: str, limit: int = 20):
        try:
            return await self.exchange.fetch_closed_orders(symbol, params={"category": "linear"}, limit=limit)
        except Exception:
            return []

    async def place_stop_order(self, symbol: str, side: str, amount: float, trigger_price: float, cfg: dict = None, mode: str = "futures") -> Dict:
        normalized_symbol = self._normalize_symbol(symbol, mode)
        params = {"category": "linear"}
        if mode == "spot":
            params = {"type": "spot"}
        try:
            amount_f = await self._normalize_amount(normalized_symbol, amount)
            trigger_price = float(self.exchange.price_to_precision(normalized_symbol, trigger_price))
            if amount_f <= 0:
                return {"status": "rejected", "reason": "amount rounded to zero"}
            order = await self.exchange.create_order(
                normalized_symbol,
                "market",
                side,
                amount_f,
                params={**params, "triggerPrice": trigger_price, "reduceOnly": True},
            )
            order = await self._enrich_order(order, normalized_symbol)
            return {"status": order.get("status", "submitted"), "order": order}
        except Exception as e:
            msg = str(e)
            if hasattr(e, "args") and e.args:
                msg = str(e.args[0]) if isinstance(e.args[0], str) else msg
            return {"status": "rejected", "reason": f"{type(e).__name__}: {msg}"}

    async def place_take_profit_order(self, symbol: str, side: str, amount: float, trigger_price: float, cfg: dict = None, mode: str = "futures") -> Dict:
        normalized_symbol = self._normalize_symbol(symbol, mode)
        params = {"category": "linear"}
        if mode == "spot":
            params = {"type": "spot"}
        try:
            amount_f = await self._normalize_amount(normalized_symbol, amount)
            trigger_price = float(self.exchange.price_to_precision(normalized_symbol, trigger_price))
            if amount_f <= 0:
                return {"status": "rejected", "reason": "amount rounded to zero"}
            order = await self.exchange.create_order(
                normalized_symbol,
                "market",
                side,
                amount_f,
                params={**params, "triggerPrice": trigger_price, "reduceOnly": True},
            )
            order = await self._enrich_order(order, normalized_symbol)
            return {"status": order.get("status", "submitted"), "order": order}
        except Exception as e:
            msg = str(e)
            if hasattr(e, "args") and e.args:
                msg = str(e.args[0]) if isinstance(e.args[0], str) else msg
            return {"status": "rejected", "reason": f"{type(e).__name__}: {msg}"}

    async def cancel_order(self, order_id: str, symbol: str, mode: str = "futures") -> bool:
        normalized_symbol = self._normalize_symbol(symbol, mode)
        for _ in range(2):
            try:
                await self.exchange.cancel_order(order_id, normalized_symbol, params={"category": "linear" if mode == 'futures' else {"type": "spot"}})
                return True
            except Exception:
                await asyncio.sleep(0.4)
        return False

    async def close(self):
        if self.exchange:
            await self.exchange.close()


def ccxt_symbol(raw: str) -> str:
    return raw if '/' in str(raw) else str(raw).replace('USDT', '/USDT:USDT')
