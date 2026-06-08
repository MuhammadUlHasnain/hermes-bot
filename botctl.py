#!/usr/bin/env python3
"""Bot controller: start/stop/restart/status + trade info."""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml

BASE = Path(__file__).parent
PID_FILE = BASE / "bot.pid"
LOG_DIR = BASE / "logs"
STATE_FILE = BASE / "state.json"
REVIEW_DIR = BASE / "reviews"
CONFIG_PATH = BASE / "config.yaml"


def venv_python():
    candidate = BASE / ".venv" / "bin" / "python"
    return candidate if candidate.exists() else Path(sys.executable)


def rerun_in_venv(extra_args=None):
    python = venv_python()
    args = [str(python), str(BASE / "botctl.py")]
    if extra_args:
        args.extend(extra_args)
    os.execv(str(python), args)


def load_config() -> dict:
    with open(CONFIG_PATH, "r") as f:
        return yaml.safe_load(f) or {}


def tail_journal(count: int = 20) -> str:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    log_path = LOG_DIR / f"bot-{today}.log"
    if not log_path.exists():
        return ""
    lines = log_path.read_text(errors="replace").splitlines()
    tail = lines[-count:] if lines else []
    return " | ".join(line.strip() for line in tail)[:500]


def is_running() -> bool:
    if not PID_FILE.exists():
        return False
    try:
        first = PID_FILE.read_text().splitlines()[0]
        pid = int(first.strip())
        os.kill(pid, 0)
        return True
    except (ValueError, ProcessLookupError, PermissionError):
        return False


def start():
    if is_running():
        print("Bot already running")
        return 0
    cfg = load_config()
    python = BASE / ".venv" / "bin" / "python"
    if not python.exists():
        python = Path(sys.executable)
    proc = subprocess.Popen(
        [str(python), str(BASE / "run.py")],
        cwd=str(BASE),
        env={**os.environ, "PYTHONUNBUFFERED": "1"},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    PID_FILE.write_text(str(proc.pid) + "\n")
    try:
        last_journal = tail_journal()
    except Exception:
        last_journal = ""
    if last_journal:
        PID_FILE.write_text(
            str(proc.pid)
            + "\nlast_journal_tail="
            + last_journal.replace("\n", " | ")
            + "\n"
        )
    print(f"Started pid={proc.pid}")


def stop():
    if not is_running():
        print("Bot not running")
        return 0
    pid = int(PID_FILE.read_text().splitlines()[0].strip())
    try:
        os.kill(pid, signal.SIGINT)
    except ProcessLookupError:
        pass
    deadline = time.time() + 10
    while time.time() < deadline:
        if not is_running():
            PID_FILE.unlink(missing_ok=True)
            print("Stopped")
            return 0
        time.sleep(0.25)
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    PID_FILE.unlink(missing_ok=True)
    print("Force-stopped")


def restart():
    stop()
    start()


def status():
    cfg = load_config()
    print(f"mode={cfg.get('mode', 'unknown')}")
    if is_running():
        print("status=running")
    else:
        print("status=stopped")
    _print_last_seen()


def open_positions():
    if not STATE_FILE.exists():
        print("No state.json")
        return 0
    import fcntl, os

    lock_path = STATE_FILE.with_suffix(STATE_FILE.suffix + ".lock")
    fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_SH)
        except Exception:
            pass
        state = json.loads(STATE_FILE.read_text())
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except Exception:
            pass
        try:
            os.close(fd)
        except Exception:
            pass
    positions = state.get("open_positions", {})
    if not positions:
        print("No open positions")
        return 0
    print(f"open_count={len(positions)}")
    for sym, pos in positions.items():
        print(
            f"- {sym} side={pos.get('side')} size={pos.get('size')} entry={pos.get('entry_price')} "
            f"mode={pos.get('mode')}"
        )


def balance():
    rerun_in_venv(["balance"] + sys.argv[2:])


def journal(count: int = 10):
    cfg = load_config()
    journal_dir = BASE / "journal"
    trades = journal_dir / cfg.get("journal", {}).get("trades_file", "trades.csv")
    if not trades.exists():
        print("No trades file")
        return 0
    lines = trades.read_text().splitlines()
    for line in lines[-count:]:
        print(line)


def logs(lines: int = 80):
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    log_path = LOG_DIR / f"bot-{today}.log"
    if not log_path.exists():
        print("No log for today")
        return 0
    data = log_path.read_text().splitlines()
    for line in data[-lines:]:
        print(line)


def _print_last_seen():
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    log_path = LOG_DIR / f"bot-{today}.log"
    if not log_path.exists():
        print("last_seen=no_log")
        return
    data = log_path.read_text().splitlines()
    if not data:
        print("last_seen=empty_log")
        return
    print(f"last_seen={data[-1][:120]}")


def main():
    parser = argparse.ArgumentParser(description="Trading bot controller")
    sub = parser.add_subparsers(dest="command")

    sub.add_parser("start", help="Start the bot")
    sub.add_parser("stop", help="Stop the bot")
    sub.add_parser("restart", help="Restart the bot")
    sub.add_parser("status", help="Bot status")

    open_parser = sub.add_parser("open", help="List open positions")

    sub.add_parser("balance", help="Show account balance")

    journal_parser = sub.add_parser("journal", help="Show recent trades")
    journal_parser.add_argument("-n", type=int, default=10, help="Number of rows")

    logs_parser = sub.add_parser("logs", help="Tail logs")
    logs_parser.add_argument("-n", type=int, default=80, help="Number of lines")

    args = parser.parse_args()
    if args.command == "start":
        sys.exit(start())
    if args.command == "stop":
        sys.exit(stop())
    if args.command == "restart":
        sys.exit(restart())
    if args.command == "status":
        sys.exit(status())
    if args.command == "open":
        sys.exit(open_positions())
    if args.command == "balance":
        sys.exit(balance())
    if args.command == "journal":
        sys.exit(journal(args.n))
    if args.command == "logs":
        sys.exit(logs(args.n))
    parser.print_help()
    sys.exit(1)


if __name__ == "__main__":
    main()
