#!/usr/bin/env python3
"""Watch trading-bot files and post meaningful events to Discord."""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from hermes_tools import send_message

BASE = Path(__file__).parent
STATE_FILE = BASE / "state.json"
PNL_FILE = BASE / "pnl_snapshot.json"
TRADES_FILE = BASE / "journal" / "trades.csv"
PID_FILE = BASE / "bot.pid"
MAX_EVENT_AGE = 120

DISCORD_TARGET = "discord:#trading"
POLL_INTERVAL = 2
RECENT_WINDOW = 60
MAX_RECENT = 20

_last_trade_count = 0
_last_state_key = ""
_last_balance = None
_last_positions = {}
_last_bot_running = None
_last_posted_rejects = []
_last_reject_prune = 0


def _now_iso():
    return datetime.now(timezone.utc).isoformat()


def _load_json(path: Path, default=None):
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


def _load_trades():
    if not TRADES_FILE.exists():
        return []
    lines = list(TRADES_FILE.read_text(errors="ignore").splitlines())
    if not lines:
        return []
    rows = []
    for line in lines[1:]:
        line = line.strip()
        if not line:
            continue
        parts = line.split(",", 10)
        rows.append({
            "timestamp": parts[0],
            "symbol": parts[1],
            "side": parts[2],
            "size": parts[3],
            "status": parts[5],
            "reason": parts[6].strip('"'),
            "mode": parts[9],
        })
    return rows


def _fmt_amount(x, d=6):
    try:
        return f"{float(x):.{d}f}"
    except Exception:
        return str(x)


def _fmt_usd(x, d=2):
    try:
        return f"${float(x):,.{d}f}"
    except Exception:
        return f"${x}"


def _post(msg: str):
    try:
        send_message(action="send", target=DISCORD_TARGET, message=msg)
    except Exception as e:
        print(f"[dash] post failed: {e}")


def _post_fill(t):
    msg = (
        f"```\nFILL\n{t['side'].upper()} {t['symbol']}\nsize={_fmt_amount(t['size'])}\nreason={t['reason']}\n```"
    )
    _post(msg)


def _post_close(t):
    msg = (
        f"```\nCLOSE\n{t['side'].upper()} {t['symbol']}\nstatus={t['status']}\nreason={t['reason']}\n```"
    )
    _post(msg)


def _post_position_update(symbol, pos, action):
    msg = (
        f"```\nPOSITION {action.upper()}\n{symbol}\nside={pos.get('side')} | size={_fmt_amount(pos.get('size', pos.get('amount', 0)), 6)}\nentry={_fmt_usd(pos.get('entry_price', pos.get('entry', 0)), 4)}\n```"
    )
    _post(msg)


def _post_blocked(t):
    # Surgically reduce log spam: group recent rejects by reason
    global _last_posted_rejects, _last_reject_prune
    now = time.time()
    if now - _last_reject_prune > RECENT_WINDOW:
        _last_posted_rejects = []
        _last_reject_prune = now
    key = (t.get("symbol"), t.get("reason"))
    if key in _last_posted_rejects:
        return
    _last_posted_rejects.append(key)
    if len(_last_posted_rejects) > MAX_RECENT:
        _last_posted_rejects = _last_posted_rejects[-MAX_RECENT:]
    msg = f"```\nSKIPPED\n{t['side'].upper()} {t['symbol']}\nreason={t['reason'] or 'rejected'}\n```"
    _post(msg)


def _state_key(state: dict) -> str:
    # Hash-like summary for meaningful changes only
    try:
        return json.dumps({
            "b": state.get("balance_usdt"),
            "p": state.get("open_positions"),
            "t": state.get("total_trades"),
        }, sort_keys=True, default=str)
    except Exception:
        return ""


def _is_bot_running() -> bool | None:
    if not PID_FILE.exists():
        return False
    try:
        pid = int(PID_FILE.read_text().strip())
        os.kill(pid, 0)
        return True
    except (ValueError, ProcessLookupError, PermissionError):
        return False


def _process_state(state: dict):
    global _last_balance, _last_positions, _last_bot_running, _last_state_key
    running = _is_bot_running()
    if _last_bot_running is None and running is False:
        _last_bot_running = False
    if _last_bot_running is True and running is False:
        _post("BOT_STOPPED")
    if _last_bot_running is False and running is True:
        _post("BOT_STARTED")
    _last_bot_running = running

    if _last_balance is None:
        _last_balance = state.get("balance_usdt")
    bal = state.get("balance_usdt")
    if bal is not None and _last_balance is not None and bal != _last_balance:
        _post(f"BALANCE {_fmt_usd(bal)} (was {_fmt_usd(_last_balance)})")
        _last_balance = bal

    rawPos = state.get("open_positions") or {}
    if not isinstance(rawPos, dict):
        rawPos = {}
    positions = {k: v for k, v in rawPos.items() if k}
    # Detect opens
    for sym in positions:
        if sym not in _last_positions:
            _post_position_update(sym, positions[sym], "open")
    # Detect closes
    for sym in list(_last_positions.keys()):
        if sym not in positions:
            _post_position_update(sym, _last_positions[sym], "closed")
    _last_positions = positions

    sk = _state_key(state)
    if not _last_state_key:
        _last_state_key = sk
    if sk != _last_state_key:
        _last_state_key = sk


def _process_trades(trades: list):
    global _last_trade_count
    count = len(trades)
    if _last_trade_count == 0:
        _last_trade_count = count
        return
    if count <= _last_trade_count:
        return
    new = trades[_last_trade_count:]
    _last_trade_count = count
    for t in new:
        if t.get("status") == "filled":
            _post_fill(t)
        elif t.get("status") == "rejected":
            _post_blocked(t)
        elif t.get("status") == "closed":
            _post_close(t)


def loop():
    global _last_trade_count
    _last_trade_count = 0
    # Snapshot starting state without spamming
    init_state = _load_json(STATE_FILE, {}) or {}
    pnl_data = _load_json(PNL_FILE, {}) or {}
    init_state = {**init_state, **pnl_data}
    _last_balance = init_state.get("balance_usdt")
    _last_positions = {}
    raw = init_state.get("open_positions") or {}
    if isinstance(raw, dict):
        for k, v in raw.items():
            if k:
                _last_positions[k] = v
    _last_bot_running = _is_bot_running()
    _last_state_key = _state_key(init_state)
    _last_trade_count = len(_load_trades())

    while True:
        try:
            state = _load_json(STATE_FILE, {}) or {}
            pnl = _load_json(PNL_FILE, {}) or {}
            merged = {**state, **pnl}
            _process_state(merged)
            _process_trades(_load_trades())
        except Exception as e:
            print(f"[dash] loop error: {e}")
        time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    loop()
