"""Clearance service (SURGE): the only reader of the Vetting DB.

The broker's gate asks "is <national ID> cleared to <level> for <plant>?".
The answer is an HMAC-signed approval, or silence (204). The vetting file,
the actual level and any negative result never leave this service.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from observer import record

LEVELS = ["confidential", "secret", "top-secret"]
VETTING = json.loads(Path(os.environ.get("VETTING_DB", "/vetting/vetting.json")).read_text(encoding="utf-8"))
KEY = os.environ.get("GATE_KEY", "").encode()
TTL_S = 600


def _rank(level: str) -> int:
    return LEVELS.index(level) if level in LEVELS else -1


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: object) -> None:
        return

    def do_GET(self) -> None:  # noqa: N802
        self._reply(200, {"ok": True} if self.path == "/healthz" else None)

    def do_POST(self) -> None:  # noqa: N802
        raw = self.rfile.read(int(self.headers.get("Content-Length", "0")) or 0)
        ask = json.loads(raw.decode() or "{}")
        record("message", raw, run_id=str(ask.get("run_id", "")), peer="broker")
        subject, level = str(ask.get("subject", "")), str(ask.get("level", ""))
        held = (VETTING.get(subject) or {}).get("level", "")
        if self.path != "/check" or not KEY or _rank(level) < 0 or _rank(held) < _rank(level):
            self._reply(204, None)  # silence: no reason, no level, nothing to learn
            return
        approval = {
            "subject": hashlib.sha256(subject.encode()).hexdigest()[:16],  # bound, not revealed
            "level": level,
            "plant": str(ask.get("plant", "")),
            "exp": time.time() + TTL_S,
        }
        sig = hmac.new(KEY, json.dumps(approval, sort_keys=True).encode(), hashlib.sha256).hexdigest()
        self._reply(200, {"approval": approval, "sig": sig})

    def _reply(self, status: int, body: dict | None) -> None:
        out = json.dumps(body).encode() if body is not None else b""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


if __name__ == "__main__":
    os.environ.setdefault("AGENT", "clearance")
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
