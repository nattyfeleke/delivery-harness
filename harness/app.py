"""The HTTP app: signature checking in front of the MCP server, plus /healthz.

Every POST is checked against the endpoint's signing secret (Standard Webhooks: webhook-id,
webhook-timestamp, webhook-signature; see security.py) and refused with 401 if it fails or is more
than 5 minutes old. Only before any secret is configured do the MCP handshake and `describe` answer
unsigned. A repeated webhook-id is answered with the first response and never reaches the tools
again. Every verdict is logged to logs/frontdoor.jsonl (method, tool, verdict, status; never the body).
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from typing import Any

from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .config import Settings, load_settings, remember_public_base
from .frontdoor import build_server
from .orders import OrderRunner
from .records import Records, now_iso
from .security import verify_any, verify_standard
from .store import Store
from .traffic import Traffic

log = logging.getLogger(__name__)

OPEN_METHODS = {"initialize", "ping", "tools/list", "server/discover"}
OPEN_TOOLS = {"describe"}


def _rpc_calls(body: bytes) -> list[tuple[str, str | None]]:
    """(method, tool name) for each JSON-RPC message in the body."""
    try:
        msg = json.loads(body or b"null")
    except ValueError:
        return [("unparseable", None)]
    msgs = msg if isinstance(msg, list) else [msg]
    out = []
    for m in msgs:
        if not isinstance(m, dict):
            out.append(("invalid", None))
            continue
        method = str(m.get("method", "response"))
        tool = (m.get("params") or {}).get("name") if method == "tools/call" else None
        out.append((method, tool))
    return out


def _is_open(calls: list[tuple[str, str | None]]) -> bool:
    for method, tool in calls:
        if method in OPEN_METHODS or method.startswith("notifications/"):
            continue
        if method == "tools/call" and tool in OPEN_TOOLS:
            continue
        return False
    return True


class SignatureGate:
    def __init__(self, app: ASGIApp, settings: Settings, store: Store):
        self.app = app
        self.settings = settings
        self.store = store
        settings.log_dir.mkdir(parents=True, exist_ok=True)
        self._log_path = settings.log_dir / "frontdoor.jsonl"
        self._lock = threading.Lock()
        self._inflight: dict[str, asyncio.Event] = {}

    def _write(self, entry: dict[str, Any]) -> None:
        with self._lock, self._log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        # Only the MCP front door is signed with the endpoint secret; /hooks/* carry the run's own
        # webhook secret and are checked in their route.
        if scope["type"] != "http" or scope["method"] != "POST" or not scope["path"].startswith("/mcp"):
            await self.app(scope, receive, send)
            return

        chunks = []
        more = True
        while more:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunks.append(message.get("body", b""))
            more = message.get("more_body", False)
        body = b"".join(chunks)

        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        verdict = verify_any(self.settings.secrets, headers, body, time.time(), self.settings.signature_tolerance_s)
        calls = _rpc_calls(body)
        # Before a secret is configured (just after registering) only the handshake and `describe` answer
        # unsigned. Once one is configured, every call must carry a valid signature.
        allowed = verdict.ok or (not self.settings.secrets and _is_open(calls))
        t0 = time.monotonic()
        log_entry = {"at": now_iso(), "path": scope["path"], "calls": calls, "verdict": verdict.reason,
                     "webhook_id": verdict.webhook_id}

        if verdict.ok:
            host = headers.get("x-forwarded-host") or headers.get("host") or ""
            if host:
                remember_public_base(f"https://{host}")

        if not allowed:
            resp = JSONResponse({"jsonrpc": "2.0", "id": None,
                                 "error": {"code": -32001, "message": f"unauthorized: {verdict.reason}"}},
                                status_code=401)
            await resp(scope, receive, send)
            self._write({**log_entry, "status": 401, "ms": 0})
            return

        # A repeated webhook-id: answer with the first result, act on nothing.
        wid = verdict.webhook_id if verdict.ok else None
        if wid:
            if wid in self._inflight:
                await self._inflight[wid].wait()
            seen = self.store.get_webhook(wid)
            if seen:
                await self._send_raw(send, seen["status"], seen["content_type"],
                                     _with_rpc_id(bytes(seen["body"] or b""), body))
                self._write({**log_entry, "status": seen["status"], "repeat": True,
                             "ms": int((time.monotonic() - t0) * 1000)})
                return
            self._inflight[wid] = asyncio.Event()

        sent_body = False
        captured = {"status": None, "content_type": None, "body": bytearray(), "streaming": False}

        async def replay() -> Message:
            nonlocal sent_body
            if not sent_body:
                sent_body = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                captured["status"] = message["status"]
                for k, v in message.get("headers", []):
                    if k.lower() == b"content-type":
                        captured["content_type"] = v.decode("latin-1")
                        captured["streaming"] = "event-stream" in captured["content_type"]
            elif message["type"] == "http.response.body":
                captured["body"] += message.get("body", b"")
            await send(message)

        try:
            await self.app(scope, replay, send_wrapper)
            if wid and captured["status"] is not None:
                self.store.save_webhook(wid, captured["status"], captured["content_type"], bytes(captured["body"]))
        finally:
            if wid and wid in self._inflight:
                self._inflight.pop(wid).set()
            self._write({**log_entry, "status": captured["status"], "ms": int((time.monotonic() - t0) * 1000)})

    @staticmethod
    async def _send_raw(send: Send, status: int, content_type: str | None, body: bytes) -> None:
        headers = [(b"content-length", str(len(body)).encode())]
        if content_type:
            headers.append((b"content-type", content_type.encode("latin-1")))
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})


def _with_rpc_id(stored: bytes, request: bytes) -> bytes:
    """The first answer, carrying the repeat's own JSON-RPC id. A repeat with the same webhook-id may come
    with a new id; answering with the first call's id is a protocol error for the client."""
    try:
        answer, call = json.loads(stored), json.loads(request)
    except ValueError:
        return stored
    if isinstance(answer, dict) and isinstance(call, dict) and "id" in call and "id" in answer \
            and answer["id"] != call["id"]:
        answer["id"] = call["id"]
        return json.dumps(answer, separators=(",", ":")).encode()
    return stored


def create_app(settings: Settings | None = None) -> ASGIApp:
    settings = settings or load_settings()
    store = Store(settings.var_dir / "harness.db")
    records = Records(settings.records_dir)
    traffic = Traffic(store, records, settings.deliver_guard_s)
    runner = OrderRunner(store, records, settings.var_dir, traffic)
    server = build_server(settings, store, records, traffic, runner)

    @server.custom_route("/hooks/{product_id}", methods=["POST"])
    async def hooks(request: Request) -> JSONResponse:
        """Outbound webhooks from the world (approval.decided, refund.settled), signed with the run's
        world.webhook_secret. A repeated webhook-id gets the first answer; the event then goes to the
        product's live version through the traffic channel, like a delivery."""
        product_id = request.path_params["product_id"]
        body = await request.body()
        first = store._q("SELECT world_json, run_id FROM orders WHERE product_id = ? AND kind = 'new_product' "
                         "ORDER BY created_at LIMIT 1", (product_id,))
        if not first:
            return JSONResponse({"error": "unknown product"}, status_code=410)
        secret = (json.loads(first[0]["world_json"] or "{}")).get("webhook_secret") or ""
        h = {k.lower(): v for k, v in request.headers.items()}
        verdict = verify_standard([secret] if secret else [], h.get("webhook-id"), h.get("webhook-timestamp"),
                                  h.get("webhook-signature"), body, time.time(), settings.signature_tolerance_s)
        if not verdict.ok:
            return JSONResponse({"error": f"unauthorized: {verdict.reason}"}, status_code=401)
        # Scoped by product (one product per run): the world is seeded the same for every run of a
        # scenario, so its message ids can repeat across runs (seen in the two-run rehearsal).
        key = f"hook:{product_id}:{verdict.webhook_id}"
        seen = store.get_webhook(key)
        if seen:
            return JSONResponse(json.loads(seen["body"] or b"{}"), status_code=seen["status"])
        try:
            event = json.loads(body or b"{}")
        except ValueError:
            return JSONResponse({"error": "body is not JSON"}, status_code=400)
        kind = str(event.get("type") or "webhook")
        data = event.get("data") if isinstance(event.get("data"), dict) else {}
        result = await traffic.deliver(product_id, f"hook-{product_id}-{verdict.webhook_id}", kind, event.get("timestamp"),
                                       data)
        failed = result.get("status") == "rejected" and "failed" in str(result.get("summary", ""))
        status = 503 if failed else 200  # 503: let Sim Hours retry the webhook
        out = {"received": True, **result}
        if not failed:
            store.save_webhook(key, status, "application/json", json.dumps(out).encode())
        return JSONResponse(out, status_code=status)

    @server.custom_route("/healthz", methods=["GET"])
    async def healthz(_: Request) -> JSONResponse:
        return JSONResponse({"ok": True, "secret_configured": bool(settings.secrets)})

    inner = server.streamable_http_app(
        streamable_http_path="/mcp",
        json_response=True,
        stateless_http=True,
        # Requests arrive through a tunnel with a public Host header; the HMAC check is the protection.
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
        host=settings.host,
    )
    app = SignatureGate(inner, settings, store)
    # Expose internals for tests and the runner.
    app.store, app.records, app.traffic, app.runner = store, records, traffic, runner  # type: ignore[attr-defined]
    app.lifespan_app = inner  # type: ignore[attr-defined]
    return app
