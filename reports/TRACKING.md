# Trading Bot Tracking Report
Created: 2026-06-07
Project: /mnt/data/Hermes/trading-bot
Mode: live

## Main Objective
Build and operate a reliable live trading bot that can analyze markets, make trading decisions, and execute trades correctly across multiple symbols with full observability, accurate sizing, and clear traceability of every action.

## Current Live State
- Bot controller: `python3 botctl.py` -> reports `mode=live`, `status=stopped` at end of this trajectory.
- Dashboard backend: `dashboard_server.py`
- Dashboard frontend dev server: `dashboard` (Node/Vite)
- Artifacts:
  - journal: `journal/trades.csv`
  - reviews: `reviews/YYYY-MM-DD.md`
  - state: `state.json`
  - log: `logs/bot-YYYY-MM-DD.log`

## Goals
1. Restore reliable live trade execution for all symbols.
2. Sizing and execution must use exchange-provided price + amount limits/precision, not ad-hoc constants.
3. Add broad, structured functional logging to eliminate guesswork.
4. Maintain this report as the single source of truth for issues, fixes, and decisions.

## High-Level Finding So Far
- BTC/USDT rejections are not a single bug; they are a sizing mismatch.
- The model used `risk.py size_position()` with global notional sizing, producing BTC amounts below Bybit's 0.001 minimum amount precision.
- Other symbols execute because their minimum amount precision is much lower; BTC is an outlier by absolute value, not by framework problem.
- If we derive amount from exchange market data first, then normalize, the rest of the framework works.

## Completed Actions
1. `journal.py`: initialized `self._csv_lock` in `Journal.__init__`.
2. `execution.py`:
   - Enabled `adjustTimeDifference` / `adjustForTimeDifference`.
   - Raised `recvWindow` to 50000.
   - Added eager time sync in `_ts_params()`.
   - Added `_normalize_amount()` wrapper using `amount_to_precision()` and exchange limits.
   - Strengthened `execute()` reject paths when `amount_f <= 0`.
   - Exposed `fetch_positions` method.
3. `run.py`:
   - Added pre-execution market limits lookup before trading each symbol.
   - Added brief debug traces around sizing and market-limit checks.
4. `risk.py` read and analyzed.

## Confirmed Issues
1. Timestamp drift errors: `req_timestamp invalid`.
   - Cause: client/server clock offset.
   - Fix: `adjustTimeDifference=True` + `recvWindow=50000` + eager `load_time_diff()`.
   - Status: implemented; needs live verification.

2. UnboundLocalError in `execute()` path:
   - Cause: nested amount handling closure / retry path reuse.
   - Fix: direct inline normalization with `_normalize_amount()`.
   - Status: implemented; needs live verification.

3. BTC sub-minimum sizing:
   - Cause: `target_notional = usdt * 0.01`, then `size = target_notional / price`, which is below 0.001 BTC at current BTC prices.
   - Fix options:
     - A) use live market min lot and `amount_to_precision()` to compute a compliant amount from current price + quote balance
     - B) special-case BTC to 0.001
   - Decision pending confirmation from user.

4. Missing `fetch_positions` attribute:
   - Cause: wrapper class did not expose underlying ccxt method.
   - Fix: added wrapper method.
   - Status: implemented; needs live verification.

5. Persistent logging/observability gaps:
   - `run.py` does emit journal.log lines, but coverage is not comprehensive for EB/OB fetch, strategy evaluation, risk blockers.
   - Needs per-function structured trace logs.

6. frontend (decision section is wrong):
   - its showing the columns same as the dashboard which is not acceptable.
   - the decision section should show the time, pair, reason, side, type, status and anything related to decision
   - it should have the entry for every trade that is executed/not executed, delayed oor anything 
## Live Test Result (latest run)
Tested by: bot restart + log review
Outcome: partially working, not fully fixed

### Working
- Boot: config loaded, balance fetched (5443.08 USDT)
- Market stream: started
- Live trades executed:
  - BUY NEAR/USDT:USDT
  - BUY BNB/USDT:USDT
  - BUY ETH/USDT:USDT
  - BUY XRP/USDT:USDT
- No new `fetch_positions` errors in latest pass
- No new timestamp errors in latest pass

### Not Working
- OHLCV consistently empty across symbols:
  - OHLCV empty BTC/USDT:USDT 1m
  - OHLCV empty ETH/USDT:USDT 1m
  - OHLCV empty SOL/USDT:USDT 1m
  - OHLCV empty XRP/USDT:USDT 1m
  - OHLCV empty NEAR/USDT:USDT 1m
  - OHLCV empty BNB/USDT:USDT 1m
- This prevents strategy evaluation/execution on many ticks

## Determined Next Issue
- OHLCV fetch path is failing silently except via “empty” log path
- Need exact OHLCV request symbols, timeframes, params, and returned data shape

## Identified Code Issues
1. `src/strategies/market_stream.py` defines `_loop()` twice:
   - first definition: line 38
   - second definition: line 76
   - likely unintended duplicate from multiple patches in this trajectory
   - effect: stream logic is defined twice, can cause unexpected behavior during runtime
+      - Fix: removed first duplicate definition in line 38-74.
+
+2. OHLCV fetch path narrowed:
+   - Verified externally that Bybit demo OHLCV works for all 6 config symbols with same exchange options.
+   - Confirmed configs returned 5 candles for `1m` and `1h`.
+   - This excludes the broad root causes: exchange OHLCV outage, all-symbol delist, malformed markets, and blocked analyzer.
+   - Most likely remaining causes are now runtime-only:
+     a. Request pattern/rate-limit behavior under the bot’s per-symbol hot loop
+     b. `fetch_ohlcv()` trying too many candidates/params variants and hitting a silent-empty variant
+   - Next action: instrument `fetch_ohlcv` and order path to reveal exact symbol/timeframe/params attempted and why each result is treated as empty.
+
+3. Coverage gap in trade record review:
+   - Bot can execute and NOT have review entries; the review section needs entries for every trade (executed or not executed, delayed, or anything).

## Live Test Result (latest run)
- Are we allowed to change `risk.py` sizing behavior, or should we keep that file untouched and handle it entirely in `run.py`/`execution.py`?
- Are there minimum notional requirements per symbol other than BTC/USDT?

## Pending Work
1. Rewrite size derivation:
   - read `exchange.market(symbol).limits.amount.min`
   - read `exchange.market(symbol).precision.amount`
   - read price / balance
   - then compute properly normalized amount with `amount_to_precision()`
2. Add comprehensive trace logging:
   - every critical function logs entry/exit/errors
3. Remove all temporary debug/trace noise from `run.py` once stable coverage is in place
4. Verify all paths compile and then restart via `botctl`
5. Confirm BTC orders are now accepted or properly handled with reason
6. Update this report with results and final status

## Risk Note
- Live bot is currently stopped and cannot auto-trade until restarted.
