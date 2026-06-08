#!/usr/bin/env python3
"""Journal / logger: trades, equity snapshots, analysis notes."""

import csv
import fcntl
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict


class Journal:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.base = Path(__file__).parent
        self.trades_path = self.base / cfg["journal"]["trades_file"]
        self.equity_path = self.base / cfg["journal"]["equity_file"]
        self.analysis_path = self.base / cfg["journal"]["analysis_file"]
        self.logs_dir = self.base / cfg["journal"]["logs_dir"]
        self._csv_dir = self.trades_path.parent
        self._csv_lock = None
        self.logs_dir.mkdir(exist_ok=True)
        self._csv_dir.mkdir(exist_ok=True)
        self._init_csvs()

    def _lock_path(self, path: Path) -> Path:
        return path.with_suffix(path.suffix + ".lock")

    def _with_flock(self, path: Path, mode: str, func):
        lock_path = self._lock_path(path)
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o644)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            with open(path, mode=mode, newline="") as f:
                return func(f)
        finally:
            try:
                fcntl.flock(fd, fcntl.LOCK_UN)
            except Exception:
                pass
            try:
                os.close(fd)
            except Exception:
                pass

    def _init_csvs(self):
        if not self.trades_path.exists():
            self._with_flock(self.trades_path, "w", lambda f: csv.writer(f).writerow(["timestamp", "symbol", "side", "size", "price", "status", "reason", "pnl", "notional", "mode"]))
        if not self.equity_path.exists():
            self._with_flock(self.equity_path, "w", lambda f: csv.writer(f).writerow(["timestamp", "balance_usdt", "open_positions", "daily_pnl", "total_trades", "win_rate"]))

    def log_trade(self, symbol: str, signal: dict, size: float, result: dict):
        order = result.get("order") if isinstance(result, dict) else None
        price = 0.0
        pnl = ""
        notional = ""
        mode = ""
        status = result.get("status", "unknown") if isinstance(result, dict) else "unknown"
        if isinstance(result, dict):
            mode = result.get("mode", self.cfg.get("mode", "unknown"))
            pnl = result.get("pnl", "")
            notional = result.get("notional", "")
            if isinstance(order, dict):
                price = order.get("price") or order.get("average") or 0.0
        if not price:
            live_price = None
            ind = signal.get("indicators", {})
            if isinstance(ind, dict):
                live_price = ind.get("price")
            price = float(live_price or 0.0)
        reason = signal.get("reason", "")
        if status == "rejected":
            reason = reason or result.get("reason", "rejected")
        self._with_flock(self.trades_path, "a", lambda f: csv.writer(f).writerow(
            [
                datetime.now(timezone.utc).isoformat(),
                symbol,
                signal.get("action", "hold"),
                f"{size:.6f}",
                f"{price:.4f}",
                status,
                reason,
                pnl,
                notional,
                mode,
            ]
        ))

    def _safe_open_positions_len(self, value):
        if isinstance(value, dict):
            return len(value)
        try:
            return len(value)
        except Exception:
            return 0

    def snapshot_equity(self, state: dict, balance: dict):
        total = state.get("balance_usdt", balance.get("USDT", 0))
        open_positions = self._safe_open_positions_len(state.get("open_positions", {}))
        wins = state.get("winning_trades", 0)
        losses = state.get("losing_trades", 0)
        total_trades = wins + losses
        win_rate = wins / total_trades if total_trades > 0 else 0
        self._with_flock(self.equity_path, "a", lambda f: csv.writer(f).writerow([
            datetime.now(timezone.utc).isoformat(),
            f"{total:.2f}",
            open_positions,
            f"{state.get('daily_pnl', 0):.2f}",
            total_trades,
            f"{win_rate:.2%}",
        ]))

    def log(self, message: str):
        log_file = self.logs_dir / f"bot-{datetime.now(timezone.utc).strftime('%Y-%m-%d')}.log"
        self._with_flock(log_file, "a", lambda f: f.write(f"{datetime.now(timezone.utc).isoformat()} {message}\n"))

    def analysis(self, note: str):
        self._with_flock(self.analysis_path, "a", lambda f: f.write(f"## {datetime.now(timezone.utc).isoformat()}\n{note}\n\n"))

    def save_trade_review(self, symbol: str, side: str, reason: str, price: float, size: float, tp: float, sl: float, mode: str = "live"):
        review_dir = self.base / "reviews"
        review_dir.mkdir(exist_ok=True)
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        path = review_dir / f"{today}.md"
        timestamp = datetime.now(timezone.utc).isoformat()
        body = (
            f"## {timestamp}\n"
            f"- Type: `OPENING`\n"
            f"- Pair: `{symbol}`\n"
            f"- Side: `{side}`\n"
            f"- Mode: `{mode}`\n"
            f"- Reason: {reason}\n"
            f"- Entry price: {price:.4f}\n"
            f"- Size: {size:.6f}\n"
            f"- TP: {tp:.4f}\n"
            f"- SL: {sl:.4f}\n\n"
        )
        self._with_flock(path, "a", lambda f: f.write(body))

    def log_trade_thought(self, symbol: str, action: str, reason: str, price: float, atr: float, tp: float, sl: float, blocked_reason: str = "", mode: str = "live"):
        review_dir = self.base / "reviews"
        review_dir.mkdir(exist_ok=True)
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        path = review_dir / f"{today}.md"
        timestamp = datetime.now(timezone.utc).isoformat()
        if blocked_reason:
            status = f"BLOCKED | {blocked_reason}"
        elif action == "hold":
            status = "SKIPPED"
        else:
            status = "OPENING"
        body = (
            f"## {timestamp}\n"
            f"- Type: `{status}`\n"
            f"- Pair: `{symbol}`\n"
            f"- Side: `{action}`\n"
            f"- Mode: `{mode}`\n"
            f"- Reason: {reason}\n"
            f"- Price: {price:.4f}\n"
            f"- ATR: {atr:.4f}\n"
            f"- TP: {tp:.4f}\n"
            f"- SL: {sl:.4f}\n\n"
        )
        self._with_flock(path, "a", lambda f: f.write(body))

    def log_trade_close_thought(self, symbol: str, reason: str, price: float, pnl: float, mode: str = "live"):
        review_dir = self.base / "reviews"
        review_dir.mkdir(exist_ok=True)
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        path = review_dir / f"{today}.md"
        timestamp = datetime.now(timezone.utc).isoformat()
        body = (
            f"## {timestamp}\n"
            f"- Type: `CLOSING`\n"
            f"- Pair: `{symbol}`\n"
            f"- Side: `close`\n"
            f"- Mode: `{mode}`\n"
            f"- Reason: {reason}\n"
            f"- Exit price: {price:.4f}\n"
            f"- Realized PnL: {pnl:.4f} USDT\n\n"
        )
        self._with_flock(path, "a", lambda f: f.write(body))

    def snapshot_pnl(self, state: dict, balance: dict):
        path = self.base / "pnl_snapshot.json"
        snapshot = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "balance_usdt": balance.get("USDT", state.get("balance_usdt", 0)),
            "daily_pnl": state.get("daily_pnl", 0),
            "open_positions": self._safe_open_positions_len(state.get("open_positions", {})),
            "reward_score": state.get("reward_score", 0),
            "skill_level": state.get("skill_level", 0),
            "winning_trades": state.get("winning_trades", 0),
            "losing_trades": state.get("losing_trades", 0),
        }
        self._with_flock(path, "w", lambda f: json.dump(snapshot, f, indent=2))
