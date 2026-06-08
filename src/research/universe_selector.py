#!/usr/bin/env python3
"""Connect to public data sources for pair selection."""

from __future__ import annotations

import asyncio
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import aiohttp


BASE = Path(__file__).parent

SOURCE_LOG = BASE / "data" / "universe_source_log.json"


def _ensure_dirs() -> None:
    (BASE / "data").mkdir(exist_ok=True)
    (BASE / "signals").mkdir(exist_ok=True)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


async def _fetch_url(session: aiohttp.ClientSession, url: str, params: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    headers = {
        "User-Agent": "Mozilla/5.0",
        "Accept": "application/json,text/plain,*/*",
        "Accept-Language": "en-US,en;q=0.9",
    }
    async with session.get(url, params=params, headers=headers, timeout=20) as resp:
        text = await resp.text()
        try:
            return json.loads(text)
        except Exception:
            return {"_text": text[:200]}


async def coinmarketcap_usdt() -> List[Dict[str, Any]]:
    url = "https://api.coinmarketcap.com/data-api/v3/cryptocurrency/listing"
    params = {
        "start": 1,
        "limit": 200,
        "sortBy": "volume_24h",
        "sortType": "desc",
        "convert": "USD",
        "marketType": "crypto",
        "cryptoType": "all",
    }

    async with aiohttp.ClientSession() as session:
        data = await _fetch_url(session, url, params=params)

    items: List[Dict[str, Any]] = []
    if not isinstance(data, dict):
        return items

    for coin in data.get("data", {}).get("cryptoCurrencyList", []):
        quote = ((coin.get("quotes") or [{}]))[0]
        if "USD" not in quote:
            continue
        usd = quote["USD"]
        name = coin.get("name")
        symbol = coin.get("symbol")
        mcap = usd.get("marketCap") or usd.get("market_cap") or 0
        volume = usd.get("volume24h") or usd.get("volume_24h") or 0
        items.append(
            {
                "name": name,
                "symbol": symbol,
                "marketcap": mcap,
                "volume_24h": volume,
                "price": usd.get("price"),
                "source": "coinmarketcap",
            }
        )
    return items


async def coingecko_usdt() -> List[Dict[str, Any]]:
    url = "https://api.coingecko.com/api/v3/coins/markets"
    params = {
        "vs_currency": "usd",
        "order": "volume_desc",
        "per_page": 250,
        "page": 1,
        "sparkline": "false",
    }

    async with aiohttp.ClientSession() as session:
        data = await _fetch_url(session, url, params=params)

    items: List[Dict[str, Any]] = []
    if not isinstance(data, list):
        return items

    for coin in data:
        items.append(
            {
                "name": coin.get("name"),
                "symbol": coin.get("symbol"),
                "marketcap": coin.get("market_cap") or 0,
                "volume_24h": coin.get("total_volume") or 0,
                "price": coin.get("current_price"),
                "source": "coingecko",
            }
        )
    return items


async def dexscreener_search() -> List[Dict[str, Any]]:
    url = "https://api.dexscreener.com/latest/dex/search"
    params = {"q": "USDT"}

    async with aiohttp.ClientSession() as session:
        data = await _fetch_url(session, url, params=params)

    items: List[Dict[str, Any]] = []
    if not isinstance(data, dict):
        return items

    for pair in data.get("pairs", []) or []:
        if (pair.get("quoteToken") or {}).get("symbol") != "USDT":
            continue
        base = pair.get("baseToken") or {}
        dex = pair.get("dex") or {}
        chain = pair.get("chainId")
        if chain in {"solana", "bsc"}:
            items.append(
                {
                    "name": base.get("name"),
                    "symbol": base.get("symbol"),
                    "marketcap": 0,
                    "volume_24h": pair.get("volume", {}).get("h24") or 0,
                    "price": pair.get("priceUsd"),
                    "source": f"dexscreener:{chain}:{dex.get('dexId')}",
                }
            )
    return items


async def select_universe() -> Dict[str, Any]:
    _ensure_dirs()
    rows: List[Dict[str, Any]] = []
    rows.extend(await coinmarketcap_usdt())
    rows.extend(await coingecko_usdt())
    rows.extend(await dexscreener_search())

    # Merge duplicate symbols by uppercasing symbol: prefer coins with marketcap fallback to public data, then dex only rows.
    ranked: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        sym = (row.get("symbol") or "").upper()
        if not sym:
            continue
        prev = ranked.get(sym)
        if not prev:
            ranked[sym] = row
            continue

        score_new = _score_row(row)
        score_old = _score_row(prev)
        if score_new >= score_old:
            ranked[sym] = row

    pooled = sorted(ranked.values(), key=_score_row, reverse=True)
    selected: List[Dict[str, Any]] = []
    for row in pooled:
        score = _score_row(row)
        if score <= 0:
            continue
        selected.append(row)
        if len(selected) >= 12:
            break

    result = {
        "as_of": _now(),
        "selected_count": len(selected),
        "selected": selected,
        "raw_count": len(rows),
        "merged_count": len(pooled),
    }

    out_path = BASE / "data" / "universe.json"
    out_path.write_text(json.dumps(result, indent=2))
    return result


def _score_row(row: Dict[str, Any]) -> float:
    mcap = float(row.get("marketcap") or 0)
    volume = float(row.get("volume_24h") or 0)
    score = 0.0
    if mcap >= 50_000_000:
        score += 1.0
    if volume >= 5_000_000:
        score += 1.0
    if row.get("price"):
        score += 0.5
    if row.get("source"):
        score += 0.25
    return score


async def main() -> int:
    result = await select_universe()
    print(json.dumps({"selected": [r.get("symbol") for r in result.get("selected", [])]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
