#!/usr/bin/env python3
"""Live market stream abstraction.

Runs inside the main asyncio event loop and updates shared state safely.
"""
from __future__ import annotations

import asyncio
import time
from typing import Dict, Optional


class MarketStream:
    def __init__(self, exchange, symbols, poll_interval: float = 1.0):
        self.exchange = exchange
        self.symbols = symbols
        self.poll_interval = poll_interval
        self._latest: Dict[str, Dict] = {}
        self._task: Optional[asyncio.Task] = None

    def start(self, loop=None):
        if loop is None:
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
        self._task = loop.create_task(self._loop())

    def stop(self):
        if self._task:
            self._task.cancel()
            self._task = None

    def latest(self, symbol: str) -> Optional[Dict]:
        return self._latest.get(symbol)

    async def fetch_ohlcv(self, symbol: str, timeframe: str = "1m", limit: int = 10):
        params = {"timeframe": timeframe, "limit": limit}
        try:
            data = await self.exchange.fetch_ohlcv(symbol, timeframe=timeframe, limit=limit)
            print(f"[OHLCV_STREAM] symbol={symbol} timeframe={timeframe} params={params} len={len(data) if isinstance(data, list) else 'NA'}")
            return data if isinstance(data, list) else []
        except Exception as e:
            print(f"[OHLCV_STREAM] symbol={symbol} timeframe={timeframe} params={params} error={e}")
            return []

    async def _loop(self):
        last_prices: Dict[str, float] = {}
        last_ob: Dict[str, Dict] = {}
        while True:
            for symbol in self.symbols:
                price = None
                ob = None
                source = None
                try:
                    try:
                        ob = await self.exchange.fetch_order_book(symbol, 5)
                        last_ob[symbol] = ob
                    except Exception:
                        ob = last_ob.get(symbol)
                    if ob:
                        bids = ob.get("bids", [])
                        asks = ob.get("asks", [])
                        if bids and asks:
                            price = (bids[0][0] + asks[0][0]) / 2
                            source = "orderbook"
                    if price is None:
                        if symbol in last_prices and last_prices[symbol]:
                            price = last_prices[symbol]
                            source = "last_known"
                        else:
                            ticker = await self.exchange.fetch_ticker(symbol)
                            price = ticker.get("last")
                            source = "ticker"
                    if price is None and symbol in last_prices:
                        price = last_prices[symbol]
                        source = "last_known"
                    if price is not None:
                        last_prices[symbol] = float(price)
                        self._latest[symbol] = {
                            "symbol": symbol,
                            "price": last_prices[symbol],
                            "timestamp": int(time.time() * 1000),
                            "source": source,
                        }
                except Exception:
                    pass
                await asyncio.sleep(0.4)
            await asyncio.sleep(self.poll_interval)
