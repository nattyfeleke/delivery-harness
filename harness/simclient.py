"""A small signed JSON-RPC client that calls the front door the way Sim Hours does.

Used by the tests and by scripts/selfcheck.py. Not used by the harness itself.
"""

from __future__ import annotations

import itertools
import json
import time
from typing import Any

import uuid

from .security import sign_standard

_ids = itertools.count(1)


class SimHoursLikeClient:
    def __init__(self, post, url: str, secret: str | None):
        """`post(url, content=bytes, headers=dict)` returns a response with .status_code, .json(), .text."""
        self._post = post
        self.url = url
        self.secret = secret
        self.protocol_version: str | None = None

    def _send(self, message: dict[str, Any], sign_it: bool = True, webhook_id: str | None = None,
              timestamp: int | None = None, secret: str | None = None):
        """Signed with Standard Webhooks, as Sim Hours does. Pass webhook_id to repeat a message,
        timestamp to send an old one, secret to sign with a wrong key."""
        body = json.dumps(message).encode()
        headers = {"Content-Type": "application/json", "Accept": "application/json, text/event-stream"}
        if self.protocol_version:
            headers["MCP-Protocol-Version"] = self.protocol_version
        if sign_it and (secret or self.secret):
            wid = webhook_id or f"msg_{uuid.uuid4().hex}"
            ts = timestamp or int(time.time())
            headers["webhook-id"] = wid
            headers["webhook-timestamp"] = str(ts)
            headers["webhook-signature"] = sign_standard(secret or self.secret, wid, ts, body)
        return self._post(self.url, content=body, headers=headers)

    def initialize(self) -> dict[str, Any]:
        resp = self._send({"jsonrpc": "2.0", "id": next(_ids), "method": "initialize", "params": {
            "protocolVersion": "2025-06-18", "capabilities": {},
            "clientInfo": {"name": "simhours-like", "version": "0"}}})
        data = _json(resp)
        self.protocol_version = data.get("result", {}).get("protocolVersion")
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return data

    def call(self, tool: str, arguments: dict[str, Any] | None = None, sign_it: bool = True, **signing: Any):
        """Returns (http_status, tool_result_dict_or_error)."""
        resp = self._send({"jsonrpc": "2.0", "id": signing.pop("rpc_id", None) or next(_ids), "method": "tools/call",
                           "params": {"name": tool, "arguments": arguments or {}}}, sign_it=sign_it, **signing)
        if resp.status_code != 200:
            return resp.status_code, {"error": resp.text}
        data = _json(resp)
        if "error" in data:
            return resp.status_code, {"error": data["error"]}
        result = data["result"]
        structured = result.get("structuredContent")
        if structured is None:
            text = "".join(c.get("text", "") for c in result.get("content", []))
            try:
                structured = json.loads(text)
            except ValueError:
                structured = {"text": text}
        if isinstance(structured, dict) and set(structured) == {"result"}:
            structured = structured["result"]
        if result.get("isError"):
            return resp.status_code, {"error": structured}
        return resp.status_code, structured


def _json(resp) -> dict[str, Any]:
    text = resp.text
    if text.startswith("event:") or text.startswith("data:"):
        for line in text.splitlines():
            if line.startswith("data:"):
                return json.loads(line[5:])
    return json.loads(text) if text else {}
