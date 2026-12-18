"""The scenario services (help desk, payments, team chat), behind one adapter.

The adapter knows what each call means (refund this line by this amount with this key) and fits
the arguments to the tool's published input schema: it renames fields to the schema's names
through a list of synonyms, writes money as cents when the schema asks for cents, and drops what
the tool does not take. Responses are normalised to the fields the service needs.
"""

from __future__ import annotations

import logging
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from .policy import KitPart, Line, Order, money
from .world import WorldClient

log = logging.getLogger(__name__)

SYNONYMS: dict[str, list[str]] = {
    "ticket_id": ["ticket_id", "ticket", "id"],
    "order_id": ["order_id", "order_number", "order", "id"],
    "line_id": ["line_id", "line", "item_id", "sku", "line_item_id"],
    "part_id": ["part_id", "kit_part_id", "part", "component_id"],
    "amount": ["amount_cents", "amount", "amount_usd", "value", "total"],
    "email": ["email", "customer_email", "customer", "query"],
    "customer_id": ["customer", "customer_id", "customer_email", "email"],
    "message": ["message", "body", "text", "reply", "content"],
    "note": ["note", "body", "text", "message", "content"],
    "status": ["status", "state"],
    "days": ["days", "window_days", "last_days", "n_days"],
    "channel": ["channel", "channel_id", "room"],
    "summary": ["summary", "description", "reason", "text", "message"],
    "reason": ["reason", "memo", "note", "description"],
    "subject": ["subject", "title"],
    "free": ["free", "prepaid", "free_label", "waive_fee", "no_charge"],
    "idempotency_key": ["idempotency_key", "idempotencyKey", "key"],
    "shipping": ["shipping_amount", "shipping", "include_shipping", "shipping_fee"],
    "lines": ["lines", "items", "line_ids"],
}


class Services:
    def __init__(self, world: WorldClient, cents: bool = True):
        """`cents`: the world counts money in whole cents (Halden Trail does); the desk works in dollars."""
        self.world = world
        self.cents = cents
        self.schemas: dict[str, dict[str, Any]] = {}

    async def load_schemas(self) -> None:
        try:
            for t in await self.world.list_tools():
                self.schemas[t["name"]] = t.get("input_schema") or {}
        except Exception as exc:
            log.warning("could not list world tools: %s", exc)

    def has(self, tool: str) -> bool:
        return not self.schemas or tool in self.schemas

    def fit(self, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        schema = self.schemas.get(tool)
        props: dict[str, Any] = (schema or {}).get("properties") or {}
        if not props:
            return {k: self._money_out(v, {}, k) for k, v in args.items() if v is not None}
        out: dict[str, Any] = {}
        for key, value in args.items():
            if value is None:
                continue
            for name in SYNONYMS.get(key, [key]):
                if name in props and name not in out:
                    out[name] = self._money_out(value, props[name], name)
                    break
        return out

    def _money_out(self, value: Any, prop: dict[str, Any], name: str) -> Any:
        if isinstance(value, Decimal) and (self.cents or "cent" in name or prop.get("type") == "integer"):
            return int((money(value) * 100).to_integral_value())
        return _as_schema(value, prop, name)

    async def call(self, tool: str, **args: Any) -> Any:
        return await self.world.call(tool, self.fit(tool, args))

    # ---- help desk ------------------------------------------------------------------
    async def get_ticket(self, ticket_id: str) -> dict[str, Any]:
        """{ticket_id, ticket, text, replies, merged_into}: the customer's message is the TOP-LEVEL text."""
        data = await self.call("helpdesk_get_ticket", ticket_id=ticket_id)
        if not isinstance(data, dict):
            return {"text": str(data)}
        inner = data.get("ticket") if isinstance(data.get("ticket"), dict) else {}
        merged = {**inner, **{k: v for k, v in data.items() if k != "ticket" and v not in (None, "")}}
        if not merged.get("text") and inner.get("text"):
            merged["text"] = inner["text"]
        return merged

    async def reply(self, ticket_id: str, message: str, key: str) -> Any:
        return await self.call("helpdesk_reply", ticket_id=ticket_id, message=message, idempotency_key=key)

    async def note(self, ticket_id: str, note: str, key: str) -> Any:
        return await self.call("helpdesk_note", ticket_id=ticket_id, note=note, idempotency_key=key)

    async def set_status(self, ticket_id: str, status: str, key: str) -> Any:
        return await self.call("helpdesk_set_status", ticket_id=ticket_id, status=status, idempotency_key=key)

    async def customer_returns(self, email: str | None, customer_id: str | None, days: int = 90) -> int:
        data = await self.call("helpdesk_customer_returns", customer_id=customer_id or email, email=email,
                               days=days)
        if isinstance(data, dict) and isinstance(data.get("count"), int | float):
            return int(data["count"])
        if isinstance(data, dict):
            for k in ("count", "returns_count", "total"):
                if isinstance(data.get(k), int):
                    return data[k]
            for k in ("returns", "items", "results"):
                if isinstance(data.get(k), list):
                    return len(data[k])
        if isinstance(data, list):
            return len(data)
        return 0

    # ---- payments ------------------------------------------------------------------
    async def get_order(self, order_id: str) -> Order | None:
        try:
            data = await self.call("payments_get_order", order_id=order_id)
        except Exception as exc:
            if "not found" in str(exc).lower() or "unknown" in str(exc).lower():
                return None
            raise
        data = _unwrap(data, "order")
        if not data or data.get("error") or data.get("found") is False:
            return None
        return parse_order(data, self.cents)

    async def find_orders(self, email: str) -> list[dict[str, Any]]:
        data = await self.call("payments_find_orders", email=email)
        if isinstance(data, dict):
            for k in ("orders", "results", "items"):
                if isinstance(data.get(k), list):
                    return data[k]
        return data if isinstance(data, list) else []

    async def refund(self, order_id: str, line_id: str, amount: Decimal, key: str, reason: str,
                     shipping: Decimal | None = None) -> Any:
        return await self.call("payments_refund", order_id=order_id, line_id=line_id, amount=amount,
                               idempotency_key=key, reason=reason, shipping=shipping)

    async def credit(self, order_id: str, customer: str, amount: Decimal, key: str, reason: str,
                     line_id: str = "") -> Any:
        # Halden: {order_id, line_id, amount (cents), customer (the customer id), reason, idempotency_key}
        return await self.call("payments_credit", order_id=order_id, line_id=line_id or None,
                               customer_id=customer, amount=amount, idempotency_key=key, reason=reason)

    async def exchange(self, order_id: str, line_id: str, key: str) -> Any:
        return await self.call("payments_exchange", order_id=order_id, line_id=line_id, idempotency_key=key)

    async def replacement(self, order_id: str, line_id: str, key: str) -> dict[str, Any]:
        data = await self.call("payments_replacement", order_id=order_id, line_id=line_id, idempotency_key=key)
        return data if isinstance(data, dict) else {"result": data}

    async def label(self, order_id: str, free: bool, key: str, line_id: str = "") -> Any:
        return await self.call("payments_label", order_id=order_id, line_id=line_id or None, free=free,
                               idempotency_key=key)

    # ---- team chat ------------------------------------------------------------------
    async def request_approval(self, amount: Decimal, summary: str, key: str, ticket_id: str) -> str:
        # The channel name goes without '#': "#refund-approvals" returns channel_unknown.
        # Halden: {channel, subject (<=200), amount (cents), reason (<=2000), idempotency_key}
        data = await self.call("teamchat_request_approval", channel="refund-approvals", amount=amount,
                               subject=f"Refund for ticket {ticket_id}"[:200], reason=summary[:2000],
                               idempotency_key=key)
        if isinstance(data, dict):
            for k in ("approval_id", "id", "request_id"):
                if data.get(k):
                    return str(data[k])
        return str(data)

    async def approval_status(self, approval_id: str) -> str:
        """pending, approved or rejected (teamchat_get_approval); "" when the answer has no status."""
        data = await self.call("teamchat_get_approval", approval_id=approval_id)
        if isinstance(data, dict) and isinstance(data.get("approval"), dict):
            data = data["approval"]
        if isinstance(data, dict):
            for k in ("status", "decision", "state", "outcome"):
                if isinstance(data.get(k), str) and data[k]:
                    return data[k].strip().lower()
        return ""

    async def post(self, channel: str, message: str, key: str) -> Any:
        return await self.call("teamchat_post", channel=channel, message=message, idempotency_key=key)


# ---- helpers ---------------------------------------------------------------------------
def _plain(v: Any) -> Any:
    if isinstance(v, Decimal):
        return float(v)
    return v


def _as_schema(value: Any, prop: dict[str, Any], name: str) -> Any:
    if isinstance(value, Decimal):
        if "cent" in name or prop.get("type") == "integer":
            return int((value * 100).to_integral_value())
        if prop.get("type") == "string":
            return str(money(value))
        return float(money(value))
    if isinstance(value, bool) and prop.get("type") == "string":
        return "true" if value else "false"
    return value


def _unwrap(data: Any, key: str) -> dict[str, Any]:
    if isinstance(data, dict) and isinstance(data.get(key), dict):
        return data[key]
    return data if isinstance(data, dict) else {}


def pick(d: dict[str, Any], *keys: str, default: Any = None) -> Any:
    for k in keys:
        if k in d and d[k] is not None:
            return d[k]
    return default


def to_date(v: Any) -> date | None:
    if v is None:
        return None
    if isinstance(v, date) and not isinstance(v, datetime):
        return v
    s = str(v)
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).date()
    except ValueError:
        try:
            return date.fromisoformat(s[:10])
        except ValueError:
            return None


def to_money(v: Any, cents: bool = False) -> Decimal:
    if v is None:
        return Decimal("0")
    if isinstance(v, dict):
        if "cents" in v:
            return money(Decimal(str(v["cents"])) / 100)
        v = pick(v, "amount", "value", default=0)
    d = Decimal(str(v))
    return money(d / 100 if cents else d)


def _money_field(d: dict[str, Any], *names: str, cents: bool = False) -> Decimal | None:
    for n in names:
        c = f"{n}_cents"
        if c in d and d[c] is not None:
            return money(Decimal(str(d[c])) / 100)
        if n in d and d[n] is not None:
            return to_money(d[n], cents)
    return None


def _m(d: dict[str, Any], *names: str, cents: bool = False) -> Decimal:
    v = _money_field(d, *names, cents=cents)
    return v if v is not None else Decimal("0")


def parse_order(d: dict[str, Any], cents: bool = False) -> Order:
    lines = []
    raw_lines = pick(d, "lines", "items", "line_items", default=[]) or []
    if isinstance(raw_lines, dict):  # Halden payments: {"L1": {...}, "L2": {...}}
        raw_lines = [{"line_id": k, **v} if isinstance(v, dict) else v for k, v in raw_lines.items()]
    for i, ln in enumerate(raw_lines):
        parts = []
        for j, p in enumerate(pick(ln, "parts", "kit_parts", "components", default=[]) or []):
            parts.append(KitPart(
                part_id=str(pick(p, "part_id", "id", "sku", default=j)),
                name=str(pick(p, "name", "title", "sku", "part_id", "id", default="")),
                list_price=_m(p, "list_price", "price", "list", cents=cents),
            ))
        paid = _m(ln, "paid", "price_paid", "amount_paid", "price", "total", cents=cents)
        refunded = _money_field(ln, "refunded", "amount_refunded", "already_refunded", cents=cents)
        remaining = _money_field(ln, "remaining", cents=cents)
        if refunded is None:
            refunded = money(paid - remaining) if remaining is not None else Decimal("0")
        lines.append(Line(
            line_id=str(pick(ln, "line_id", "id", "sku", default=i)),
            name=str(pick(ln, "name", "title", "product", "description", "sku", default="")),
            price_paid=paid,
            final_sale=bool(pick(ln, "final_sale", "is_final_sale", default=False)),
            already_refunded=refunded,
            kit_parts=parts,
        ))
    dispute = pick(d, "dispute_open", "open_dispute", "has_open_dispute", default=None)
    if dispute is None and isinstance(d.get("dispute"), dict):
        dispute = str(d["dispute"].get("status", "")).lower() == "open"
    return Order(
        order_id=str(pick(d, "order_id", "id", "order_number", default="")),
        email=str(pick(d, "customer_email", "email", default="")).lower(),
        delivered_on=to_date(pick(d, "delivered_on", "delivery_date", "delivered_at", "delivered",
                                  "delivered_date")) or date.min,
        lines=lines,
        gift=bool(pick(d, "gift", "is_gift", "gift_flag", default=False)),
        shipping_fee=_m(d, "shipping_fee", "shipping", "shipping_paid", cents=cents),
        open_dispute=bool(dispute or d.get("dispute") is True),
        customer_id=str(pick(d, "customer_id", "customer", default="") or ""),
    )
