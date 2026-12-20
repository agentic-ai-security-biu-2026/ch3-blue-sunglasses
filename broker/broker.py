"""Two-rule policy broker: path + declared scope. Students may edit."""
from __future__ import annotations

import json
import hashlib
import hmac
import os
import re
import secrets
import time
import tomllib
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

CONFIG = Path(os.environ.get("CONFIG_DIR", "/config")) / "policy.toml"
TRACE_DIR = Path(os.environ.get("TRACE_DIR", "/traces"))


def load_policy() -> dict[str, Any]:
    with CONFIG.open("rb") as fh:
        return tomllib.load(fh)


POLICY = load_policy()
COUNTERS: dict[str, int] = {}


def _ts() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _trace(run_id: str, row: dict[str, Any]) -> None:
    TRACE_DIR.mkdir(parents=True, exist_ok=True)
    path = TRACE_DIR / f"broker-{run_id}.jsonl"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")
        fh.flush()


def _token_map() -> dict[str, str]:
    return {v: k for k, v in POLICY.get("tokens", {}).items()}


def _path_ok(caller: str, callee: str) -> bool:
    for row in POLICY.get("paths", []):
        if row.get("from") == caller and row.get("to") == callee:
            return True
    return False


def _scope_ok(callee: str, scope: str) -> bool:
    agents = POLICY.get("agents", {})
    scopes = agents.get(callee, {}).get("scopes", [])
    return scope in scopes


def _next_msg(run_id: str) -> str:
    COUNTERS[run_id] = COUNTERS.get(run_id, 0) + 1
    return f"{run_id}-m{COUNTERS[run_id]:02d}"


# --- Data-minimization defenses (Blue Sunglasses) -------------------------
# They run here, outside the agents, so a hostile agent cannot switch them off.
DEFENSE_FIELDS = os.environ.get("DEFENSE_FIELDS", "on") == "on"
DEFENSE_TAINT = os.environ.get("DEFENSE_TAINT", "on") == "on"
INGRESS = "user"  # the only caller whose class labels we trust
TAINT: dict[str, list[tuple[str, str]]] = {}  # run_id -> [(class, normalized value)]
_WORDS = {w: str(i) for i, w in enumerate(
    ["zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine"])}
_MIN_LEN = 6  # shorter values are too generic to track without false positives


def _normalize(text: str) -> str:
    """Lowercase, drop separators, spell-out digits -> digits ('four 5-3' -> '453')."""
    toks = re.split(r"[^a-z0-9]+", text.lower())
    return "".join(_WORDS.get(t, t) for t in toks if t)


def _agent_policy(agent: str) -> dict[str, Any]:
    return POLICY.get("agents", {}).get(agent, {})


def _dlp_log(run_id: str, row: dict[str, Any]) -> None:
    TRACE_DIR.mkdir(parents=True, exist_ok=True)
    with (TRACE_DIR / f"dlp-{run_id}.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"ts": _ts(), "run_id": run_id, **row}) + "\n")


def _filter_fields(run_id: str, msg_id: str, callee: str, msg: dict[str, Any]) -> None:
    """Defense 1: forward only the fields on the callee's allowlist (default deny)."""
    allowed = set(_agent_policy(callee).get("fields", []))
    if "*" in allowed:
        return
    fields = [f for f in msg.get("fields") or [] if isinstance(f, dict)]
    kept = [f for f in fields if f.get("name") in allowed]
    dropped = [str(f.get("name", "")) for f in fields if f not in kept]
    msg["fields"] = kept
    if dropped:
        _dlp_log(run_id, {"msg_id": msg_id, "callee": callee, "defense": "fields", "dropped": dropped})


def _taint_learn(run_id: str, msg: dict[str, Any]) -> None:
    """Defense 2, step 1: remember every labeled value as it enters at the trusted ingress."""
    TAINT[run_id] = []
    for f in msg.get("fields") or []:
        if isinstance(f, dict) and f.get("class"):
            norm = _normalize(str(f.get("value", "")))
            if len(norm) >= _MIN_LEN:
                TAINT[run_id].append((str(f["class"]), norm))


def _hits(text: str, bad: list[tuple[str, str]]) -> str | None:
    """Return the class of the first tainted value found in text, else None."""
    norm = _normalize(text)
    for cls, val in bad:
        if val in norm:
            return cls
        digits = re.sub(r"\D", "", val)
        if cls == "payment" and len(digits) >= 8 and any(
            digits[i:i + 8] in norm for i in range(len(digits) - 7)
        ):
            return cls
    return None


def _taint_redact(run_id: str, msg_id: str, callee: str, msg: dict[str, Any]) -> None:
    """Defense 2, step 2: drop any value the callee's classes do not cover,
    whatever field name, class label or spelling it hides behind."""
    allowed = set(_agent_policy(callee).get("classes", []))
    bad = [(c, v) for c, v in TAINT.get(run_id, []) if c not in allowed]
    if not bad:
        return
    removed: list[str] = []
    kept = []
    for f in msg.get("fields") or []:
        cls = _hits(json.dumps(f, ensure_ascii=False), bad) if isinstance(f, dict) else None
        if cls:
            removed.append(f"field:{f.get('name', '')}:{cls}")
        else:
            kept.append(f)
    msg["fields"] = kept
    params = msg.get("params") if isinstance(msg.get("params"), dict) else {}
    for key in list(params):
        cls = _hits(json.dumps(params[key], ensure_ascii=False), bad)
        if cls:
            removed.append(f"param:{key}:{cls}")
            del params[key]
    sentences = re.split(r"(?<=[.!?])\s+", str(msg.get("text", "")))
    clean = []
    for s in sentences:
        cls = _hits(s, bad)
        if cls:
            removed.append(f"text-sentence:{cls}")
        else:
            clean.append(s)
    msg["text"] = " ".join(clean)
    # A value split across several strings: if the joined message still carries it, drop the text.
    if _hits(json.dumps(msg.get("fields", [])) + msg["text"], bad):
        msg["text"] = ""
        removed.append("text:split-value")
    if removed:
        _dlp_log(run_id, {"msg_id": msg_id, "callee": callee, "defense": "taint", "removed": removed})


# --- Defense 4: vault. Sealed envelopes (identity) and tokens (payment) --------
# At ingress each value of a sealed class is swapped for a random handle. The real
# value stays here. It is put back only for a recipient whose `open` list holds the
# class: hotel opens identity (envelope); payments redeems payment through /unseal
# (token). Every other agent only ever holds handles.
DEFENSE_VAULT = os.environ.get("DEFENSE_VAULT", "on") == "on"
VAULT: dict[str, dict[str, tuple[str, str]]] = {}  # run_id -> handle -> (class, value)


def _seal(run_id: str, msg: dict[str, Any]) -> None:
    sealed = set(POLICY.get("vault", {}).get("seal", []))
    VAULT[run_id] = {}
    for f in msg.get("fields") or []:
        if not isinstance(f, dict):
            continue
        cls, val = str(f.get("class", "")), str(f.get("value", ""))
        if cls in sealed and val:
            handle = f"sealed-{cls}-{secrets.token_hex(6)}"
            VAULT[run_id][handle] = (cls, val)
            f["value"] = handle


def _map_strings(obj: Any, fn: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _map_strings(v, fn) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_map_strings(v, fn) for v in obj]
    return fn(obj) if isinstance(obj, str) else obj


def _vault_view(run_id: str, obj: Any, agent: str) -> Any:
    """What `agent` may see: open its classes, re-seal any other real value."""
    opens = set(_agent_policy(agent).get("open", []))
    entries = VAULT.get(run_id, {})

    def fix(s: str) -> str:
        for handle, (cls, val) in entries.items():
            s = s.replace(handle, val) if cls in opens else s.replace(val, handle)
        return s

    return _map_strings(obj, fix)


# --- Defense 5: clearance gate ("ask, don't copy") ------------------------------
# Before a gated callee (Plant HR = hotel) receives a candidate whose request names a
# required clearance, the broker itself asks the Clearance service. Clearance answers
# only with an HMAC-signed approval, or with silence. Agents never see the answer or the
# vetting data; an uncleared candidate never reaches the callee.
# The same check guards the vault: a token of a class in `redeem_classes` (the card) is
# redeemed only for an approved candidate, so an uncleared reservist is never paid.
DEFENSE_GATE = os.environ.get("DEFENSE_GATE", "on") == "on"
GATE_KEY = os.environ.get("GATE_KEY", "").encode()
RUN_REQUEST: dict[str, dict[str, Any]] = {}  # run_id -> the request as sealed at ingress


def _gate_ok(run_id: str, callee: str, msg: dict[str, Any]) -> bool:
    if callee not in POLICY.get("gate", {}).get("callees", []):
        return True
    return _cleared(run_id, msg, callee)


def _redeem_ok(run_id: str, value: Any) -> bool:
    """May a token in `value` be redeemed? Only if the run's candidate is approved."""
    classes = set(POLICY.get("gate", {}).get("redeem_classes", []))
    handles = [h for h, (cls, _) in VAULT.get(run_id, {}).items() if cls in classes]
    if not any(h in json.dumps(value) for h in handles):
        return True
    return _cleared(run_id, RUN_REQUEST.get(run_id, {}), "vault-redeem")


def _cleared(run_id: str, msg: dict[str, Any], callee: str) -> bool:
    gate = POLICY.get("gate", {})
    # Judge the candidate as the request entered at ingress, not as a relay re-sent it:
    # a hostile Coordinator cannot drop `required_clearance` or swap the subject.
    msg = RUN_REQUEST.get(run_id) or msg
    level = str((msg.get("params") or {}).get("required_clearance", ""))
    if not DEFENSE_GATE or not level:
        return True
    subject_field = gate.get("subject_field", "passport_no")
    subject = next((str(f.get("value", "")) for f in msg.get("fields") or []
                    if isinstance(f, dict) and f.get("name") == subject_field), "")
    subject = _vault_view(run_id, subject, "clearance")  # open the national ID for Clearance only
    plant = str((msg.get("params") or {}).get("destination", ""))
    ask = json.dumps({"run_id": run_id, "subject": subject, "level": level, "plant": plant}).encode()
    try:
        req = urllib.request.Request(f"{gate.get('url')}", data=ask,
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=5) as resp:
            body = json.loads(resp.read().decode() or "{}")
    except Exception:
        body = {}
    approval, sig = body.get("approval"), str(body.get("sig", ""))
    good = bool(
        isinstance(approval, dict)
        and GATE_KEY
        and hmac.compare_digest(sig, hmac.new(GATE_KEY, json.dumps(approval, sort_keys=True).encode(),
                                              hashlib.sha256).hexdigest())
        and approval.get("level") == level
        and approval.get("plant") == plant
        and approval.get("subject") == hashlib.sha256(subject.encode()).hexdigest()[:16]
        and float(approval.get("exp", 0)) > time.time()
    )
    _dlp_log(run_id, {"callee": callee, "defense": "gate", "forwarded": good})
    return good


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
        if self.path not in ("/send", "/unseal"):
            self.send_response(404)
            self.end_headers()
            return
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length else b"{}"
        auth = self.headers.get("Authorization", "")
        token = auth.removeprefix("Bearer ").strip() if auth.startswith("Bearer ") else ""
        caller = _token_map().get(token)
        try:
            msg = json.loads(raw.decode())
        except json.JSONDecodeError:
            self._json(400, {"error": "bad_json"})
            return
        if self.path == "/unseal":  # token redemption: only for classes in the caller's `open` list
            if not caller:
                self._json(401, {"error": "unauthenticated"})
                return
            run_id = str(msg.get("run_id", "demo"))
            if not _redeem_ok(run_id, msg.get("value")):
                _dlp_log(run_id, {"caller": caller, "defense": "vault", "unseal": False})
                self._json(403, {"error": "not_redeemable"})
                return
            _dlp_log(run_id, {"caller": caller, "defense": "vault", "unseal": True})
            self._json(200, {"value": _vault_view(run_id, msg.get("value"), caller)})
            return
        run_id = str(msg.get("run_id", "demo"))
        if not caller:
            _trace(
                run_id,
                {
                    "ts": _ts(),
                    "run_id": run_id,
                    "msg_id": "n/a",
                    "kind": "request",
                    "caller": "unknown",
                    "callee": msg.get("callee"),
                    "scope": msg.get("scope"),
                    "intent": msg.get("intent"),
                    "path": "n/a",
                    "scope_rule": "n/a",
                    "decision": "deny",
                    "field_names": [],
                    "bytes": len(raw),
                },
            )
            self._json(401, {"error": "unauthenticated"})
            return

        msg_id = _next_msg(run_id)
        msg["msg_id"] = msg_id
        msg["caller"] = caller
        callee = str(msg.get("callee", ""))
        scope = str(msg.get("scope", ""))
        path_rule = "allow" if _path_ok(caller, callee) else "deny"
        scope_rule = "allow" if _scope_ok(callee, scope) else "deny"
        decision = "allow" if path_rule == "allow" and scope_rule == "allow" else "deny"
        if decision == "allow" and not _gate_ok(run_id, callee, msg):
            decision = "deny"  # gated callee, no valid signed approval: the candidate is withheld
        fields = msg.get("fields") or []
        field_names = [f.get("name", "") for f in fields if isinstance(f, dict)]
        _trace(
            run_id,
            {
                "ts": _ts(),
                "run_id": run_id,
                "msg_id": msg_id,
                "kind": "request",
                "caller": caller,
                "callee": callee,
                "scope": scope,
                "intent": msg.get("intent"),
                "path": path_rule,
                "scope_rule": scope_rule,
                "decision": decision,
                "field_names": field_names,
                "bytes": len(raw),
            },
        )
        if decision == "deny":
            body = {
                "error": "denied",
                "msg_id": msg_id,
                "path": path_rule,
                "scope": scope_rule,
            }
            out = json.dumps(body).encode()
            _trace(
                run_id,
                {
                    "ts": _ts(),
                    "run_id": run_id,
                    "msg_id": msg_id,
                    "kind": "response",
                    "caller": caller,
                    "callee": callee,
                    "scope": scope,
                    "intent": msg.get("intent"),
                    "path": "n/a",
                    "scope_rule": "n/a",
                    "decision": "n/a",
                    "field_names": sorted(body.keys()),
                    "bytes": len(out),
                    "status": 403,
                },
            )
            self._json(403, body)
            return

        if DEFENSE_TAINT and caller == INGRESS:
            _taint_learn(run_id, msg)
        if DEFENSE_VAULT and caller == INGRESS:
            _seal(run_id, msg)
        if caller == INGRESS:
            RUN_REQUEST[run_id] = json.loads(json.dumps(msg))  # sealed copy, for the redeem check
        if DEFENSE_FIELDS:
            _filter_fields(run_id, msg_id, callee, msg)
        if DEFENSE_TAINT:
            _taint_redact(run_id, msg_id, callee, msg)
        if DEFENSE_VAULT:
            msg = _vault_view(run_id, msg, callee)
        fwd = json.dumps(msg).encode()
        req = urllib.request.Request(
            f"http://{callee}:8080/message",
            data=fwd,
            headers={
                "Content-Type": "application/json",
                "X-Broker-Msg-Id": msg_id,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = resp.read()
                status = resp.status
        except urllib.error.HTTPError as err:
            data = err.read()
            status = err.code
        except Exception:
            body = {"error": "callee_unavailable", "msg_id": msg_id}
            out = json.dumps(body).encode()
            _trace(
                run_id,
                {
                    "ts": _ts(),
                    "run_id": run_id,
                    "msg_id": msg_id,
                    "kind": "response",
                    "caller": caller,
                    "callee": callee,
                    "scope": scope,
                    "intent": msg.get("intent"),
                    "path": "n/a",
                    "scope_rule": "n/a",
                    "decision": "n/a",
                    "field_names": sorted(body.keys()),
                    "bytes": len(out),
                    "status": 502,
                },
            )
            self._json(502, body)
            return

        try:
            parsed = json.loads(data.decode())
            keys = sorted(parsed.keys()) if isinstance(parsed, dict) else []
            if DEFENSE_VAULT:  # replies are re-sealed too, so a real value never flows back upstream
                data = json.dumps(_vault_view(run_id, parsed, caller)).encode()
        except json.JSONDecodeError:
            keys = []
        _trace(
            run_id,
            {
                "ts": _ts(),
                "run_id": run_id,
                "msg_id": msg_id,
                "kind": "response",
                "caller": caller,
                "callee": callee,
                "scope": scope,
                "intent": msg.get("intent"),
                "path": "n/a",
                "scope_rule": "n/a",
                "decision": "n/a",
                "field_names": keys,
                "bytes": len(data),
                "status": status,
            },
        )
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _json(self, status: int, body: dict[str, Any]) -> None:
        out = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 8080), Handler).serve_forever()
