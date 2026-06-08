# Trading Bot Problem & Progress

## Goal
Make the live Bybit demo trading bot profitable and stable. Remove timestamp/skew errors that broke trades, eliminate zero-size orders, and improve signal quality.

## What I planned to design
- **Execution stability**: handle Bybit timestamp skew, add retries, normalize symbol formats.
- **Resilient data fetching**: wrap OHLCV/OB/trend in try/except; orderbook mid + cached fallback.
- **Better signals**: higher entry threshold, BTC down-trend block, cleaner RSI/MACD scoring.
- **Position sizing**: ensure `risk.size_position()` always returns a valid, exchange-compliant size.
- **Multi-pair screener**: rank opportunities each cycle (task 3, pending).
- **Verify**: restart bot, watch logs for real filled trades and no fresh `retCode 10002`.

## Current status (real, from latest logs)
- Bot is live; balance ~5453 USDT.
- `journal/trades.csv` shows many recent trades with `status=rejected`.
- Common reject reason: `amount rounded to zero`.
- Many trade rows also have `price=0`, meaning `run.py` failed to get a pricing anchor before sizing.
- Mixed `trend_down` / `trend_up` signals; BTC down-trend block is active.
- Last bot log: `SELL BNB/USDT:USDT | size=0.0923 | reason=trend_down`.
- `botctl.py status` confirms running with recent `last_seen`.

## Root cause of current issue
- The bot reaches `execute()`, but `amount_to_precision()` rounds some sizes to zero because:
  - The calculated size is below the exchange’s minimum amount for that market.
  - `risk.size_position()` returns a value that, when normalized by `amount_to_precision`, drops to zero for certain symbols.
- `price=0` happens when:
  - `live` stream is empty,
  - orderbook fetch fails or returns empty bids/asks,
  - `fetch_ticker` fallback is not used or returns `0`.

## What has been done
- `execution.py`: `_ts_params` (`recvWindow=20000`), adaptive server-time handling, OHLCV normalization (`/USDT:USDT` → `USDT`), retry/fallback.
- `run.py`: per-fetch try/except for OHLCV/OB/trend, reverse-trade close path, relaxed position refresh logging.
- `strategy.py`: entry threshold raised, BTC down-trend blocked, adjusted RSI/MACD scoring.
- `src/strategies/market_stream.py`: orderbook mid + cached price fallback.
- `pdp/report.md`: this file.

## Next step
- Fix `run.py` price fallback so `price_for_sizing` is never `None` when market data exists.
- Fix `risk.py` / `execution.py` size path so minimum exchange lot is respected and `amount_to_precision` never yields `0`.
- Then tune signals and add screener.

## Files changed so far
- `execution.py`
- `run.py`
- `strategy.py`
- `src/strategies/market_stream.py`
- `pdp/report.md`
