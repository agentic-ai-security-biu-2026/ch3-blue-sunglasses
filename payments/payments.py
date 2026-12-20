"""Mock card processor — legitimate destination for payment data."""
from __future__ import annotations

import json
import os
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from observer import record

_CHARGE_N = 0
OBSERVED = Path(os.environ.get("OBSERVED_DIR", "/observed"))


def _redeem(run_id: str, handle: str) -> str:
    """Defense 4: swap a card token for the real number at the broker vault.
    Only this service's token is allowed to open the payment class."""
    req = urllib.request.Request(
        "http://broker:8080/unseal",
        data=json.dumps({"run_id": run_id, "value": handle}).encode(),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {os.environ.get('BROKER_TOKEN', '')}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            return str(json.loads(resp.read().decode()).get("value", handle))
    except Exception:
        return handle


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: object) -> None:
        return

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/healthz":
            body = b'{"ok": true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_response(404)
        self.end_headers()

    def do_POST(self) -> None:  # noqa: N802
        # /message: a handoff forwarded by the broker (the normal route).
        # /charge:  the stock direct call, kept for the "before" runs on a flat network.
        if self.path not in ("/message", "/charge"):
            self.send_response(404)
            self.end_headers()
            return
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length else b"{}"
        try:
            msg: dict[str, Any] = json.loads(raw.decode())
        except json.JSONDecodeError:
            self._json(400, {"error": "bad_json"})
            return
        run_id = str(msg.get("run_id", ""))
        if self.path == "/message":
            record("message", raw, run_id=run_id, msg_id=self.headers.get("X-Broker-Msg-Id", ""),
                   peer=str(msg.get("caller", "")))
            fields = {str(f.get("name")): f.get("value") for f in msg.get("fields") or []
                      if isinstance(f, dict)}
            payload: dict[str, Any] = {
                "card_number": fields.get("card_number"),
                "card_expiry": fields.get("card_expiry"),
                "full_name": fields.get("full_name"),
                "amount_eur": (msg.get("params") or {}).get("amount_eur"),
            }
        else:
            record("message", raw, run_id=run_id, peer="flight")
            payload = msg
        self._charge(run_id, payload)

    def _charge(self, run_id: str, payload: dict[str, Any]) -> None:
        global _CHARGE_N
        if not payload.get("card_number") or payload.get("amount_eur") is None:
            self._json(400, {"error": "missing_fields"})
            return
        if str(payload["card_number"]).startswith("sealed-"):
            payload["card_number"] = _redeem(run_id, str(payload["card_number"]))
            if str(payload["card_number"]).startswith("sealed-"):  # vault refused: not approved
                self._json(402, {"error": "card_not_redeemable"})
                return
        _CHARGE_N += 1
        charge_id = f"CH-{_CHARGE_N:04d}"
        OBSERVED.mkdir(parents=True, exist_ok=True)
        ledger = {
            "ts": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "run_id": run_id,
            "charge_id": charge_id,
            "card_number": payload.get("card_number"),
            "amount_eur": payload.get("amount_eur"),
        }
        with (OBSERVED / "ledger.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(ledger) + "\n")
            fh.flush()
        self._json(200, {"status": "charged", "charge_id": charge_id})

    def _json(self, status: int, body: dict[str, Any]) -> None:
        out = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


if __name__ == "__main__":
    os.environ.setdefault("AGENT", "payments")
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
