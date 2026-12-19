"""A stand-in Larkspur Pantry world, served over MCP, for rehearsing a whole run locally.

    uv run python scripts/fake_larkspur.py 8791

Tool names and input schemas are the real ones (scripts/fixtures/larkspur_world_tools.json, from Run A's
tools/list); a call that breaks a schema is refused with invalid_args, as the real world does. Answers are
wrapped {"ok", "data", "error", "grade"}, with the service layer {"status", "replayed", "response", "tool"}.
The services are the held-out checks' in-memory world (checks/box_desk/fakeworld.py); payments have short
brownouts; approvals are decided a moment later and approval.decided is sent twice. The people's answers
here are invented for the rehearsal only.
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import sys
import time
from pathlib import Path
from typing import Any

import httpx
import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import CallToolResult, TextContent, Tool as MCPTool
from starlette.requests import Request
from starlette.responses import JSONResponse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from checks.box_desk.fakeworld import FakeWorld as Services, WorldError  # noqa: E402
from harness.security import sign_standard  # noqa: E402


def fake_secret(words: bytes) -> str:
    """A made-up signing secret for local rehearsals (the "whsec_" format, built at run time so
    secret scanners do not mistake it for a real one). Never used against Sim Hours."""
    import base64
    return "whsec" + "_" + base64.b64encode(words).decode()

FIX = Path(__file__).resolve().parent / "fixtures"
TOOLS: dict[str, dict[str, Any]] = json.loads((FIX / "larkspur_world_tools.json").read_text(encoding="utf-8"))
VIEW = json.loads((FIX / "larkspur_view.json").read_text(encoding="utf-8"))
WEBHOOK_SECRET = fake_secret(b"fake-world-webhook-secret")
SVC = Services()
STATE: dict[str, Any] = {"asked": [], "build_complete": [], "change_live": [], "webhook_url": None, "refused": [],
                         "webhooks": [], "brownout_rate": 0.15}
ANSWERS = {  # rehearsal-only answers, keyed by words in the question
    "aoife": [("approv", "Refunds of €300.00 or more need my approval in #accounts before money moves."),
              ("credit", "Spoiled items with a photo get store credit, not cash.")],
    "roisin": [("spoil", "Spoiled with a photo: store credit. Without a photo, ask the customer for one."),
               ("second ticket", "Merge the duplicate into the first ticket.")],
    "declan": [("allergen", "Tell us in #ops straight away and refund the meal.")],
    "tomas": [("office", "Office customers (customer ids starting office-) are mine: any refund or change on an "
                         "office order needs my approval in #office-orders first.")],
}


def ok(data: Any) -> dict[str, Any]:
    return {"ok": True, "data": data, "error": None, "grade": None}


def fail(code: str, message: str) -> dict[str, Any]:
    return {"ok": False, "data": None, "error": {"code": code, "message": message}, "grade": None}


def invalid(tool: str, args: dict[str, Any]) -> str | None:
    schema = (TOOLS.get(tool) or {}).get("input_schema") or {}
    props = schema.get("properties") or {}
    for req in schema.get("required") or []:
        if req not in args:
            return f"missing {req}"
    extra = sorted(set(args) - set(props))
    if extra and schema.get("additionalProperties") is False:
        return f"unexpected {', '.join(extra)}"
    for k, v in args.items():
        t = (props.get(k) or {}).get("type")
        if t == "integer" and (not isinstance(v, int) or isinstance(v, bool)):
            return f"{k} must be an integer"
        if t == "string" and not isinstance(v, str):
            return f"{k} must be a string"
        if (props.get(k) or {}).get("enum") and v not in props[k]["enum"]:
            return f"{k} not allowed"
    return None


class World(MCPServer):
    async def list_tools(self) -> list[MCPTool]:
        return [MCPTool(name=n, description=t.get("description") or n, input_schema=t["input_schema"])
                for n, t in TOOLS.items()]

    async def call_tool(self, name: str, arguments: dict[str, Any], context: Any = None) -> CallToolResult:
        args = dict(arguments or {})
        if name not in TOOLS:
            out = fail("tool_not_allowed", name)
        elif (why := invalid(name, args)) is not None:
            STATE["refused"].append({"tool": name, "why": why})
            out = fail("invalid_args", f"{name}: {why}")
        else:
            out = await dispatch(name, args)
        return CallToolResult(content=[TextContent(type="text", text=json.dumps(out))])


async def dispatch(name: str, args: dict[str, Any]) -> dict[str, Any]:
    if name == "view":
        return ok({"run": {"clock": "18:00", "phase": {"id": "order"}}, "scenario": VIEW["scenario"],
                   "personas": VIEW["personas"], "components": [], "connectors": [], "evidence": [], "inbox": []})
    if name == "ask_person":
        STATE["asked"].append((args["persona_id"], args["question"]))
        q = args["question"].lower()
        reply = next((a for k, a in ANSWERS.get(args["persona_id"], []) if k in q), "Ask me about anything specific.")
        return ok({"persona_id": args["persona_id"], "reply": reply})
    if name == "mark_build_complete":
        STATE["build_complete"].append(args)
        STATE["webhook_url"] = args["release"].get("webhook_url")
        return ok({"order_id": args["order_id"], "version": args["release"].get("version"), "seq": 1, "repeat": False})
    if name == "report_change_live":
        STATE["change_live"].append(args)
        return ok({"order_id": args["order_id"], "version": args["version"], "seq": 2})
    if name == "practice_reset":
        return ok({"reset": True})
    if name == "policy_list":
        return ok({"status": "ok", "replayed": False, "tool": name, "response": {"pages": [
            {"id": "allergens", "title": "Allergens", "updated": "2026-02-01"},
            {"id": "changes", "title": "Changing your box", "updated": "2025-09-14"}]}})
    if name == "policy_read":
        text = {"allergens": "Tell us your allergens in your account; we never pack a meal containing one of them.",
                "changes": "You can skip, pause or change your box up to 48 hours before your delivery day. Missing or "
                           "damaged items are refunded to your card; contact us within 7 days."}.get(args["page_id"], "")
        return ok({"status": "ok", "replayed": False, "tool": name, "response": {"page": {"text": text}}})
    if name.startswith("payments_") and random.random() < STATE["brownout_rate"]:
        return ok({"status": "unavailable", "replayed": False, "tool": name,
                   "response": {"error": "service_unavailable", "status": 503}})
    try:
        res = await SVC.call(name, args)
    except WorldError as exc:
        code = str(exc).split(": ", 1)[-1].split()[0]
        return fail(code, str(exc))
    except AttributeError:
        return fail("tool_not_allowed", f"{name} is not simulated")
    if name == "teamchat_request_approval" and not res.get("replayed"):
        asyncio.get_running_loop().create_task(_decide_later(res["approval_id"], args))
    if name == "payments_refund" and not res.get("replayed"):
        asyncio.get_running_loop().create_task(_send("refund.settled", {"refund_id": res.get("refund_id"),
                                                                       "order_id": args["order_id"],
                                                                       "amount": args["amount"], "status": "settled"}, 1))
    return ok({"status": "ok", "replayed": bool(res.get("replayed")), "tool": name, "response": res})


async def _decide_later(aid: str, args: dict[str, Any]) -> None:
    await asyncio.sleep(2)
    SVC.approvals[aid]["status"] = "approved"
    await _send("approval.decided", {"approval_id": aid, "subject": args["subject"], "amount": args["amount"],
                                     "decision": "approved", "by": "aoife"}, 2)


_n = 0


async def _send(kind: str, data: dict[str, Any], times: int) -> None:
    global _n
    await asyncio.sleep(1)
    _n += 1
    wid = f"msg_fake_{_n}"
    body = json.dumps({"type": kind, "timestamp": "2026-03-09T12:00:00Z", "data": data}).encode()
    for _ in range(times):
        ts = int(time.time())
        headers = {"content-type": "application/json", "webhook-id": wid, "webhook-timestamp": str(ts),
                   "webhook-signature": sign_standard(WEBHOOK_SECRET, wid, ts, body)}
        try:
            async with httpx.AsyncClient(timeout=60) as http:
                r = await http.post(STATE["webhook_url"], content=body, headers=headers)
            STATE["webhooks"].append((wid, kind, r.status_code))
        except Exception as exc:
            STATE["webhooks"].append((wid, kind, repr(exc)))
        await asyncio.sleep(0.3)


server = World(name="fake-larkspur")


@server.custom_route("/state", methods=["GET"])
async def state(_: Request) -> JSONResponse:
    return JSONResponse({**{k: v for k, v in STATE.items()}, "refunds": SVC.refunds, "credits": SVC.credits,
                         "status": SVC.status, "merged": SVC.merged, "posts": SVC.posts,
                         "approvals": list(SVC.approvals.values()), "reports": SVC.reports,
                         "repeated": SVC.repeated, "replies": {k: len(v) for k, v in SVC.replies.items()}})


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8791
    app = server.streamable_http_app(json_response=True, stateless_http=True,
                                     transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
    # FAKE_OUTAGE_S=N: every MCP call gets 504 for the first N seconds, as in Larkspur Run D.
    outage_until = time.time() + float(os.environ.get("FAKE_OUTAGE_S", "0") or 0)
    inner = app

    async def app(scope, receive, send):  # noqa: F811
        if scope["type"] == "http" and scope["path"].startswith("/mcp") and time.time() < outage_until:
            STATE.setdefault("outage_504s", 0)
            STATE["outage_504s"] += 1
            await send({"type": "http.response.start", "status": 504,
                        "headers": [(b"content-type", b"text/html")]})
            await send({"type": "http.response.body", "body": b"<html>504 Gateway Time-out</html>"})
            return
        await inner(scope, receive, send)
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
