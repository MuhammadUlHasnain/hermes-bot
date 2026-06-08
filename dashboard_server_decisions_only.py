#!/usr/bin/env python3
"""Minimal fallback dashboard server: only /api/decisions, using reviews/*.md."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from http.server import HTTPServer, BaseHTTPRequestHandler

HERE = Path(__file__).resolve().parent
REVIEWS_DIR = HERE / "reviews"
MAX_DECISIONS = 500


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
                values[key.strip()] = value.rstrip("`")
            elif line.startswith("- ") and ": " in line:
                key, value = line[2:].split(": ", 1)
                values[key.strip()] = value.strip()
        meta.update(values)
        blocks.append(meta)
    return blocks


def read_decisions() -> list[dict]:
    if not REVIEWS_DIR.exists():
        return []
    review_paths = sorted(REVIEWS_DIR.glob("*.md"), reverse=True)
    blocks: list[dict] = []
    for path in review_paths[:30]:
        try:
            text = path.read_text(errors="ignore")
        except Exception:
            continue
        blocks.extend(_parse_review_blocks(text))
    out: list[dict] = []
    for block in blocks:
        raw_type = (block.get("Type") or "").upper()
        split = raw_type.split(" | ", 1)
        kind = split[0].strip()
        blocked_reason = split[1].strip() if len(split) > 1 else ""
        if kind == "OPENING":
            status = "opening"
        elif kind == "BLOCKED":
            status = "blocked"
        elif kind == "CLOSING":
            status = "closing"
        elif kind == "SKIPPED":
            status = "skipped"
        else:
            status = kind.lower()
        mode = (block.get("Mode") or "").lower()
        pair = block.get("Pair", "")
        if mode == "spot":
            trade_type = "Spot"
        elif mode == "futures" or pair.endswith(":USDT") or pair.endswith(":USD") or "/" not in pair:
            trade_type = "Futures"
        else:
            trade_type = mode.capitalize()
        out.append(
            {
                "timestamp": block.get("timestamp", ""),
                "symbol": pair,
                "side": block.get("Side", ""),
                "mode": mode,
                "type": trade_type,
                "status": status,
                "reason": blocked_reason or block.get("Reason", ""),
                "price": (block.get("Price") or block.get("Entry price") or ""),
                "size": (block.get("Size") or ""),
                "tp": (block.get("TP") or ""),
                "sl": (block.get("SL") or ""),
                "pnl": (block.get("Realized PnL") or ""),
            }
        )
    return out[-MAX_DECISIONS:]


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # silence default logging noise
        return

    def do_GET(self):
        if self.path in ("/api/decisions", "/api/decisions/"):
            body = json.dumps(read_decisions()).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()


def main():
    port = 8091
    httpd = HTTPServer(("0.0.0.0", port), Handler)
    print(f"fallback dashboard on :{port}, /api/decisions")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
