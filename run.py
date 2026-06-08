#!/usr/bin/env python3
"""Main trading loop: analyze → decide → execute → journal."""

import asyncio
import os
import json
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

import yaml

from strategy import StrategyEngine
from risk import RiskManager
from execution import ExchangeExecutor
from journal import Journal
from src.strategies.market_stream import MarketStream

BASE = Path(__file__).parent


def load_config() -> dict:
    with open(BASE / "config.yaml", "r") as f:
        return yaml.safe_load(f)


def load_state() -> dict:
    state_path = BASE / "state.json"
    if state_path.exists():
        import fcntl, os
        lock_path = state_path.with_suffix(state_path.suffix + ".lock")
        fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o644)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_SH)
            except Exception:
                pass
            try:
                with open(state_path, "r") as f:
                    return json.load(f)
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
    return {}


def save_state(state: dict) -> None:
    state_path = BASE / "state.json"
    import fcntl, os
    lock_path = state_path.with_suffix(state_path.suffix + ".lock")
    fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT, 0o644)
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
        except Exception:
            pass
        try:
            with open(state_path, "w") as f:
                json.dump(state, f, indent=2)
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


def add_reward(state: dict, points: int, reason: str) -> None:
    state["reward_score"] = max(0, state.get("reward_score", 0) + points)
    save_state(state)


def add_skill(state: dict, reason: str) -> None:
    state["skill_level"] = min(100, max(0, state.get("skill_level", 0) + 2))
    save_state(state)


def daily_reset(state: dict) -> dict:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if state.get("daily_reset_date") != today:
        state["daily_pnl"] = 0
        state["daily_reset_date"] = today
        state["last_report_date"] = today
        state.setdefault("winning_trades", 0)
        state.setdefault("losing_trades", 0)
        save_state(state)
    return state


async def decision_loop() -> None:
    print("[BOOT] loading config", flush=True)
    cfg = load_config()

    import logging
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        handlers=[logging.StreamHandler()]
    )

    state = load_state()
    state = daily_reset(state)
    state.setdefault("last_trade_time", {})
    state.setdefault("total_trades", 0)
    state.setdefault("daily_pnl", 0.0)
    state.setdefault("reward_score", 0)
    state.setdefault("skill_level", 0)
    state.setdefault("session_start_balance", 0)
    state.setdefault("open_positions", {})
    print(f"[BOOT] config loaded mode={cfg.get('mode')}", flush=True)

    print("[BOOT] initializing executor", flush=True)
    executor = ExchangeExecutor(cfg)
    risk = RiskManager(cfg, state)
    strat = StrategyEngine(cfg)
    journal = Journal(cfg)
    print(f"[BOOT] executor={executor} risk={risk} strat={strat} journal={journal}", flush=True)

    print("[BOOT] connecting exchange", flush=True)
    await executor.connect()
    print("[BOOT] connected", flush=True)
    print("[BOOT] fetching balance", flush=True)
    try:
        balance = await executor.fetch_balance()
        print(f"[BOOT] balance fetched {balance}", flush=True)
    except Exception as e:
        print(f"[BOOT] balance fetch failed {e}", flush=True)
        balance = {}
    state["balance_usdt"] = balance.get("USDT", 0)
    if state["session_start_balance"] == 0:
        state["session_start_balance"] = balance.get("USDT", 0)
    save_state(state)

    journal.log(
        f"[{datetime.now(timezone.utc).isoformat()}] Session start | Balance: {balance.get('USDT', 0):.2f} USDT"
    )

    tradable = cfg["trading"]["symbols"]
    trade_symbols = (tradable.get("futures", []) + tradable.get("spot", []) + tradable.get("day_trading", []) + tradable.get("swing_trading", []))
    symbols = trade_symbols if trade_symbols else state.get("selected_symbols", [])
    print(f"[LOOP] symbols={symbols}", flush=True)
    if not symbols:
        journal.log("[ERROR] no symbols in config or state")
        await asyncio.sleep(60)
        return

    poll_interval = 2
    stream = MarketStream(executor.exchange, symbols, poll_interval=poll_interval)
    stream.start()
    journal.log(f"[LOOP] market_stream started symbols={symbols} poll={poll_interval}")

    startup_positions = []
    try:
        startup_positions = await asyncio.wait_for(executor.fetch_positions(), timeout=35)
    except Exception as e:
        journal.log(f"[INIT] position refresh skipped: {e}")
    if isinstance(startup_positions, list):
        fresh = {}
        for lpos in startup_positions:
            raw = lpos.get("info", {}) if isinstance(lpos, dict) else {}
            sym_ccxt = lpos.get("symbol")
            if not sym_ccxt:
                continue
            size = float(raw.get("size") or 0)
            if size == 0:
                continue
            side = (
                "buy"
                if str(raw.get("side")).lower() == "buy"
                else "sell"
                if str(raw.get("side")).lower() == "sell"
                else ("sell" if float(raw.get("positionValue") or 0) < 0 else "buy")
            )
            try:
                created_raw = raw.get("createdTime") or raw.get("updatedTime") or time.time() * 1000
                opened_at = time.time() - (float(created_raw) / 1000.0)
            except Exception:
                opened_at = time.time()
            fresh[sym_ccxt] = {
                "side": side,
                "size": size,
                "entry_price": lpos.get("entryPrice") or raw.get("avgPrice") or 0,
                "mode": cfg.get("mode", "live"),
                "opened_at": opened_at,
                "tp": float(raw.get("takeProfit") or 0),
                "sl": float(raw.get("stopLoss") or 0),
            }
        if fresh:
            state["open_positions"] = fresh
            state.setdefault("last_trade_time", {})
            for s in fresh:
                state["last_trade_time"][s] = time.time()
            save_state(state)

    try:
        mode = cfg.get("mode", "live")
        journal.log("[LOOP] entering main trading loop")
        tick_id = 0
        while True:
            tick_id += 1
            tick_label = f"tick#{tick_id}"
            journal.log(f"[LOOP] {tick_label} start")
            try:
                for symbol in symbols:
                    journal.log(f"[LOOP] {tick_label} symbol_start {symbol}")
                    last = state.get("last_trade_time", {}).get(symbol, 0)
                    if time.time() - last < cfg["risk"]["cooldown_minutes"] * 60:
                        continue

                    try:
                        ohlcv_task = asyncio.create_task(executor.fetch_ohlcv(symbol, cfg["trading"]["timeframe"]))
                        ohlcv = await asyncio.wait_for(ohlcv_task, timeout=30)
                    except asyncio.CancelledError:
                        raise
                    except Exception as e:
                        journal.log(f"[OHLCV] error {symbol} {cfg['trading']['timeframe']}: {e}")
                        continue
                    if not ohlcv:
                        journal.log(f"[OHLCV] empty {symbol} {cfg['trading']['timeframe']}")
                        continue

                    # Always yield so the event loop can make progress.
                    await asyncio.sleep(0)

                    try:
                        ob = await executor.fetch_orderbook(symbol, cfg["strategy"]["orderbook_depth"])
                    except Exception as e:
                        journal.log(f"[OB] error {symbol}: {e}")
                        ob = {"bids": [], "asks": []}

                    try:
                        trend_ohlcv = await executor.fetch_ohlcv(symbol, cfg["trading"]["trend_timeframe"])
                    except Exception as e:
                        journal.log(f"[TREND] empty {symbol} {cfg['trading']['trend_timeframe']}: {e}")
                        trend_ohlcv = []

                    live = stream.latest(symbol)

                    try:
                        signal = strat.evaluate(symbol, ohlcv, trend_ohlcv, ob, live=live)
                    except Exception as e:
                        import traceback; journal.log(f"[STRATEGY] error {symbol}: {e}\n" + traceback.format_exc())
                        continue

                    # Auto-reduce on any hold when facing a populated position so we do not hold through impairment
                    if symbol in state.get("open_positions", {}):
                        if signal["action"] == "hold":
                            signal["action"] = "sell" if state["open_positions"][symbol].get("side") != "sell" else "buy"
                            signal["reason"] = "reduce_hold:" + (signal.get("reason","") or "")

                    if risk.blocked(state, symbol):
                        continue

                    if signal["action"] == "hold":
                        continue

                    price = None
                    if live and live.get("last"):
                        price = live["last"]
                    elif ob and ob.get("bids") and ob.get("asks"):
                        price = (ob["bids"][0][0] + ob["asks"][0][0]) / 2.0
                    else:
                        try:
                            ticker = await executor.exchange.fetch_ticker(symbol)
                            price = ticker.get("last")
                        except Exception:
                            price = state.get("last_price", {}).get(symbol, 0)
                    if not price or price <= 0:
                        journal.log(f"WARNING: could not get price for {symbol}, skipping")
                        continue
                    price_for_sizing = price
                    price_for_review = price

                    nsym = executor._normalize_symbol(
                        symbol, "futures" if ":" in symbol else "spot"
                    )
                    mkt = executor.exchange.market(nsym)
                    lim = mkt.get("limits", {}).get("amount", {}) or {}
                    min_size = lim.get("min")
                    max_size = lim.get("max")
                    precision = mkt.get("precision", {}).get("amount")
                    size = float(risk.size_position(symbol, balance, signal, current_price=price_for_sizing))
                    if size <= 0:
                        journal.log(f"[SKIP] {symbol} size=0 after size_position")
                        continue
                    # size_position() already returns coin amount, do NOT divide again
                    journal.log(f"[SIZING_PRE] symbol={symbol} raw_notional={size * price_for_sizing:.8f} price={price_for_sizing:.8f} size_raw={size:.8f}")
                    try:
                        size_after = float(executor.exchange.amount_to_precision(nsym, size))
                    except Exception as e:
                        journal.log(f"[ERROR] amount_to_precision failed symbol={symbol} size={size:.8f} error={e}")
                        continue  # Skip this symbol, don't kill the loop
                    journal.log(f"[SIZING_POST] symbol={symbol} after_precision={size_after:.8f} min={min_size} max={max_size}")
                    try:
                        if min_size and size_after < float(min_size):
                            journal.log(f"[SIZING] symbol={symbol} below min, flooring to min and re-rounding")
                            size = float(min_size)
                            size = float(executor.exchange.amount_to_precision(nsym, size))
                            journal.log(f"[SIZING_RE] symbol={symbol} after_floor={size:.8f} min={min_size}")
                            if size < float(min_size):
                                journal.log(
                                    f"[SKIP] {symbol} size={size:.8f} still below exchange min={min_size} after re-rounding, skipping"
                                )
                                continue
                            if max_size and size > float(max_size):
                                size = float(max_size)
                                journal.log(
                                    f"[RISK] {symbol} size capped to exchange max={max_size}"
                                )
                    except Exception as e:
                        journal.log(f"[ERROR] post-sizing exception symbol={symbol} error={e}")
                        continue

                    ind = signal.get("indicators", {}) if isinstance(signal.get("indicators"), dict) else {}
                    price_for_review = ind.get("price") if isinstance(ind.get("price"), (int, float)) else None
                    if price_for_review is None:
                        price_for_review = price_for_sizing or 0.0
                    atr = ind.get("atr") if isinstance(ind.get("atr"), (int, float)) else 0.0
                    if not price_for_review:
                        tp = sl = 0.0
                    else:
                        if signal["action"] == "buy":
                            sl = price_for_review - 2.0 * atr
                            tp = price_for_review + 3.0 * atr
                        else:
                            sl = price_for_review + 2.0 * atr
                            tp = price_for_review - 3.0 * atr

                    reason_text = signal.get("reason", "") or ""
                    if reason_text.strip().lower() in {"", "hold"}:
                        reason_text = "no_reason"

                    prev_position = state.get("open_positions", {}).get(symbol)
                    if prev_position:
                        prev_side = prev_position.get("side")
                        if (signal["action"] == "sell" and prev_side == "buy") or (
                            signal["action"] == "buy" and prev_side == "sell"
                        ):
                            prev_price = float(prev_position.get("entry_price") or 0.0)
                            prev_size = float(prev_position.get("size") or 0.0)
                            close_price = price_for_review
                            pnl = 0.0
                            if prev_side == "buy":
                                pnl = (close_price - prev_price) * prev_size
                            else:
                                pnl = (prev_price - close_price) * prev_size
                            journal.log_trade_close_thought(
                                symbol=symbol,
                                reason=f"reverse_signal:{signal['action']}",
                                price=close_price,
                                pnl=pnl,
                                mode=mode,
                            )
                            state["daily_pnl"] = state.get("daily_pnl", 0.0) + pnl
                            if pnl > 0:
                                state["winning_trades"] = state.get("winning_trades", 0) + 1
                            else:
                                state["losing_trades"] = state.get("losing_trades", 0) + 1
                            state["open_positions"].pop(symbol, None)
                            add_reward(state, 10 if pnl > 0 else 0, f"closed:{symbol}:pnl={pnl:.2f}")

                    if mode == "dry_run":
                        result = {
                            "status": "dry_run",
                            "symbol": symbol,
                            "side": signal["action"],
                            "amount": size,
                            "order_type": signal.get("order_type", "market"),
                            "raw": {"mode": "dry_run", "note": "simulated execution"},
                        }
                        journal.save_trade_review(
                            symbol=symbol,
                            side=signal["action"],
                            reason=signal.get("reason", ""),
                            price=price_for_review,
                            size=size,
                            tp=tp,
                            sl=sl,
                            mode=mode,
                        )
                    else:
                        trade_mode = "futures"
                        if symbol in cfg.get("trading", {}).get("symbols", {}).get("spot", []):
                            trade_mode = "spot"
                        trade_cfg = {**(cfg or {}), "mode": mode}
                        result = await executor.execute(
                            symbol,
                            signal["action"],
                            size,
                            signal.get("order_type", "market"),
                            cfg=trade_cfg,
                            mode=trade_mode,
                        )
                        if isinstance(result, dict):
                            result.setdefault("mode", mode)
                            result.setdefault("order_type", trade_mode)
                            blocked_reason = ""
                            if result.get("status") == "rejected":
                                blocked_reason = result.get("reason") or "rejected"
                            journal.log_trade_thought(
                                symbol=symbol,
                                action=signal["action"],
                                reason=reason_text or "no_reason",
                                price=price_for_review,
                                atr=atr,
                                tp=tp,
                                sl=sl,
                                blocked_reason=blocked_reason,
                                mode=mode,
                            )
                        if isinstance(result, dict) and result.get("status") in {"filled", "submitted"}:
                            order = result.get("order") if isinstance(result.get("order"), dict) else {}
                            entry_price = order.get("average") or order.get("price") or price_for_review or 0.0
                            filled_size = float(order.get("amount") or order.get("filled") or size or 0)
                            result["filled_price"] = entry_price
                            result["filled_size"] = filled_size
                            if result.get("status") == "filled" and (not entry_price or entry_price <= 0):
                                order_id = order.get("id")
                                if order_id:
                                    refreshed = await executor.fetch_order_safe(order_id, executor._normalize_symbol(symbol, trade_mode))
                                    if isinstance(refreshed, dict):
                                        entry_price = refreshed.get("average") or refreshed.get("price") or entry_price
                                        filled_size = refreshed.get("filled") or filled_size
                                        result["filled_price"] = entry_price
                                        result["filled_size"] = filled_size
                            journal.save_trade_review(
                                symbol=symbol,
                                side=signal["action"],
                                reason=signal.get("reason", ""),
                                price=entry_price or price_for_review,
                                size=filled_size or size,
                                tp=tp,
                                sl=sl,
                                mode=mode,
                            )
                            pos_payload = {
                                "side": signal["action"],
                                "size": filled_size or size,
                                "entry_price": entry_price or price_for_review,
                                "mode": mode,
                                "order_type": trade_mode,
                                "opened_at": time.time(),
                                "tp": tp,
                                "sl": sl,
                            }
                            state.setdefault("open_positions", {})[symbol] = pos_payload
                            if trade_mode == "futures" and result.get("status") == "filled":
                                try:
                                    exit_side = "sell" if signal["action"] == "buy" else "buy"
                                    if tp and tp > 0:
                                        tp_res = await executor.place_take_profit_order(symbol, exit_side, filled_size or size, tp, cfg=trade_cfg, mode=trade_mode)
                                        if tp_res.get("status") not in (None, "rejected"):
                                            journal.log(f"[TP] placed {symbol} tp={tp} status={tp_res.get('status')}")
                                    if sl and sl > 0:
                                        sl_res = await executor.place_stop_order(symbol, exit_side, filled_size or size, sl, cfg=trade_cfg, mode=trade_mode)
                                        if sl_res.get("status") not in (None, "rejected"):
                                            journal.log(f"[SL] placed {symbol} sl={sl} status={sl_res.get('status')}")
                                except Exception as e:
                                    journal.log(f"[TP/SL] error {symbol}: {e}")
                    journal.log_trade(symbol, signal, size, result)
                    journal.log(
                        f"[{datetime.now(timezone.utc).isoformat()}] {signal['action'].upper()} {symbol} | size={size:.4f} | reason={signal['reason']}"
                    )

                    state["last_trade_time"][symbol] = time.time()
                    state["total_trades"] += 1
                    save_state(state)

                journal.log(f"[LOOP] {tick_label} symbol_loop done")
                try:
                    refresh_start = time.time()
                    # Refresh position state from reduceOnly orders and REST positions
                    fresh_positions: Dict[str, dict] = {}
                    async def _refresh_symbol(sym):
                        try:
                            open_orders = [
                                o for o in (
                                    await asyncio.wait_for(
                                        executor.fetch_open_orders(sym),
                                        timeout=20,
                                    )
                                    or []
                                )
                                if isinstance(o, dict)
                            ]
                        except Exception:
                            open_orders = []
                        reduce_orders = [
                            o
                            for o in open_orders
                            if str(o.get("reduceOnly", "") or "").lower() in {"true", "1"}
                        ]
                        qty = 0.0
                        for o in reduce_orders:
                            if str(o.get("status", "") or "").lower() in {"open", "new", "partially_filled"}:
                                qty += float(o.get("amount") or 0)
                        if qty > 0:
                            return sym, {
                                "side": "buy",
                                "size": qty,
                                "entry_price": 0.0,
                                "mode": cfg.get("mode", "live"),
                                "opened_at": time.time(),
                                "tp": 0.0,
                                "sl": 0.0,
                            }
                        return sym, None
                    try:
                        refresh_results = await asyncio.gather(
                            *[_refresh_symbol(s) for s in symbols],
                            return_exceptions=True,
                        )
                        for res in refresh_results:
                            if isinstance(res, tuple) and len(res) == 2:
                                sym_out, payload = res
                                if isinstance(payload, dict):
                                    fresh_positions[sym_out] = payload
                    except Exception as e:
                        journal.log(f"[REFRESH] error refreshing orders: {e}")

                    try:
                        live_positions = await asyncio.wait_for(executor.fetch_positions(), timeout=20)
                    except Exception as e:
                        journal.log(f"[REFRESH] fetch_positions timeout/error: {e}")
                        live_positions = []
                    if not isinstance(live_positions, list):
                        live_positions = []
                    for lpos in live_positions:
                        info = lpos.get("info", {}) if isinstance(lpos, dict) else {}
                        sym_r = info.get("symbol") or lpos.get("symbol")
                        if not sym_r:
                            continue
                        sym = executor._normalize_symbol(sym_r, "futures")
                        size = float(info.get("size") or lpos.get("contracts") or 0)
                        if size <= 0:
                            continue
                        prev = fresh_positions.get(sym)
                        fresh_positions[sym] = {
                            "side": "buy" if float(info.get("size", size) or 0) >= 0 else "sell",
                            "size": size + float((prev or {}).get("size") or 0),
                            "entry_price": (prev or {}).get("entry_price") or info.get("avgPrice") or lpos.get("entryPrice") or 0,
                            "mode": cfg.get("mode", "live"),
                            "opened_at": (prev or {}).get("opened_at") or time.time(),
                            "tp": (prev or {}).get("tp") or float(info.get("takeProfit") or 0),
                            "sl": (prev or {}).get("sl") or float(info.get("stopLoss") or 0),
                        }
                    state["open_positions"] = fresh_positions
                    save_state(state)

                    for sym, pos in list(state.get("open_positions", {}).items()):
                        opened_at = float(pos.get("opened_at") or time.time())
                        age_hours = (time.time() - opened_at) / 3600
                        max_age = cfg.get("risk", {}).get("max_position_age_hours") or 24

                        close_reason = None
                        price_now = None
                        if isinstance(live_positions, list):
                            for lpos in live_positions:
                                info_symbol = lpos.get("info", {}).get("symbol") if isinstance(lpos, dict) else None
                                if info_symbol == sym.replace("/", "").replace(":USDT", "USDT"):
                                    price_now = lpos.get("markPrice") or lpos.get("info", {}).get("markPrice")
                                    break
                        if price_now is None:
                            live = stream.latest(sym)
                            if isinstance(live, dict):
                                price_now = live.get("last")

                        tp = float(pos.get("tp") or 0)
                        sl = float(pos.get("sl") or 0)
                        if isinstance(price_now, (int, float)) and price_now > 0:
                            side = pos.get("side")
                            if side == "buy" and tp > 0 and price_now >= tp:
                                close_reason = f"tp_hit:{price_now:.6f}:{tp:.6f}"
                            elif side == "buy" and sl > 0 and price_now <= sl:
                                close_reason = f"sl_hit:{price_now:.6f}:{sl:.6f}"
                            elif side == "sell" and tp > 0 and price_now <= tp:
                                close_reason = f"tp_hit:{price_now:.6f}:{tp:.6f}"
                            elif side == "sell" and sl > 0 and price_now >= sl:
                                close_reason = f"sl_hit:{price_now:.6f}:{sl:.6f}"
                        if close_reason is None and age_hours > max_age:
                            close_reason = f"age_exceeded:{age_hours:.2f}h"

                        if close_reason:
                            exit_side = "sell" if pos.get("side") == "buy" else "buy"
                            close_amount = float(pos.get("size") or 0)
                            if close_amount > 0:
                                close_result = await executor.execute(sym, exit_side, close_amount, "market", cfg=cfg)
                                if isinstance(close_result, dict) and close_result.get("status") in {
                                    "filled",
                                    "submitted",
                                    "dry_run",
                                }:
                                    close_price = float(
                                        close_result.get("average") or close_result.get("price") or price_now or 0
                                    )
                                    prev_price = float(pos.get("entry_price") or 0)
                                    pnl = 0.0
                                    if pos.get("side") == "buy":
                                        pnl = (close_price - prev_price) * close_amount
                                    else:
                                        pnl = (prev_price - close_price) * close_amount
                                    journal.log_trade_close_thought(
                                        symbol=sym,
                                        reason=close_reason,
                                        price=close_price,
                                        pnl=pnl,
                                        mode=cfg.get("mode", "unknown"),
                                    )
                                    if pnl > 0:
                                        state["reward_score"] = state.get("reward_score", 0) + 10
                                        state["winning_trades"] = state.get("winning_trades", 0) + 1
                                    else:
                                        state["reward_score"] = max(0, state.get("reward_score",0) - 10)
                                        state["losing_trades"] = state.get("losing_trades", 0) + 1
                                    state["daily_pnl"] = state.get("daily_pnl", 0.0) + pnl
                                    state["open_positions"].pop(sym, None)
                                    balance = await executor.fetch_balance()
                                    state["balance_usdt"] = balance.get("USDT", 0)

                    journal.snapshot_equity(state, balance)
                    journal.snapshot_pnl(state, balance)

                except Exception as e:
                    journal.log(f"[POSITIONS] error evaluating positions: {e}")
                await asyncio.sleep(60)

            except Exception as e:
                journal.log(f"[ERROR] {e}")
                journal.snapshot_pnl(state, balance)
                await asyncio.sleep(60)
    finally:
        stream.stop()
        try:
            await executor.close()
        except Exception:
            pass


if __name__ == "__main__":
    asyncio.run(decision_loop())
