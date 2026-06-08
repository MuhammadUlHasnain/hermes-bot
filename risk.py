#!/usr/bin/env python3
"""Risk manager: sizing, exposure limits, circuit breakers."""

from typing import Dict
import json, os, fcntl
from pathlib import Path


class RiskManager:
    def __init__(self, cfg: dict, state: dict):
        self.cfg = cfg
        self.state = state
        self.base = Path(__file__).parent

    def blocked(self, state: dict, symbol: str) -> bool:
        # Global: daily loss circuit breaker blocks new trades
        daily_loss = state.get("daily_pnl", 0)
        max_daily_loss = self.cfg["risk"]["max_daily_loss_pct"] * state.get("session_start_balance", 1)
        if daily_loss <= -max_daily_loss:
            return True

        # Global: total exposure cap blocks new trades
        open_positions = state.get("open_positions", {})
        total_exposure = sum(
            float((p.get("size") or 0)) * float(p.get("entry_price", 0) or 0)
            for p in open_positions.values()
        )
        balance = state.get("balance_usdt", 0)
        max_exposure = self.cfg["risk"]["max_total_exposure_pct"] * balance

        if total_exposure >= max_exposure:
            return True

        return False

    def size_position(self, symbol: str, balance: dict, signal: dict, current_price: float | None = None) -> float:
        """
        Dollar-notional sizing for Bybit USDT pairs.
        This uses current_price to convert target USD notional into coins.
        """
        usdt = float(balance.get("USDT", 0.0))
        min_notional = 10.0
        max_notional = min(1000.0, usdt * 0.05)
        target_notional = max(min_notional, min(max_notional, usdt * 0.01))
        if target_notional <= 0:
            return 0.0
        ind = signal.get("indicators", {})
        current_price = current_price or ind.get("price") if isinstance(ind, dict) else current_price
        if not current_price or float(current_price) <= 0:
            return 0.0
        price = float(current_price)
        size = target_notional / price
        min_size = min_notional / price
        size = max(size, min_size)
        # Enforce exchange minimum amount precision for known symbols to avoid order rejections.
        # Scope fix to the exact known failure path.
        if str(symbol) == "BTC/USDT:USDT":
            min_amount = 0.001
            if size < min_amount:
                size = min_amount
        return max(size, 0.0)

    def _state_lock(self, exclusive=True):
        state_path = self.base / "state.json"
        lock_path = state_path.with_suffix(state_path.suffix + ".lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o644)
        try:
            if exclusive:
                fcntl.flock(fd, fcntl.LOCK_EX)
            else:
                fcntl.flock(fd, fcntl.LOCK_SH)
        except Exception:
            pass
        return fd

    @staticmethod
    def _release_lock(fd):
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except Exception:
            pass
        try:
            os.close(fd)
        except Exception:
            pass

    def record_trade_pnl(self, symbol: str, pnl: float, notional: float):
        state_path = self.base / "state.json"
        if not state_path.exists():
            return
        fd = self._state_lock(exclusive=True)
        try:
            with state_path.open("r") as f:
                state = json.load(f)
            state["daily_pnl"] = state.get("daily_pnl", 0) + pnl
            if pnl > 0:
                state["winning_trades"] = state.get("winning_trades", 0) + 1
            else:
                state["losing_trades"] = state.get("losing_trades", 0) + 1
            positions = state.get("open_positions", {})
            positions[symbol] = {"notional": notional, "pnl": pnl}
            state["open_positions"] = positions
            with state_path.open("w") as f:
                json.dump(state, f, indent=2)
        finally:
            self._release_lock(fd)

    def close_position(self, symbol: str):
        state_path = self.base / "state.json"
        if not state_path.exists():
            return
        fd = self._state_lock(exclusive=True)
        try:
            with state_path.open("r") as f:
                state = json.load(f)
            positions = state.get("open_positions", {})
            if symbol in positions:
                del positions[symbol]
                state["open_positions"] = positions
            with state_path.open("w") as f:
                json.dump(state, f, indent=2)
        finally:
            self._release_lock(fd)
