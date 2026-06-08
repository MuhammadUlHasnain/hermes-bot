#!/usr/bin/env python3
"""Tiny dashboard server: static React build + JSON bot APIs. Falls back to stdlib if aiohttp is missing."""
from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from pathlib import Path
from http.server import HTTPServer, BaseHTTPRequestHandler

HERE = Path(__file__).resolve().parent
STATE_FILE = HERE / "state.json"
PNL_FILE = HERE / "pnl_snapshot.json"
TRADES_FILE = HERE / "journal" / "trades.csv"
LOG_DIR = HERE / "logs"
BUILD_DIR = HERE / "dashboard" / "dist"
DASHBOARD_HTML_PATH = BUILD_DIR / "index.html"
EXECUTED_TRADES_FILE = HERE / "journal" / "executed.csv"
WALLETS_FILE = HERE / "wallets.json"
TRANSFERS_FILE = HERE / "transfers.csv"
REVIEWS_DIR = HERE / "reviews"

APP_PREFIX = "/api"
PORT = 8090
MAX_TRADES = 500
MAX_DECISIONS = 200
MAX_LOG_LINES = 300


### Helpers shared by both server backends ###
def read_json(path: Path, default=None):
    import fcntl, os
    lock_path = path.with_suffix(path.suffix + ".lock")
    if not lock_path.exists():
        try:
            return json.loads(path.read_text())
        except Exception:
            return default
    fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_SH)
    except Exception:
        pass
    try:
        return json.loads(path.read_text())
    except Exception:
        return default
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except Exception:
            pass
        try:
            os.close(fd)
        except Exception:
            pass


def _csv_lock_path(path: Path) -> Path:
    return path.with_suffix(path.suffix + ".lock")


def _read_csv_shared(path: Path) -> str:
    import fcntl, os
    if not path.exists():
        return ""
    lock_path = _csv_lock_path(path)
    if not lock_path.exists():
        try:
            return path.read_text(errors="ignore")
        except Exception:
            return ""
    fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH)
        except Exception:
            pass
        try:
            return path.read_text(errors="ignore")
        except Exception:
            return ""
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except Exception:
            pass
        try:
            os.close(fd)
        except Exception:
            pass


def _normalize_open_positions(raw):
    if isinstance(raw, dict):
        return raw or {}
    return {}


def _infer_type(symbol: str) -> str:
    if not symbol:
        return ""
    s = symbol.upper().replace(" ", "")
    if s.endswith(":USDT") or s.endswith(":USD") or "/" not in s:
        return "Futures"
    return "Spot"


def read_state_impl() -> dict:
    snapshot = read_json(PNL_FILE)
    if isinstance(snapshot, dict) and snapshot:
        state = dict(snapshot)
    else:
        state = dict(read_json(STATE_FILE, {}) or {})
        pnl = read_json(PNL_FILE, {}) or {}
        state.setdefault("balance_usdt", pnl.get("balance_usdt"))
        state.setdefault("daily_pnl", pnl.get("daily_pnl", 0))
        state.setdefault("open_positions", {})
        state.setdefault("reward_score", pnl.get("reward_score", 0))
        state.setdefault("skill_level", pnl.get("skill_level", 0))
        state.setdefault("winning_trades", pnl.get("winning_trades", 0))
        state.setdefault("losing_trades", pnl.get("losing_trades", 0))
        state.setdefault("total_trades", 0)
        state.setdefault("last_trade_time", {})
        state.setdefault("mode", "live")
    state.setdefault("last_trade_time", state.get("last_trade_time", {}))
    state.setdefault("mode", state.get("mode", "live"))
    state["open_positions"] = _normalize_open_positions(state.get("open_positions", {}))
    state.setdefault("open_positions_count", len(state["open_positions"]))
    return state


def read_state():
    return read_state_impl()


def _parse_csv_rows(text: str):
    rows = []
    reader = csv.DictReader(text.splitlines())
    for row in reader:
        rows.append({(k or "").strip(): (v or "").strip() for k, v in row.items()})
    return rows


def _normalize_number(value, default="0"):
    if value is None:
        return default
    value = str(value).strip()
    if not value:
        return default
    try:
        if "." in value:
            return str(float(value))
        return str(int(value))
    except Exception:
        return value


def read_trades():
    if not TRADES_FILE.exists():
        return []
    text = _read_csv_shared(TRADES_FILE)
    rows = []
    try:
        plain_rows = _parse_csv_rows(text)
    except Exception:
        plain_rows = []
    for row in plain_rows:
        symbol = row.get("symbol", "")
        trade_type = row.get("type") or row.get("Type") or _infer_type(symbol)
        rows.append(
            {
                "timestamp": row.get("timestamp", ""),
                "symbol": symbol,
                "side": row.get("side", ""),
                "size": _normalize_number(
                    row.get("size") or row.get("amount") or row.get("qty")
                ),
                "price": row.get("price", ""),
                "status": row.get("status", ""),
                "reason": row.get("reason", ""),
                "pnl": row.get("pnl", ""),
                "notional": row.get("notional", ""),
                "mode": row.get("mode", ""),
                "type": trade_type,
            }
        )
    if not rows:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if not lines:
            return []
        header = [h.strip().lower().strip('"') for h in lines[0].split(",")]
        idx_type = next((i for i, h in enumerate(header) if h == "type"), None)
        for line in lines[1:]:
            parts = line.split(",", 11)
            symbol = parts[1] if len(parts) > 1 else ""
            trade_type = (
                parts[idx_type].strip('"').strip()
                if idx_type is not None and len(parts) > idx_type
                else ""
            ) or _infer_type(symbol)
            rows.append(
                {
                    "timestamp": parts[0] if len(parts) > 0 else "",
                    "symbol": symbol,
                    "side": parts[2] if len(parts) > 2 else "",
                    "size": _normalize_number(parts[3] if len(parts) > 3 else ""),
                    "price": parts[4] if len(parts) > 4 else "",
                    "status": parts[5] if len(parts) > 5 else "",
                    "reason": parts[6].strip('"') if len(parts) > 6 else "",
                    "pnl": parts[7] if len(parts) > 7 else "",
                    "notional": parts[8] if len(parts) > 8 else "",
                    "mode": parts[9] if len(parts) > 9 else "",
                    "type": trade_type,
                }
            )
    return rows[-MAX_TRADES:]


def read_log():
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    log_path = LOG_DIR / f"bot-{today}.log"
    if not log_path.exists():
        return ""
    lock_path = log_path.with_suffix(log_path.suffix + ".lock")
    if lock_path.exists():
        try:
            import fcntl, os
            fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o644)
        except Exception:
            fd = None
        if fd is not None:
            try:
                try:
                    fcntl.flock(fd, fcntl.LOCK_SH)
                except Exception:
                    pass
                try:
                    lines = list(log_path.read_text(errors="ignore").splitlines())
                finally:
                    try:
                        fcntl.flock(fd, fcntl.LOCK_UN)
                    except Exception:
                        pass
            finally:
                try:
                    os.close(fd)
                except Exception:
                    pass
        else:
            lines = list(log_path.read_text(errors="ignore").splitlines())
    else:
        lines = list(log_path.read_text(errors="ignore").splitlines())
    return "\n".join(lines[-MAX_LOG_LINES:]) if lines else ""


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
    for row in plain_rows:
        amount = (
            row.get("amount")
            or row.get("filled")
            or row.get("size")
            or row.get("qty")
            or "0"
        )
        avg = row.get("avg") or row.get("average") or row.get("price") or ""
        try:
            if avg and float(avg):
                avg = str(float(avg))
        except Exception:
            pass
        rows.append(
            {
                "timestamp": row.get("timestamp") or row.get("time") or "",
                "symbol": row.get("symbol") or row.get("pair") or "",
                "side": row.get("side", ""),
                "type": row.get("type") or row.get("order_type") or "",
                "amount": amount,
                "avg": avg,
                "status": row.get("status", ""),
                "orderId": row.get("orderId") or row.get("order_id") or "",
            }
        )
    return rows[-MAX_TRADES:]


def _sanitize_decision(value: str) -> str:
    if value is None:
        return ""
    return (
        str(value)
        .replace('"', "")
        .replace("'", "")
        .replace("\u201c", "")
        .replace("\u201d", "")
        .strip()
    )


def _parse_review_blocks(text: str):
    blocks = []
    for raw in text.split("## "):
        raw = raw.strip()
        if not raw:
            continue
        lines = [line.strip() for line in raw.splitlines() if line.strip() and not line.startswith("#")]
        if not lines:
            continue
        meta = {"timestamp": lines[0]}
        values = {}
        for line in lines[1:]:
            if ": `" in line:
                key, value = line.split(": `", 1)
                key = key.strip()
                if key.startswith("- "):
                    key = key[2:]
                values[_sanitize_decision(key)] = _sanitize_decision(value.rstrip("`"))
            elif line.startswith("- ") and ": " in line:
                key, value = line[2:].split(": ", 1)
                values[_sanitize_decision(key.strip())] = _sanitize_decision(value.strip())
        meta.update(values)
        blocks.append(meta)
    return blocks


def read_decisions():
    if not REVIEWS_DIR.exists():
        return []
    review_paths = sorted(REVIEWS_DIR.glob("*.md"), reverse=True)
    blocks: list[dict] = []
    for path in review_paths[:30]:
        try:
            text = _read_csv_shared(path)
        except Exception:
            continue
        blocks.extend(_parse_review_blocks(text))
    out = []
    for block in blocks:
        pair = _sanitize_decision(block.get("Pair", ""))
        raw_type = (_sanitize_decision(block.get("Type", "")) or "").upper()
        mode = _sanitize_decision(block.get("Mode", "")).lower()
        side = _sanitize_decision(block.get("Side", ""))
        reason = _sanitize_decision(block.get("Reason", ""))
        price = _sanitize_decision(block.get("Price") or block.get("Entry price", ""))
        size = _sanitize_decision(block.get("Size", ""))
        tp = _sanitize_decision(block.get("TP", ""))
        sl = _sanitize_decision(block.get("SL", ""))
        pnl = _sanitize_decision(block.get("Realized PnL", ""))
        if " | " in raw_type:
            kind, blocked_reason = raw_type.split(" | ", 1)
            reason = f"{reason} | {blocked_reason}" if reason else blocked_reason
        else:
            kind = raw_type
        mapping = {"OPENING": "opening", "BLOCKED": "blocked", "CLOSING": "closing", "SKIPPED": "skipped"}
        status = mapping.get(kind, kind.lower())
        if mode == "spot":
            trade_type = "Spot"
        elif mode == "futures" or pair.endswith(":USDT") or pair.endswith(":USD") or ("/" not in pair and pair):
            trade_type = "Futures"
        else:
            trade_type = mode.capitalize() if mode else ""
        out.append(
            {
                "timestamp": block.get("timestamp", ""),
                "symbol": pair,
                "side": side,
                "mode": mode,
                "type": trade_type,
                "status": status,
                "reason": reason,
                "price": price,
                "size": size,
                "tp": tp,
                "sl": sl,
                "pnl": pnl,
            }
        )
    return out[-MAX_DECISIONS:]


def append_transfer(row: dict) -> None:
    import fcntl, os
    lock_path = TRANSFERS_FILE.with_suffix(TRANSFERS_FILE.suffix + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
        except Exception:
            pass
        exists = TRANSFERS_FILE.exists()
        with TRANSFERS_FILE.open('a', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=list(row.keys()))
            if not exists:
                writer.writeheader()
            writer.writerow(row)
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except Exception:
            pass
        try:
            os.close(fd)
        except Exception:
            pass


def _read_open_positions():
    state = read_state_impl()
    positions = state.get("open_positions", {})
    if not isinstance(positions, dict):
        return []
    out = []
    for sym, pos in positions.items():
        if not isinstance(pos, dict):
            continue
        out.append({
            "symbol": sym,
            "side": pos.get("side", ""),
            "size": pos.get("size", ""),
            "entry_price": pos.get("entry_price", ""),
            "mode": pos.get("mode", ""),
            "order_type": pos.get("order_type", ""),
            "opened_at": pos.get("opened_at", ""),
            "tp": pos.get("tp", ""),
            "sl": pos.get("sl", ""),
        })
    return out


def read_wallets():
    if not WALLETS_FILE.exists():
        return {}
    try:
        return read_json(WALLETS_FILE, {})
    except Exception:
        return {}


def read_transfers():
    if not TRANSFERS_FILE.exists():
        return []
    text = _read_csv_shared(TRANSFERS_FILE)
    try:
        plain_rows = _parse_csv_rows(text)
    except Exception:
        plain_rows = []
    return plain_rows[-200:]


### Stdlib fallback server (no aiohttp) ###
class _FallbackHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # quiet
        return

    def _send_json(self, status_code, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, status_code, content: bytes):
        self.send_response(status_code)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(content)

    def _send_empty(self, status_code):
        self.send_response(status_code)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.end_headers()

    def do_OPTIONS(self):
        self._send_empty(204)

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path in ("/api/decisions", "/api/decisions/"):
            self._send_json(200, read_decisions())
            return
        if path == "/api/trades":
            self._send_json(200, read_trades())
            return
        if path == "/api/state":
            self._send_json(200, read_state_impl())
            return
        if path == "/api/executed-trades":
            self._send_json(200, read_executed())
            return
        if path == "/api/open-positions":
            self._send_json(200, _read_open_positions())
            return
        if path == "/api/log":
            self._send_json(200, {"log": read_log()})
            return
        if path == "/" or path == "/index.html":
            try:
                body = DASHBOARD_HTML_PATH.read_bytes()
                self._send_html(200, body)
                return
            except Exception:
                self._send_empty(404)
                return
        self._send_empty(404)


def _build_aiohttp_app():
    from aiohttp import web

    async def handle_index(request):
        return web.Response(text=DASHBOARD_HTML_PATH.read_text(), content_type="text/html")

    async def handle_state(request):
        return web.json_response(read_state_impl())

    async def handle_trades(request):
        return web.json_response(read_trades())

    async def handle_executed(request):
        try:
            payload = read_executed()
            return web.json_response({"executed": payload, "error": None})
        except Exception as e:
            import logging
            logging.getLogger(__name__).exception("handle_executed failed")
            return web.json_response({"executed": None, "error": str(e)}, status=500)

    async def handle_log(request):
        return web.json_response({"log": read_log()})

    async def handle_decisions(request):
        try:
            payload = read_decisions()
            return web.json_response({"decisions": payload, "error": None})
        except Exception as e:
            import logging
            logging.getLogger(__name__).exception("handle_decisions failed")
            return web.json_response({"decisions": None, "error": str(e)}, status=500)

    async def handle_open_positions(request):
        try:
            return web.json_response(_read_open_positions())
        except Exception as e:
            return web.json_response({"error": str(e)}, status=500)

    async def handle_deposit_addresses(request):
        wallets = read_wallets()
        out = {}
        for name, entry in wallets.items():
            if isinstance(entry, dict):
                out[name] = {
                    "address": entry.get("address") or entry.get("wallet_address") or entry.get("address", ""),
                    "network": entry.get("network") or entry.get("chain") or entry.get("chainId") or "",
                }
        return web.json_response(out)

    async def handle_deposit_wallets(request):
        return web.json_response(read_wallets())

    async def handle_deposit_balances(request):
        wallets = read_wallets()
        out = {}
        for name, meta in wallets.items():
            if not isinstance(meta, dict):
                continue
            out[name] = {
                "balance": meta.get("balance") if isinstance(meta.get("balance"), (int, float)) else None,
                "currency": meta.get("currency", ""),
                "raw": meta if name.endswith("raw") else {},
            }
        return web.json_response(out)

    async def handle_deposit_transfers(request):
        if request.method == "GET":
            return web.json_response(read_transfers()[-200:])
        body = await request.json()
        tx = {
            "timestamp": _now_iso(),
            "kind": body.get("kind") or body.get("type") or "",
            "from": body.get("from") or body.get("source") or "",
            "to": body.get("to") or body.get("destination") or "",
            "asset": body.get("asset") or body.get("currency") or "",
            "amount": body.get("amount") or body.get("quantity") or "",
            "status": body.get("status", "submitted"),
            "notes": body.get("notes") or body.get("memo") or "",
        }
        if not tx["from"] or not tx["to"] or not tx["amount"]:
            return web.json_response({"error": "from, to and amount are required"}, status=400)
        append_transfer(tx)
        return web.json_response({"ok": True, "transfer": tx})

    app = web.Application()
    app.router.add_get("/", handle_index)
    app.router.add_get("/api/state", handle_state)
    app.router.add_get("/api/trades", handle_trades)
    app.router.add_get("/api/decisions", handle_decisions)
    app.router.add_get("/api/executed-trades", handle_executed)
    app.router.add_get("/api/open-positions", handle_open_positions)
    app.router.add_get("/api/log", handle_log)
    app.router.add_get("/api/deposit/addresses", handle_deposit_addresses)
    app.router.add_get("/api/deposit/wallets", handle_deposit_wallets)
    app.router.add_get("/api/deposit/balances", handle_deposit_balances)
    app.router.add_get("/api/deposit/transfers", handle_deposit_transfers)
    app.router.add_post("/api/deposit/transfers", handle_deposit_transfers)
    try:
        app.router.add_static("/assets", BUILD_DIR / "assets", show_index=False)
    except Exception:
        pass
    return app


def main():
    print(f"Starting dashboard server on :{PORT}")
    app = None
    run_fn = None
    try:
        app = _build_aiohttp_app()
        if app is not None:
            from aiohttp import web as _aio_web

            run_fn = lambda: _aio_web.run_app(app, port=PORT, host="0.0.0.0")
            print("Using aiohttp backend.")
    except Exception as e:
        print(f"Aiohttp backend unavailable: {e}")
        app = None
        run_fn = None

    if app is None:

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # quiet
                return

            def _send_json(self, status_code, payload):
                body = json.dumps(payload).encode("utf-8")
                self.send_response(status_code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(body)

            def _send_html(self, status_code, content: bytes):
                self.send_response(status_code)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(content)))
                self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                self.wfile.write(content)

            def _send_empty(self, status_code):
                self.send_response(status_code)
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "*")
                self.end_headers()

            def do_OPTIONS(self):
                self._send_empty(204)

            def do_GET(self):
                path = self.path.split("?", 1)[0]
                if path in ("/api/decisions", "/api/decisions/"):
                    self._send_json(200, read_decisions())
                    return
                if path == "/api/trades":
                    self._send_json(200, read_trades())
                    return
                if path == "/api/state":
                    self._send_json(200, read_state_impl())
                    return
                if path == "/api/executed-trades":
                    self._send_json(200, read_executed())
                    return
                if path in ("/api/open-positions", "/api/open-positions/"):
                    self._send_json(200, _read_open_positions())
                    return
                if path == "/api/log":
                    self._send_json(200, {"log": read_log()})
                    return
                if path == "/" or path == "/index.html":
                    try:
                        body = DASHBOARD_HTML_PATH.read_bytes()
                        self._send_html(200, body)
                        return
                    except Exception:
                        self._send_empty(404)
                        return
                self._send_empty(404)

        httpd = HTTPServer(("0.0.0.0", PORT), Handler)
        print("Using stdlib fallback backend.")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
        return

    if run_fn:
        run_fn()


if __name__ == "__main__":
    main()
