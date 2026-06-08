════════════════════════════════════════════════════════════════════════════════
HERMES TASK: FIX TRADING BOT — EXACT CODE REPLACEMENTS
════════════════════════════════════════════════════════════════════════════════

Work ONLY in /mnt/data/Hermes/trading-bot/. Do NOT touch any other project.
After EVERY file change, run: python -m py_compile <file> && echo 'SYNTAX_OK'

CRITICAL: Create and maintain a file called CHANGES.md in the project root.
After each step, append to CHANGES.md with this exact format:

## YYYY-MM-DD HH:MM UTC — Step N
- File: <filename>
- Action: <what was changed>
- Lines affected: <line numbers>
- Verification: <test run and result>
- Status: PASS / FAIL

════════════════════════════════════════════════════════════════════════════════
STEP 1: Fix execution.py — Remove manual timestamp bypass
════════════════════════════════════════════════════════════════════════════════

PROBLEM: _signed_params() injects a local timestamp, bypassing CCXT's 
adjustForTimeDifference sync. This causes REQ_TIMESTAMP INVALID.

In execution.py, find this method (around line 165):

OLD:
    async def _signed_params(self, extra=None):
        params = {"recvWindow": 60000, "timestamp": int(time.time() * 1000)}
        if extra:
            params.update(extra)
        return params

NEW:
    async def _signed_params(self, extra=None):
        params = {"recvWindow": 5000}
        if extra:
            params.update(extra)
        return params

PROBLEM: _ts_params() is dead code — computes offset but never used for signing.

In execution.py, find this method (around line 175) and DELETE THE ENTIRE METHOD:

DELETE:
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

PROBLEM: fetch_positions() calls the deleted _ts_params().

In execution.py, find fetch_positions() (around line 310) and replace the params line:

OLD:
        params = {"category": "linear", **await self._ts_params()}

NEW:
        params = {"category": "linear"}

VERIFICATION for Step 1:
1. python -m py_compile execution.py && echo 'SYNTAX_OK'
2. Run this test script and confirm 0 timestamp errors:

```python
import asyncio, yaml
from execution import ExchangeExecutor
cfg = yaml.safe_load(open('config.yaml'))
executor = ExchangeExecutor(cfg)

async def main():
    await executor.connect()
    for i in range(10):
        b = await executor.fetch_balance('linear')
        print('BALANCE', i, 'ok' if isinstance(b, dict) else 'FAIL')
    await executor.close()

asyncio.run(main())

Expected: All 10 prints say "ok", no REQ_TIMESTAMP INVALID.
After verification, append to CHANGES.md.
════════════════════════════════════════════════════════════════════════════════
STEP 2: Fix execution.py — Simplify fetch_ohlcv() to avoid rate limits
════════════════════════════════════════════════════════════════════════════════
PROBLEM: fetch_ohlcv() tries 12 symbol×param combinations per call.
With 6 symbols, that's 72 API calls per tick — hits Bybit rate limits.
This is why OHLCV returns empty.
In execution.py, replace the ENTIRE fetch_ohlcv() method:
OLD:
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
LOG.info("[OHLCV] symbol=%s timeframe=%s params=%s returned_type=%s len=%s first=%s last=%s", market_symbol, timeframe, params, type(data).name, len(data) if isinstance(data, list) else -1, data[0] if isinstance(data, list) and data else None, data[-1] if isinstance(data, list) and data else None)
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
NEW:
async def fetch_ohlcv(self, symbol: str, timeframe: str = "15m", limit: int = 100) -> List:
LOG.info("[OHLCV][ENTER] symbol=%s timeframe=%s limit=%s", symbol, timeframe, limit)
normalized = self._normalize_symbol(symbol, "futures" if ":" in symbol else "spot")
params = {"category": "linear"} if ":" in symbol else {"type": "spot"}
try:
data = await self.exchange.fetch_ohlcv(normalized, timeframe=timeframe, limit=limit, params=params)
LOG.info("[OHLCV] symbol=%s timeframe=%s len=%s", normalized, timeframe, len(data) if isinstance(data, list) else -1)
return data if isinstance(data, list) else []
except Exception as e:
LOG.warning("[OHLCV] failed symbol=%s error=%s", normalized, e)
return []
VERIFICATION for Step 2:

    python -m py_compile execution.py && echo 'SYNTAX_OK'
    Run this test for all 6 symbols:

Python

import asyncio, yaml
from execution import ExchangeExecutor
cfg = yaml.safe_load(open('config.yaml'))
executor = ExchangeExecutor(cfg)

async def main():
    await executor.connect()
    syms = cfg['trading']['symbols']['futures'] + cfg['trading']['symbols'].get('spot', [])
    for sym in syms:
        data = await executor.fetch_ohlcv(sym, cfg['trading']['timeframe'], limit=5)
        print(sym, 'len=', len(data))
    await executor.close()

asyncio.run(main())

Expected: All 6 symbols return len >= 1 (non-empty).
After verification, append to CHANGES.md.
════════════════════════════════════════════════════════════════════════════════
STEP 3: Fix run.py — Remove double-division in sizing
════════════════════════════════════════════════════════════════════════════════
PROBLEM: risk.size_position() already returns coin amount (target_notional / price).
run.py divides by price AGAIN, making size = target_notional / price².
This produces micro-orders that get rejected.
In run.py, find this line (around line 293):
OLD:
size = float(risk.size_position(symbol, balance, signal, current_price=price_for_sizing))
if size <= 0:
journal.log(f"[SKIP] {symbol} size=0 after size_position")
continue
size = size / price_for_sizing if price_for_sizing else size
NEW:
size = float(risk.size_position(symbol, balance, signal, current_price=price_for_sizing))
if size <= 0:
journal.log(f"[SKIP] {symbol} size=0 after size_position")
continue
# size_position() already returns coin amount, do NOT divide again
PROBLEM: The raise in the amount_to_precision except block kills the entire loop.
In run.py, find this block (around line 305):
OLD:
try:
size_after = float(executor.exchange.amount_to_precision(nsym, size))
except Exception as e:
journal.log(f"[ERROR] amount_to_precision failed symbol={symbol} size={size:.8f} error={e}")
size_after = size
raise
NEW:
try:
size_after = float(executor.exchange.amount_to_precision(nsym, size))
except Exception as e:
journal.log(f"[ERROR] amount_to_precision failed symbol={symbol} size={size:.8f} error={e}")
continue  # Skip this symbol, don't kill the loop
PROBLEM: The bare except Exception: pass after sizing swallows all errors.
In run.py, find this block (around line 320):
OLD:
except Exception:
pass
NEW:
except Exception as e:
journal.log(f"[ERROR] post-sizing exception symbol={symbol} error={e}")
continue
VERIFICATION for Step 3:

    python -m py_compile run.py && echo 'SYNTAX_OK'
    Run a dry-run test and check logs for [SIZING_PRE], [SIZING_POST].
    Confirm sizes are reasonable (not 0.0000001).
    After verification, append to CHANGES.md.

════════════════════════════════════════════════════════════════════════════════
STEP 4: Fix dashboard_server.py — Remove double except and return real errors
════════════════════════════════════════════════════════════════════════════════
PROBLEM: read_executed() has an unreachable second except.
In dashboard_server.py, find read_executed() (around line 155):
OLD:
def read_executed():
rows = []
try:
if not EXECUTED_TRADES_FILE.exists():
return []
text = _read_csv_shared(EXECUTED_TRADES_FILE)
if not text.strip():
return []
plain_rows = _parse_csv_rows(text)
except Exception:
return []
except Exception:
plain_rows = []
for row in plain_rows:
NEW:
def read_executed():
rows = []
try:
if not EXECUTED_TRADES_FILE.exists():
return []
text = _read_csv_shared(EXECUTED_TRADES_FILE)
if not text.strip():
return []
plain_rows = _parse_csv_rows(text)
except Exception as e:
import logging
logging.getLogger(name).warning("read_executed failed: %s", e)
return []
for row in plain_rows:
PROBLEM: handle_decisions and handle_executed return empty arrays with error:null.
In dashboard_server.py, find handle_decisions (aiohttp section, around line 540):
OLD:
async def handle_decisions(request):
try:
payload = read_decisions()
except Exception as e:
payload = []
return web.json_response({"decisions": payload, "error": None})
NEW:
async def handle_decisions(request):
try:
payload = read_decisions()
return web.json_response({"decisions": payload, "error": None})
except Exception as e:
import logging
logging.getLogger(name).exception("handle_decisions failed")
return web.json_response({"decisions": None, "error": str(e)}, status=500)
In dashboard_server.py, find handle_executed (aiohttp section, around line 530):
OLD:
async def handle_executed(request):
try:
payload = read_executed()
except Exception as e:
payload = []
return web.json_response({"executed": payload, "error": None})
NEW:
async def handle_executed(request):
try:
payload = read_executed()
return web.json_response({"executed": payload, "error": None})
except Exception as e:
import logging
logging.getLogger(name).exception("handle_executed failed")
return web.json_response({"executed": None, "error": str(e)}, status=500)
VERIFICATION for Step 4:

    python -m py_compile dashboard_server.py && echo 'SYNTAX_OK'
    Start the server: python dashboard_server.py &
    curl -s http://localhost:8090/api/decisions | head -c 200
    curl -s http://localhost:8090/api/executed-trades | head -c 200
    Expected: Both return 200 with JSON.
    After verification, append to CHANGES.md.

════════════════════════════════════════════════════════════════════════════════
STEP 5: Fix run.py — Position refresh symbol normalization
════════════════════════════════════════════════════════════════════════════════
PROBLEM: Position refresh uses string replace that doesn't match state keys.
"BTCUSDT" -> "BTC/USDT" but state uses "BTC/USDT:USDT".
In run.py, find the position refresh loop (around line 470):
OLD:
sym = sym_r.replace("USDT", "/USDT") if sym_r.endswith("USDT") else sym_r
NEW:
sym = executor._normalize_symbol(sym_r, cfg.get("mode", "live"))
VERIFICATION for Step 5:

    python -m py_compile run.py && echo 'SYNTAX_OK'
    After verification, append to CHANGES.md.

════════════════════════════════════════════════════════════════════════════════
STEP 6: Fix risk.py — Remove hardcoded BTC special case
════════════════════════════════════════════════════════════════════════════════
PROBLEM: Hardcoded BTC min_amount = 0.001 is fragile. Exchange limits handle this.
In risk.py, find size_position() (around line 45):
OLD:
# Enforce exchange minimum amount precision for known symbols to avoid order rejections.
# Scope fix to the exact known failure path.
if str(symbol) == "BTC/USDT:USDT":
min_amount = 0.001
if size < min_amount:
size = min_amount
return max(size, 0.0)
NEW:
return max(size, 0.0)
VERIFICATION for Step 6:

    python -m py_compile risk.py && echo 'SYNTAX_OK'
    After verification, append to CHANGES.md.

════════════════════════════════════════════════════════════════════════════════
STEP 7: Add structured logging setup
════════════════════════════════════════════════════════════════════════════════
In execution.py, add at the top of the file (after imports, before class):
ADD:
Ensure logging is visible
logging.basicConfig(
level=logging.INFO,
format="%(asctime)s %(levelname)s %(name)s %(message)s",
handlers=[logging.StreamHandler()]
)
In run.py, add at the top of decision_loop() (after cfg = load_config()):
ADD:
import logging
logging.basicConfig(
level=logging.INFO,
format="%(asctime)s %(levelname)s %(name)s %(message)s",
handlers=[logging.StreamHandler()]
)
VERIFICATION for Step 7:

    Run bot for one tick. Check logs/ directory for [OHLCV] and [SIZING] entries.
    After verification, append to CHANGES.md.

════════════════════════════════════════════════════════════════════════════════
STEP 8: Final integration test
════════════════════════════════════════════════════════════════════════════════

    Stop any running bot: python botctl.py stop
    Run syntax check on ALL modified files:
    python -m py_compile execution.py run.py dashboard_server.py risk.py
    Set mode to "dry_run" in config.yaml
    Start bot: python run.py
    Let it run for 3 ticks (about 6 seconds).
    Check logs/bot-YYYY-MM-DD.log for:
        [OHLCV] entries with non-empty data
        [SIZING_PRE] / [SIZING_POST] with reasonable sizes
        No [ERROR] amount_to_precision failed
        No [SKIP] size=0 after size_position for BTC
    Start dashboard: python dashboard_server.py &
    curl http://localhost:8090/api/decisions -> 200 + JSON
    curl http://localhost:8090/api/executed-trades -> 200 + JSON

If all pass:
git add -A
git commit -m "Fix: timestamp sync, OHLCV rate limits, sizing, dashboard errors"
git push origin main
After final verification, append FINAL STATUS to CHANGES.md.
════════════════════════════════════════════════════════════════════════════════
RULES:

    Work ONLY in /mnt/data/Hermes/trading-bot/
    ONE file at a time
    Syntax check after EVERY change
    Verify with test script before declaring PASS
    Update CHANGES.md after EVERY step
    Do NOT add new features
    Do NOT refactor unrelated code
    If a test fails, fix it before moving to next step
    ════════════════════════════════════════════════════════════════════════════════

