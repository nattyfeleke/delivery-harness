"""Client for the world's MCP tools (world_brief, world_ask, services, mark_build_complete ...).

Each call is retried on a temporary failure (HTTP 5xx, a 503 inside a tool error, a dropped
connection) with exactly the same arguments, so an idempotency key inside them stays the same.
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
from typing import Any

from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.shared._httpx_utils import create_mcp_http_client

log = logging.getLogger(__name__)

_TRANSIENT_MARKERS = ("503", "502", "504", "service unavailable", "service_unavailable", "unavailable", "temporarily unavailable", "timeout", "try again",
                      # Larkspur Run B: Sim Hours' gateway answered 502 while the MCP session opened; the client
                      # reports that as "Server returned an error response" inside an ExceptionGroup.
                      "bad gateway", "server returned an error response", "gateway")
# Errors that will not change on a retry. Any other tool error is retried a few times: every call
# that changes something carries an idempotency key, so a retry cannot repeat a side effect.
_PERMANENT_MARKERS = ("not found", "unknown", "invalid", "exceed", "refuse", "denied", "forbidden", "unauthori",
                      "validation", "required", "not allowed", "already", "no such", "out of stock", "out_of_stock")
_GENERIC_RETRIES = 3


class WorldError(Exception):
    def __init__(self, tool: str, message: str, transient: bool = False):
        super().__init__(f"{tool}: {message}")
        self.tool = tool
        self.message = message
        self.transient = transient


def _result_to_data(result: Any) -> Any:
    structured = getattr(result, "structured_content", None) or getattr(result, "structuredContent", None)
    if structured is not None:
        return structured
    texts = [c.text for c in (result.content or []) if getattr(c, "type", None) == "text"]
    text = "\n".join(texts)
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return {"text": text}


def _unwrap(tool: str, data: Any) -> Any:
    """Sim Hours wraps every world tool answer as {"ok", "data", "error", "grade"}. Return the inner
    data; an answer with ok false is an error (transient when it reads like a 503 or timeout)."""
    if isinstance(data, dict) and "ok" in data and ("data" in data or "error" in data):
        if data.get("ok") is False:
            err = data.get("error")
            message = json.dumps(err) if not isinstance(err, str) else err
            raise WorldError(tool, message or "ok: false", transient=_looks_transient(message or ""))
        data = data.get("data") if data.get("data") is not None else {}
    # Service tools add a second layer: {"status", "replayed", "response", "tool"}.
    if isinstance(data, dict) and "response" in data and "tool" in data and "status" in data:
        if str(data.get("status")).lower() not in ("ok", "success", "accepted"):
            message = json.dumps(data, default=str)[:1000]
            raise WorldError(tool, message, transient=_looks_transient(message))
        return data.get("response") if data.get("response") is not None else {}
    return data


class WorldClient:
    def __init__(self, mcp_url: str, token: str, *, max_attempts: int = 8):  # ~30 s of retries
        self.mcp_url = mcp_url
        self.token = token
        self.max_attempts = max_attempts

    async def call(self, tool: str, args: dict[str, Any] | None = None) -> Any:
        args = args or {}
        delay = 0.5
        last: Exception | None = None
        for attempt in range(1, self.max_attempts + 1):
            try:
                return await self._call_once(tool, args)
            except WorldError as exc:
                permanent = any(m in exc.message.lower() for m in _PERMANENT_MARKERS)
                if permanent or (not exc.transient and attempt >= _GENERIC_RETRIES):
                    raise
                last = exc
            except Exception as exc:  # network errors, 5xx from the transport
                last = exc
                # The MCP client wraps transport errors in an ExceptionGroup ("unhandled errors in a
                # TaskGroup"): judge by what is inside, or a payments brownout is never retried.
                if not _looks_transient(_describe(exc)) and not _is_network_error(exc):
                    raise
            log.warning("world %s attempt %d failed (%s); retrying", tool, attempt, last)
            await asyncio.sleep(delay + random.random() * 0.25)
            delay = min(delay * 2, 8.0)
        raise WorldError(tool, f"gave up after {self.max_attempts} attempts: {last}", transient=True)

    async def _call_once(self, tool: str, args: dict[str, Any]) -> Any:
        async with create_mcp_http_client(headers={"Authorization": f"Bearer {self.token}"}) as http:
            async with Client(streamable_http_client(self.mcp_url, http_client=http)) as client:
                result = await client.call_tool(tool, args)
        data = _result_to_data(result)
        if getattr(result, "is_error", None) or getattr(result, "isError", None):
            message = json.dumps(data) if not isinstance(data, str) else data
            raise WorldError(tool, message, transient=_looks_transient(message))
        return _unwrap(tool, data)

    async def list_tools(self) -> list[dict[str, Any]]:
        async with create_mcp_http_client(headers={"Authorization": f"Bearer {self.token}"}) as http:
            async with Client(streamable_http_client(self.mcp_url, http_client=http)) as client:
                listed = await client.list_tools()
        return [{"name": t.name, "description": t.description, "input_schema": t.input_schema
                 if hasattr(t, "input_schema") else getattr(t, "inputSchema", None)} for t in listed.tools]


def _looks_transient(text: str) -> bool:
    low = text.lower()
    return any(m in low for m in _TRANSIENT_MARKERS)


def _leaves(exc: BaseException) -> list[BaseException]:
    if isinstance(exc, BaseExceptionGroup):
        return [leaf for e in exc.exceptions for leaf in _leaves(e)]
    return [exc]


def _describe(exc: BaseException) -> str:
    """The error and every error inside it, with type names and HTTP status codes."""
    parts = []
    for e in _leaves(exc):
        status = getattr(getattr(e, "response", None), "status_code", None)
        parts.append(f"{type(e).__name__}{f' {status}' if status else ''}: {e}")
    return " | ".join(parts)


def _is_network_error(exc: BaseException) -> bool:
    for e in _leaves(exc):
        name = type(e).__name__.lower()
        status = getattr(getattr(e, "response", None), "status_code", None)
        if (status and int(status) >= 500) or any(
                k in name for k in ("connect", "timeout", "network", "remoteprotocol", "readerror", "closedresource")):
            return True
    return False
