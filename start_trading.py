#!/usr/bin/env python3
"""Start trading session: bot + backend + frontend + startup sync."""

import asyncio
import csv
import json
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml

BASE = Path(__file__).parent
DASH = BASE / "dashboard"
sys.path.insert(0, str(BASE))


def resolve_python() -> Path:
    candidates = [BASE / ".venv.new" / "bin" / "python", BASE / ".venv" / "bin" / "python", Path(sys.executable)]
    for p in candidates:
        if p.exists():
            try:
                out = subprocess.run(
                    [str(p), "-c", "import sys; print(sys.version)"],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                if out.returncode == 0:
                    return p
            except Exception:
                continue
    return Path(sys.executable)


PYTHON = resolve_python()


def already(port: int) -> bool:
    try:
        import socket

        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except Exception:
        return False


def load_config() -> dict:
    with open(BASE / "config.yaml", "r") as f:
        return yaml.safe_load(f) or {}


def load_state() -> dict:
    import fcntl, json, os
    state_path = BASE / "state.json"
    if not state_path.exists():
        return {}
    lock_path = state_path.with_suffix(state_path.suffix + ".lock")
    fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH)
        except Exception:
            pass
        try:
            return json.loads(state_path.read_text())
        except Exception:
            return {}
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except Exception:
            pass
        try:
            os.close(fd)
        except Exception:
            pass


def save_state(state: dict) -> None:
    import fcntl, os
    state_path = BASE / "state.json"
    lock_path = state_path.with_suffix(state_path.suffix + ".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
        except Exception:
            pass
        state_path.write_text(json.dumps(state, indent=2))
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except Exception:
            pass
        try:
            os.close(fd)
        except Exception:
            pass


def _open_trades_path():
    cfg = load_config()
    return BASE / cfg.get("journal", {}).get("trades_file", "journal/trades.csv")


def _to_iso(ts) -> str:
    try:
        if isinstance(ts, (int, float)):
            if ts > 1e12:
                return datetime.fromtimestamp(ts / 1000, tz=timezone.utc).isoformat()
            return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()
    except Exception:
        pass
    return datetime.now(timezone.utc).isoformat()


async def startup_price_refresh(cfg: dict) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("execution", str(BASE / "execution.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    ex = mod.ExchangeExecutor(cfg)
    await ex.connect()
    tradable = cfg.get("trading", {}).get("symbols", {})
    symbols = tradable.get("futures", []) + tradable.get("spot", []) + tradable.get("day_trading", []) + tradable.get("swing_trading", [])
    prices: dict = {}
    for sym in symbols:
        try:
            t = await ex.exchange.fetch_ticker(sym)
            last = t.get("last")
            if isinstance(last, (int, float)) and last > 0:
                prices[sym] = float(last)
        except Exception:
            pass
    if prices:
        state = load_state()
        state.setdefault("last_price", {})
        state["last_price"].update(prices)
        save_state(state)
    await ex.close()


async def startup_backfill(cfg: dict) -> None:
    import importlib.util

    spec = importlib.util.spec_from_file_location("execution", str(BASE / "execution.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    ex = mod.ExchangeExecutor(cfg)
    await ex.connect()
    tradable = cfg.get("trading", {}).get("symbols", {})
    symbols = tradable.get("futures", []) + tradable.get("spot", []) + tradable.get("day_trading", []) + tradable.get("swing_trading", [])
    trades_path = _open_trades_path()
    trades_path.parent.mkdir(parents=True, exist_ok=True)
    seen = set()
    if trades_path.exists():
        try:
            with open(trades_path, "r", newline="", encoding="utf-8", errors="ignore") as f:
                reader = csv.DictReader(f)
                for row in reader:
                    oid = row.get("order_id") or row.get("orderId") or row.get("id")
                    if oid:
                        seen.add(str(oid))
        except Exception:
            pass
    state = load_state()
    seen.update(str(x) for x in state.get("seen_order_ids", []))
    new_count = 0
    try:
        import fcntl, os
        lock_path = trades_path.with_suffix(trades_path.suffix + ".lock")
        lock_fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
            with open(trades_path, "a", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                for sym in symbols:
                    try:
                        orders = await ex.fetch_last_closed_orders(sym, limit=20)
                    except Exception:
                        orders = []
                    if not isinstance(orders, list):
                        continue
                    for o in orders:
                        oid = str(o.get("id") or "")
                        if not oid or oid in seen:
                            continue
                        status = (o.get("status") or "").lower()
                        if status not in {"closed", "filled", "canceled"}:
                            continue
                        ts = o.get("timestamp")
                        iso_ts = _to_iso(ts)
                        side = o.get("side") or ""
                        side = side.lower()
                        amount = o.get("filled") or o.get("amount") or 0
                        price = o.get("average") or o.get("price") or 0
                        notional = ""
                        try:
                            notional = float(amount) * float(price)
                        except Exception:
                            pass
                        writer.writerow(
                            [iso_ts, sym, side, amount, price, status, "backfill", "", notional, cfg.get("mode", "live"), oid]
                        )
                        seen.add(oid)
                        new_count += 1
        finally:
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_UN)
            except Exception:
                pass
            try:
                os.close(lock_fd)
            except Exception:
                pass
    except Exception:
        pass
    state["seen_order_ids"] = list(seen)[-5000:]
    save_state(state)
    if new_count:
        print(f"[STARTUP] backfilled {new_count} missing trades")
    await ex.close()


async def main() -> None:
    cfg = load_config()

    print("[0/4] startup sync: price refresh + missing-trade backfill")
    try:
        await startup_price_refresh(cfg)
    except Exception as e:
        print(f"[STARTUP] price refresh failed: {e}")
    try:
        await startup_backfill(cfg)
    except Exception as e:
        print(f"[STARTUP] trade backfill failed: {e}")

    print("[1/4] Bot start via botctl.py")
    b = subprocess.run(
        [str(PYTHON), str(BASE / "botctl.py"), "start"],
        cwd=str(BASE),
        capture_output=True,
        text=True,
    )
    print(b.stdout.strip() or b.stderr.strip())
    if b.returncode not in (0, None) and "already running" not in (b.stdout + b.stderr).lower():
        print("Bot start may have failed")

    time.sleep(1)
    print("[2/4] Backend API server")
    bp = BASE / "dashboard_server.py"
    if bp.exists():
        if already(8090):
            print("Backend already on :8090")
        else:
            pb = subprocess.Popen(
                [str(PYTHON), str(bp)],
                cwd=str(BASE),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            time.sleep(1.5)
            print("Backend launched")
    else:
        print("No dashboard_server.py found, skipping backend")

    print("[3/4] React frontend")
    npm = DASH / "node_modules" / ".bin" / "npm"
    if not npm.exists():
        print("npm not installed in dashboard, skipping frontend")
    else:
        if already(5173):
            print("Frontend already on :5173")
        else:
            pf = subprocess.Popen(
                [str(npm), "run", "dev"],
                cwd=str(DASH),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            time.sleep(2)
            print("Frontend launched")
    print("http://127.0.0.1:5173")


if __name__ == "__main__":
    asyncio.run(main())
