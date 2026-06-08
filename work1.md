═══════════════════════════════════════════════════════════════════════════════
                    TRADING BOT — BUG FIX PACKAGE v2
═══════════════════════════════════════════════════════════════════════════════

CRITICAL RULES:
- Work ONLY in /mnt/data/Hermes/trading-bot/
- After EVERY file change: python -m py_compile <file> && echo 'SYNTAX_OK'
- Create and update: /mnt/data/Hermes/trading-bot/CHANGES_TRACKING.md
- If any step fails, STOP and report the error. Do NOT continue.
- Do NOT touch any other project.

═══════════════════════════════════════════════════════════════════════════════
                    FILE 1: execution.py — 3 fixes
═══════════════════════════════════════════════════════════════════════════════

FIX 1.1 — _signed_params(): Remove manual timestamp
─────────────────────────────────────────────────────────────────────────────
FIND:
    async def _signed_params(self, extra=None):
        params = {"recvWindow": 60000, "timestamp": int(time.time() * 1000)}
        if extra:
            params.update(extra)
        return params

REPLACE WITH:
    async def _signed_params(self, extra=None):
        params = {"recvWindow": 5000}
        if extra:
            params.update(extra)
        return params

FIX 1.2 — Delete _ts_params() entirely
─────────────────────────────────────────────────────────────────────────────
FIND the entire method _ts_params() (starts around line 175) and DELETE it.
No code calls this method. It is dead code.

FIX 1.3 — Simplify fetch_ohlcv()
─────────────────────────────────────────────────────────────────────────────
FIND the entire fetch_ohlcv() method and REPLACE with:

    async def fetch_ohlcv(self, symbol: str, timeframe: str = "15m", limit: int = 100) -> List:
        LOG.info("[OHLCV][ENTER] symbol=%s timeframe=%s limit=%s", symbol, timeframe, limit)
        try:
            params = {"category": "linear"}
            data = await self.exchange.fetch_ohlcv(symbol, timeframe=timeframe, limit=limit, params=params)
            LOG.info("[OHLCV] symbol=%s len=%s", symbol, len(data) if isinstance(data, list) else -1)
            return data if isinstance(data, list) else []
        except Exception as e:
            LOG.warning("[OHLCV] FAILED symbol=%s error=%s", symbol, e)
            return []

VERIFICATION for execution.py:
    python -m py_compile execution.py && echo 'SYNTAX_OK'
    Then run: grep -n "_ts_params" execution.py
    Expected output: NOTHING (method deleted)
    Then run: grep -n "timestamp.*time.time" execution.py
    Expected output: NOTHING (manual timestamp removed)

═══════════════════════════════════════════════════════════════════════════════
                    FILE 2: run.py — 4 fixes
═══════════════════════════════════════════════════════════════════════════════

FIX 2.1 — Remove double-division in sizing
─────────────────────────────────────────────────────────────────────────────
FIND:
    size = float(risk.size_position(symbol, balance, signal, current_price=price_for_sizing))
    if size <= 0:
        journal.log(f"[SKIP] {symbol} size=0 after size_position")
        continue
    size = size / price_for_sizing if price_for_sizing else size

REPLACE WITH:
    size = float(risk.size_position(symbol, balance, signal, current_price=price_for_sizing))
    if size <= 0:
        journal.log(f"[SKIP] {symbol} size=0 after size_position")
        continue
    # size_position() already returns coin amount — do NOT divide by price again

FIX 2.2 — Change raise to continue
─────────────────────────────────────────────────────────────────────────────
FIND:
    except Exception as e:
        journal.log(f"[ERROR] amount_to_precision failed symbol={symbol} size={size:.8f} error={e}")
        size_after = size
        raise

REPLACE WITH:
    except Exception as e:
        journal.log(f"[ERROR] amount_to_precision failed symbol={symbol} size={size:.8f} error={e}")
        continue

FIX 2.3 — Add logging to bare except
─────────────────────────────────────────────────────────────────────────────
FIND:
    except Exception:
        pass

REPLACE WITH:
    except Exception as e:
        journal.log(f"[ERROR] post-sizing execution error for {symbol}: {e}")

FIX 2.4 — Fix position refresh symbol normalization
─────────────────────────────────────────────────────────────────────────────
FIND:
    sym = sym_r.replace("USDT", "/USDT") if sym_r.endswith("USDT") else sym_r

REPLACE WITH:
    sym = executor._normalize_symbol(sym_r, "futures" if ":" in sym_r or "/" not in sym_r else "spot")

VERIFICATION for run.py:
    python -m py_compile run.py && echo 'SYNTAX_OK'
    Then run: grep -n "size = size / price" run.py
    Expected output: NOTHING (line removed)
    Then run: grep -n "raise$" run.py
    Expected output: NOTHING (raise removed)

═══════════════════════════════════════════════════════════════════════════════
                    FILE 3: dashboard_server.py — 3 fixes
═══════════════════════════════════════════════════════════════════════════════

FIX 3.1 — Fix read_executed() double except
─────────────────────────────────────────────────────────────────────────────
FIND:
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

REPLACE WITH:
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
            logging.getLogger(__name__).warning("read_executed failed: %s", e)
            return []

FIX 3.2 — Fix handle_decisions to return real errors
─────────────────────────────────────────────────────────────────────────────
FIND:
    async def handle_decisions(request):
        try:
            payload = read_decisions()
        except Exception as e:
            payload = []
        return web.json_response({"decisions": payload, "error": None})

REPLACE WITH:
    async def handle_decisions(request):
        try:
            payload = read_decisions()
            return web.json_response({"decisions": payload, "error": None})
        except Exception as e:
            import logging
            logging.getLogger(__name__).exception("handle_decisions failed")
            return web.json_response({"decisions": None, "error": str(e)}, status=500)

FIX 3.3 — Fix handle_executed same pattern
─────────────────────────────────────────────────────────────────────────────
FIND:
    async def handle_executed(request):
        try:
            payload = read_executed()
        except Exception as e:
            payload = []
        return web.json_response({"executed": payload, "error": None})

REPLACE WITH:
    async def handle_executed(request):
        try:
            payload = read_executed()
            return web.json_response({"executed": payload, "error": None})
        except Exception as e:
            import logging
            logging.getLogger(__name__).exception("handle_executed failed")
            return web.json_response({"executed": None, "error": str(e)}, status=500)

VERIFICATION for dashboard_server.py:
    python -m py_compile dashboard_server.py && echo 'SYNTAX_OK'
    Then run: grep -n "except Exception:" dashboard_server.py | wc -l
    Expected: 1 (only the one in read_executed, the second one removed)

═══════════════════════════════════════════════════════════════════════════════
                    FILE 4: risk.py — 1 fix
═══════════════════════════════════════════════════════════════════════════════

FIX 4.1 — Remove BTC hardcoded special case
─────────────────────────────────────────────────────────────────────────────
FIND:
        # Enforce exchange minimum amount precision for known symbols to avoid order rejections.
        # Scope fix to the exact known failure path.
        if str(symbol) == "BTC/USDT:USDT":
            min_amount = 0.001
            if size < min_amount:
                size = min_amount

DELETE those 5 lines. Exchange limit handling belongs in execution.py, not
hardcoded per symbol here.

VERIFICATION for risk.py:
    python -m py_compile risk.py && echo 'SYNTAX_OK'
    Then run: grep -n "BTC/USDT:USDT" risk.py
    Expected output: NOTHING

═══════════════════════════════════════════════════════════════════════════════
                    FILE 5: CHANGES_TRACKING.md
═══════════════════════════════════════════════════════════════════════════════

CREATE this file with this exact content:

```markdown
# Trading Bot Changes Tracking
Created: 2026-06-08

## Change Log
- [ ] FIX 1.1: execution.py _signed_params() — removed manual timestamp
- [ ] FIX 1.2: execution.py — deleted _ts_params()
- [ ] FIX 1.3: execution.py fetch_ohlcv() — simplified to single call
- [ ] FIX 2.1: run.py — removed double-division by price
- [ ] FIX 2.2: run.py — changed raise to continue
- [ ] FIX 2.3: run.py — added logging to bare except
- [ ] FIX 2.4: run.py — fixed position refresh symbol normalization
- [ ] FIX 3.1: dashboard_server.py — fixed read_executed() double except
- [ ] FIX 3.2: dashboard_server.py — handle_decisions returns 500 on error
- [ ] FIX 3.3: dashboard_server.py — handle_executed returns 500 on error
- [ ] FIX 4.1: risk.py — removed BTC hardcoded special case

## Verification Results
- [ ] All files syntax OK
- [ ] execution.py: no manual timestamp, no _ts_params
- [ ] run.py: no double-division, no bare raise
- [ ] dashboard_server.py: no double except, proper error responses
- [ ] risk.py: no BTC special case


After each fix, mark [x] and add verification output.
═══════════════════════════════════════════════════════════════════════════════
FINAL VERIFICATION
═══════════════════════════════════════════════════════════════════════════════
After ALL fixes, run:

    Syntax check all files:
    python -m py_compile execution.py run.py dashboard_server.py risk.py
    Verify no old code remains:
    grep -n "timestamp.*time.time" execution.py || echo "PASS: no manual timestamp"
    grep -n "_ts_params" execution.py || echo "PASS: _ts_params deleted"
    grep -n "size = size / price" run.py || echo "PASS: no double division"
    grep -n "raise$" run.py || echo "PASS: no bare raise"
    grep -n "except Exception:" dashboard_server.py | wc -l | grep 1 || echo "FAIL: still has double except"
    Update CHANGES_TRACKING.md with all results.
    git add -A && git commit -m "Fix: timestamp bypass, double division, error handling, symbol normalization" && git push