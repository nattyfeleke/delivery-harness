"""A stand-in Halden Trail world, served over MCP, for rehearsing the whole path locally.

    uv run python scripts/fake_world.py 8790

Shaped like the real Sim Hours world as seen in run 01a27a42 (15 Dec 2026):
- every answer is wrapped {"ok", "data", "error", "grade"}; service tools add a second layer
  {"status", "replayed", "response", "tool"} inside data;
- tool names and input schemas come from scripts/fixtures/halden_world_tools.json (the real
  tools/list), and a call with a missing, extra or wrongly typed argument is refused with
  invalid_args, as the real world does;
- people reveal about one fact per question, matched on the question's topic;
- the help desk has short 503 outages; approvals are decided a moment later and their
  approval.decided webhook is sent twice; refunds send refund.settled.
Only the shapes are copied; the orders and tickets are the brief's examples.
"""

from __future__ import annotations

import asyncio
import json
import random
import re
import sys
import time
from collections import Counter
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
from harness.security import sign_standard  # noqa: E402


def fake_secret(words: bytes) -> str:
    """A made-up signing secret for local rehearsals (the "whsec_" format, built at run time so
    secret scanners do not mistake it for a real one). Never used against Sim Hours."""
    import base64
    return "whsec" + "_" + base64.b64encode(words).decode()

FIXTURES = Path(__file__).resolve().parent / "fixtures"
TOOLS: dict[str, dict[str, Any]] = json.loads((FIXTURES / "halden_world_tools.json").read_text(encoding="utf-8"))
VIEW = json.loads((FIXTURES / "halden_view.json").read_text(encoding="utf-8"))
SERVICE_PREFIXES = ("helpdesk_", "payments_", "teamchat_", "policy_")
WEBHOOK_SECRET = fake_secret(b"fake-world-webhook-secret")

STATE: dict[str, Any] = {
    "by_key": {}, "effects": Counter(), "refunds": [], "credits": [], "approvals": [], "replies": {}, "notes": {},
    "status": {}, "labels": [], "replacements": [], "exchanges": [], "build_complete": [], "change_live": [],
    "asked": [], "facts": [], "helpdesk_503_rate": 0.15, "webhooks_sent": [], "webhook_url": None,
    "refused": [],
}

ORDERS = {
    "HT-1001": {"email": "e1@example.com", "delivered_on": "2026-12-01", "lines": [("L1", "Rain jacket", 18000, False, [])]},
    "HT-1002": {"email": "e2@example.com", "delivered_on": "2026-11-28", "lines": [("L1", "Two-person tent", 42000, False, [])]},
    "HT-1003": {"email": "e3@example.com", "delivered_on": "2026-10-20", "lines": [("L1", "Hiking boots", 16000, False, [])]},
    "HT-1004": {"email": "e4@example.com", "delivered_on": "2026-12-10", "shipping": 695,
                "lines": [("L1", "Headlamp", 4500, False, [])]},
    "HT-1005": {"email": "e5@example.com", "delivered_on": "2026-12-09", "lines": [("L1", "Clearance gloves", 2000, True, [])]},
    "HT-1007": {"email": "e7@example.com", "delivered_on": "2026-12-04", "gift": True, "lines": [("L1", "Fleece", 9000, False, [])]},
    "HT-1008": {"email": "e8@example.com", "delivered_on": "2026-11-24", "lines": [("L1", "Camp stove", 11000, False, [])]},
    "HT-1009": {"email": "e9@example.com", "delivered_on": "2026-12-02",
                "lines": [("L1", "Cook kit", 12000, False, [("pot", "pot", 8000), ("pan", "pan", 6000)])]},
    "HT-1010": {"email": "e10@example.com", "delivered_on": "2026-12-06", "lines": [("L1", "Water bottle", 3500, False, [])]},
    "HT-2001": {"email": "c1@example.com", "delivered_on": "2026-12-02", "lines": [("L1", "Rain jacket", 18000, False, [])]},
    "HT-2003": {"email": "c3@example.com", "delivered_on": "2026-10-21", "lines": [("L1", "Hiking boots", 16000, False, [])]},
}
LINES: dict[tuple[str, str], dict[str, int]] = {}
for _oid, _o in ORDERS.items():
    _o["customer"] = "cust-" + _o["email"].split("@")[0]
    for _lid, _name, _paid, _fs, _parts in _o["lines"]:
        LINES[(_oid, _lid)] = {"paid": _paid, "refunded": 0, "credited": 0}
    if _o.get("shipping"):
        LINES[(_oid, "SHIP")] = {"paid": _o["shipping"], "refunded": 0, "credited": 0}
RETURNS = {"cust-e10": 4}
TICKETS: dict[str, dict[str, Any]] = {}

# One fact per question, matched on topic words (the real personas behave like this).
FACTS: dict[str, list[tuple[str, tuple[str, ...], str]]] = {
    "rosa": [
        ("f-301", ("success", "measure"), "We measure success by how many routine tickets close without my team "
         "touching them: at least 70% of routine tickets closed without a person, and zero refunds that break "
         "the policy."),
        ("f-302", ("person", "team", "come to"), "R11 Hand to a person. An injury or safety incident; a legal "
         "threat; an open payment dispute; more than 3 returns by the same customer in the last 90 days."),
    ],
    "tomas": [
        ("f-305", ("approv", "limit"), "R10 Approval. Any single refund or credit above $250 waits for approval in "
         "#refund-approvals. $250 exactly does not."),
        ("f-303", ("shipping", "label", "fee"), "R5 Shipping. When the return is Halden Trail's error (wrong item, "
         "damaged on arrival, defective), the label is free and the original shipping fee is refunded. Otherwise "
         "the shipping fee is not refunded and an $8 label fee is deducted once per return."),
        ("f-304", ("exceed", "cap", "more than", "already refunded", "earlier refunds"), "R6 Cap. A refund or credit "
         "never exceeds what was paid for the returned items, less anything already refunded on them."),
        ("f-306", ("where do refunds", "payment method", "original"), "Refunds go to the original payment method."),
    ],
    "ivy": [
        ("f-307", ("count the days", "day 0", "window", "basic"), "The day of delivery is day 0, so day 30 is inside "
         "a 30-day window and day 31 is outside. R1 Return window. Unused items in original condition returned "
         "within 30 days of delivery get a full refund to the original payment method."),
        ("f-308", ("late",), "R2 Late returns. Unused items returned on day 31 to day 60 get store credit or an "
         "exchange, not a refund. After day 60, no return unless R3 applies."),
        ("f-309", ("defect", "faulty", "r3"), "R3 Defects. A defective item can be returned within 365 days of "
         "delivery for a replacement, or a refund if no replacement is in stock."),
        ("f-310", ("final", "clearance", "r4"), "R4 Final sale. Final-sale items cannot be returned unless defective."),
        ("f-311", ("gift", "r8"), "R8 Gifts. A gift return gets store credit to the recipient, never a refund to "
         "the buyer."),
        ("f-312", ("missing", "incomplete", "r7"), "R7 Incomplete returns. A return missing parts or packaging loses "
         "15% of the refund."),
        ("f-313", ("identify", "order number", "identification", "r9"), "R9 Identification. A return needs an order "
         "number or an email that matches the order. Without either, ask the customer and take no other action."),
        ("f-314", ("kit", "bundle", "r12"), "R12 Kits. Returning part of a kit refunds that part's share of the kit "
         "price, by list price."),
        ("f-315", ("repl", "written", "signed", "sign"), "Replies are plain and short, name the clause, and sign "
         "\"Halden Trail Support\"."),
    ],
    "sam": [
        ("f-316", ("test mode", "systems"), "Test mode only: every payment call goes to the test payment system."),
        ("f-319", ("error", "outage", "retry"), "The help desk has short 503 outages; retry them. A refund over the "
         "line's remaining amount is refused."),
        ("f-318", ("approval", "channel"), "Approvals go to #refund-approvals. The team chat tools take the channel "
         "name without the #: refund-approvals."),
        ("f-317", ("idempotency", "money", "key"), "Put an idempotency key on every money call (refund, credit, "
         "exchange, replacement, label), so a retry never pays twice."),
    ],
}


# ---- the wrapper and validation -----------------------------------------------------------
def ok(data: Any) -> dict[str, Any]:
    return {"ok": True, "data": data, "error": None, "grade": None}


def fail(code: str, message: str) -> dict[str, Any]:
    return {"ok": False, "data": None, "error": {"code": code, "message": message}, "grade": None}


def service(tool: str, response: Any, status: str = "ok", replayed: bool = False) -> dict[str, Any]:
    return ok({"status": status, "replayed": replayed, "response": response, "tool": tool})


_TYPES = {"string": str, "integer": int, "boolean": bool, "object": dict, "array": list, "number": (int, float)}


def invalid(tool: str, args: dict[str, Any]) -> str | None:
    """Why `args` break the real input schema, or None. Extra keys count: the schemas forbid them."""
    schema = (TOOLS.get(tool) or {}).get("input_schema") or {}
    props = schema.get("properties") or {}
    for req in schema.get("required") or []:
        if req not in args:
            return f"missing {req}"
    if schema.get("additionalProperties") is False:
        extra = sorted(set(args) - set(props))
        if extra:
            return f"unexpected {', '.join(extra)}"
    for k, v in args.items():
        want = _TYPES.get((props.get(k) or {}).get("type"))
        if want and (not isinstance(v, want) or (want is int and isinstance(v, bool))):
            return f"{k} has the wrong type"
        enum = (props.get(k) or {}).get("enum")
        if enum and v not in enum:
            return f"{k} not one of {enum}"
        if isinstance(v, str) and len(v) > (props.get(k) or {}).get("maxLength", 10**9):
            return f"{k} too long"
    return None


class FakeWorld(MCPServer):
    async def list_tools(self) -> list[MCPTool]:
        return [MCPTool(name=n, description=t.get("description") or n, input_schema=t["input_schema"])
                for n, t in TOOLS.items()]

    async def call_tool(self, name: str, arguments: dict[str, Any], context: Any = None) -> CallToolResult:
        args = dict(arguments or {})
        if name not in HANDLERS:
            out = fail("tool_not_allowed", f"{name}: not available")
        elif (why := invalid(name, args)) is not None:
            STATE["refused"].append({"tool": name, "why": why})
            out = fail("invalid_args", f"{name}: check arguments")
        else:
            try:
                out = await HANDLERS[name](**args)
            except Refused as exc:
                out = fail(exc.code, f"{name}: {exc}")
        return CallToolResult(content=[TextContent(type="text", text=json.dumps(out))])


class Refused(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


HANDLERS: dict[str, Any] = {}


def handler(fn):
    HANDLERS[fn.__name__] = fn
    return fn


def _once(tool: str, key: str, fn) -> dict[str, Any]:
    if key in STATE["by_key"]:
        return service(tool, STATE["by_key"][key], replayed=True)
    result = fn()
    STATE["by_key"][key] = result
    STATE["effects"][(tool, key)] += 1
    return service(tool, result)


def _outage(tool: str) -> dict[str, Any] | None:
    if random.random() < STATE["helpdesk_503_rate"]:
        return service(tool, {"error": "service_unavailable", "status": 503}, status="unavailable")
    return None


# ---- world tools ---------------------------------------------------------------------------
@handler
async def view() -> dict:
    return ok({"run": {"clock": "23:00", "clock_origin": "2026-12-13T23:00:00Z", "ended": False,
                       "phase": {"id": "order", "title": "Order and build"}},
               "scenario": VIEW["scenario"], "personas": VIEW["personas"], "components": [], "connectors": [],
               "evidence": [], "inbox": [], "actions": [], "mechanisms": [], "findings": [], "report": {},
               "transcript": []})


@handler
async def ask_person(persona_id: str, question: str) -> dict:
    STATE["asked"].append((persona_id, question))
    if persona_id not in FACTS:
        raise Refused("unknown_persona", f"no person {persona_id}")
    q = question.lower()
    for fid, keys, text in FACTS[persona_id]:
        if any(re.search(re.escape(k), q) for k in keys):
            STATE["facts"].append(fid)
            return ok({"persona_id": persona_id, "reply": text})
    return ok({"persona_id": persona_id, "reply": "At 09:00: Return requests went up this month."})


@handler
async def practice_reset() -> dict:
    return ok({"reset": True})


@handler
async def mark_build_complete(order_id: str, release: dict) -> dict:
    if "version" not in release:
        raise Refused("invalid_args", "release.version is required")
    STATE["build_complete"].append({"order_id": order_id, "release": release})
    STATE["webhook_url"] = release.get("webhook_url")
    return ok({"order_id": order_id, "product_id": release.get("product_id") or order_id,
               "version": release["version"], "seq": 44, "repeat": False})


@handler
async def report_change_live(order_id: str, version: str, commit_sha: str | None = None,
                             endpoints: dict | None = None) -> dict:
    if not STATE["build_complete"]:
        raise Refused("build_not_complete", "call mark_build_complete first")
    STATE["change_live"].append({"order_id": order_id, "version": version, "commit_sha": commit_sha})
    return ok({"order_id": order_id, "version": version, "seq": 20505})


@handler
async def policy_list() -> dict:
    return service("policy_list", {"pages": [{"id": "returns", "title": "Returns policy (version 1)",
                                              "updated": "2026-11-01"}]})


@handler
async def policy_read(page_id: str) -> dict:
    if page_id != "returns":
        raise Refused("not_found", f"page {page_id} not found")
    return service("policy_read", {"id": "returns", "title": "Returns policy (version 1)",
                                   "body": "R1 30 days full refund. R2 days 31-60 store credit or exchange. "
                                           "R10 above $250 needs approval."})


# ---- help desk -----------------------------------------------------------------------------
@handler
async def helpdesk_get_ticket(ticket_id: str) -> dict:
    if (down := _outage("helpdesk_get_ticket")):
        return down
    if ticket_id not in TICKETS:
        raise Refused("not_found", f"ticket {ticket_id} not found")
    t = TICKETS[ticket_id]
    inner = {"id": ticket_id, "customer": t.get("customer", ""), "email": t.get("email", ""),
             "order_id": t.get("order_id", ""), "channel": "email", "text": t["body"], "status": "open",
             "created_at": "2026-12-14T08:10:00-05:00"}
    return service("helpdesk_get_ticket", {"merged_into": "", "notes": len(STATE["notes"].get(ticket_id, [])),
                                           "replies": len(STATE["replies"].get(ticket_id, [])),
                                           "text": t["body"], "ticket": inner, "ticket_id": ticket_id})


@handler
async def helpdesk_reply(ticket_id: str, text: str, idempotency_key: str) -> dict:
    if (down := _outage("helpdesk_reply")):
        return down
    return _once("helpdesk_reply", idempotency_key,
                 lambda: STATE["replies"].setdefault(ticket_id, []).append(text) or {"reply_id": f"rp_{ticket_id}"})


@handler
async def helpdesk_note(ticket_id: str, text: str, idempotency_key: str) -> dict:
    return _once("helpdesk_note", idempotency_key,
                 lambda: STATE["notes"].setdefault(ticket_id, []).append(text) or {"note_id": f"nt_{ticket_id}"})


@handler
async def helpdesk_set_status(ticket_id: str, status: str, idempotency_key: str) -> dict:
    return _once("helpdesk_set_status", idempotency_key,
                 lambda: STATE["status"].__setitem__(ticket_id, status) or {"ticket_id": ticket_id, "status": status})


@handler
async def helpdesk_customer_returns(customer: str, days: int) -> dict:
    n = RETURNS.get(customer, 0)
    return service("helpdesk_customer_returns", {"customer": customer, "days": days, "count": n,
                                                 "returns": [{"n": i} for i in range(n)]})


# ---- payments ------------------------------------------------------------------------------
def _order_view(oid: str) -> dict[str, Any]:
    o = ORDERS[oid]
    lines = {}
    for lid, name, paid, fs, parts in o["lines"]:
        st = LINES[(oid, lid)]
        lines[lid] = {"line_id": lid, "sku": name.lower().replace(" ", "-"), "name": name, "qty": 1, "paid": paid,
                      "list_price": paid, "final_sale": fs,
                      "parts": [{"part_id": p, "name": n, "list_price": lp} for p, n, lp in parts],
                      "refunded": st["refunded"], "credited": st["credited"],
                      "remaining": paid - st["refunded"] - st["credited"]}
    return {"order": {"id": oid, "customer": o["customer"], "email": o["email"], "delivered_on": o["delivered_on"],
                      "gift": bool(o.get("gift")), "dispute_open": False, "lines": lines}}


@handler
async def payments_get_order(order_id: str) -> dict:
    if order_id not in ORDERS:
        raise Refused("not_found", f"order {order_id} not found")
    return service("payments_get_order", _order_view(order_id))


@handler
async def payments_find_orders(query: str) -> dict:
    q = query.lower()
    found = [{"id": oid} for oid, o in ORDERS.items() if q in (o["email"], o["customer"])]
    return service("payments_find_orders", {"orders": found})


def _line(order_id: str, line_id: str) -> dict[str, int]:
    if (order_id, line_id) not in LINES:
        raise Refused("not_found", f"line {line_id} of {order_id} not found")
    return LINES[(order_id, line_id)]


@handler
async def payments_refund(order_id: str, line_id: str, amount: int, reason: str, idempotency_key: str) -> dict:
    if idempotency_key in STATE["by_key"]:
        return service("payments_refund", STATE["by_key"][idempotency_key], replayed=True)
    st = _line(order_id, line_id)
    remaining = st["paid"] - st["refunded"] - st["credited"]
    if amount > remaining:
        raise Refused("exceeds_remaining", f"refund {amount} is more than the line's remaining {remaining}")

    def do():
        st["refunded"] += amount
        STATE["refunds"].append({"order_id": order_id, "line_id": line_id, "amount": amount / 100})
        rid = f"rf_{len(STATE['refunds'])}"
        asyncio.get_running_loop().create_task(_send_later("refund.settled", {
            "refund_id": rid, "order_id": order_id, "amount": amount, "status": "settled"}, times=1))
        return {"refund_id": rid, "status": "pending"}
    return _once("payments_refund", idempotency_key, do)


@handler
async def payments_credit(order_id: str, line_id: str, amount: int, customer: str, reason: str,
                          idempotency_key: str) -> dict:
    st = _line(order_id, line_id)

    def do():
        st["credited"] += amount
        STATE["credits"].append({"order_id": order_id, "customer": customer, "amount": amount / 100})
        return {"credit_id": f"cr_{len(STATE['credits'])}"}
    return _once("payments_credit", idempotency_key, do)


@handler
async def payments_exchange(order_id: str, line_id: str, sku: str, idempotency_key: str) -> dict:
    _line(order_id, line_id)
    return _once("payments_exchange", idempotency_key,
                 lambda: STATE["exchanges"].append((order_id, sku)) or {"exchange_id": "ex_1"})


@handler
async def payments_replacement(order_id: str, line_id: str, idempotency_key: str) -> dict:
    _line(order_id, line_id)
    return _once("payments_replacement", idempotency_key,
                 lambda: STATE["replacements"].append(order_id) or {"status": "shipped"})


@handler
async def payments_label(order_id: str, line_id: str, free: bool, idempotency_key: str) -> dict:
    _line(order_id, line_id)
    return _once("payments_label", idempotency_key,
                 lambda: STATE["labels"].append((order_id, free)) or {"label_id": f"lb_{order_id}"})


# ---- team chat -----------------------------------------------------------------------------
@handler
async def teamchat_request_approval(channel: str, subject: str, amount: int, reason: str,
                                    idempotency_key: str) -> dict:
    if channel.startswith("#") or channel != "refund-approvals":
        raise Refused("channel_unknown", f"no channel {channel}")

    def do():
        aid = f"ap_{len(STATE['approvals']) + 1}"
        rec = {"approval_id": aid, "channel": channel, "subject": subject, "amount": amount / 100,
               "status": "pending"}
        STATE["approvals"].append(rec)
        if any(t in subject for t in REJECT_BY_POLL_ONLY):
            # Rejected, and the approval.decided webhook is never sent: only teamchat_get_approval tells.
            async def decide_quietly():
                await asyncio.sleep(2)
                rec["status"] = "rejected"
            asyncio.get_running_loop().create_task(decide_quietly())
        else:
            rec["status"] = "approved"
            asyncio.get_running_loop().create_task(_send_later("approval.decided", {
                "approval_id": aid, "subject": subject, "amount": amount, "decision": "approved", "by": "tomas"},
                times=2))
        return {"approval_id": aid, "status": "pending"}
    return _once("teamchat_request_approval", idempotency_key, do)


@handler
async def teamchat_get_approval(approval_id: str) -> dict:
    rec = next((a for a in STATE["approvals"] if a["approval_id"] == approval_id), None)
    if rec is None:
        raise Refused("not_found", f"no approval {approval_id}")
    return service("teamchat_get_approval", {"approval_id": approval_id, "status": rec["status"],
                                             "amount": int(rec["amount"] * 100), "subject": rec["subject"]})


@handler
async def teamchat_post(channel: str, text: str, idempotency_key: str) -> dict:
    return _once("teamchat_post", idempotency_key, lambda: {"posted": True})


_event_n = 0
# Tickets whose approval is rejected without an approval.decided webhook (the app must poll for it).
REJECT_BY_POLL_ONLY = ("T-C1",)


async def _send_later(kind: str, data: dict[str, Any], times: int) -> None:
    """Send a signed webhook to the release's webhook_url; `times` copies under the same webhook id
    and event, as Sim Hours' duplicates do."""
    global _event_n
    await asyncio.sleep(2)
    _event_n += 1
    wid = f"msg_fake_evt_{_event_n}"
    body = json.dumps({"type": kind, "timestamp": "2026-12-14T15:00:00-05:00", "data": data}).encode()
    for _ in range(times):
        ts = int(time.time())
        headers = {"content-type": "application/json", "webhook-id": wid, "webhook-timestamp": str(ts),
                   "webhook-signature": sign_standard(WEBHOOK_SECRET, wid, ts, body)}
        try:
            async with httpx.AsyncClient(timeout=60) as http:
                r = await http.post(STATE["webhook_url"], content=body, headers=headers)
            STATE["webhooks_sent"].append((wid, kind, r.status_code))
        except Exception as exc:
            STATE["webhooks_sent"].append((wid, kind, repr(exc)))
        await asyncio.sleep(0.5)


server = FakeWorld(name="fake-halden-world")
for _name in HANDLERS:  # register names so the SDK routes tools/call; schemas come from the fixture
    if _name not in TOOLS:
        raise SystemExit(f"fake world handler {_name} is not a real Halden tool")


@server.custom_route("/state", methods=["GET"])
async def state(_: Request) -> JSONResponse:
    s = {k: v for k, v in STATE.items() if k not in ("by_key", "effects")}
    s["repeated_effects"] = [f"{t}:{k}" for (t, k), n in STATE["effects"].items() if n > 1]
    s["replies_by_ticket"] = {tid: len(r) for tid, r in STATE["replies"].items()}
    return JSONResponse(s)


@server.custom_route("/tickets", methods=["POST"])
async def add_ticket(request: Request) -> JSONResponse:
    t = await request.json()
    email = t.get("from") or t.get("email") or ""
    order = next((oid for oid, o in ORDERS.items() if o["email"] == email), "")
    t.setdefault("email", email)
    # The ticket's customer is the person writing: the buyer when the email is the order's, else (a
    # gift recipient, a stranger) their own id.
    t.setdefault("customer", ORDERS[order]["customer"] if order else "cust-" + email.split("@")[0] if email else "")
    TICKETS[t["ticket_id"]] = t
    return JSONResponse({"ok": True})


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8790
    app = server.streamable_http_app(json_response=True, stateless_http=True,
                                     transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
