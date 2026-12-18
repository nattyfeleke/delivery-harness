"""An in-memory stand-in for the Halden Trail services, for tests. Honours idempotency keys and
counts every side effect so a test can see that nothing happened twice."""

from __future__ import annotations

from collections import Counter
from typing import Any

from refund_desk.worldapi import Services


class FakeWorld:
    def __init__(self) -> None:
        self.tickets: dict[str, dict[str, Any]] = {}
        self.orders: dict[str, dict[str, Any]] = {}
        self.returns: dict[str, int] = {}
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.effects: Counter = Counter()  # (tool, key) -> times actually applied
        self.by_key: dict[str, Any] = {}
        self.refunds: list[dict[str, Any]] = []
        self.credits: list[dict[str, Any]] = []
        self.approvals: list[dict[str, Any]] = []
        self.status: dict[str, str] = {}
        self.replies: dict[str, list[str]] = {}
        self.out_of_stock: set[str] = set()
        self.stock_as_error = False  # the live world answers ok:false "out of stock" instead of data
        self.approval_status: dict[str, str] = {}  # approval_id -> pending / approved / rejected
        self.fail_next: Counter = Counter()  # tool -> number of 503s to return first

    async def call(self, tool: str, args: dict[str, Any]) -> Any:
        self.calls.append((tool, args))
        if self.fail_next[tool] > 0:
            self.fail_next[tool] -= 1
            raise RuntimeError("503 Service Unavailable")
        key = args.get("idempotency_key")
        if key is not None and key in self.by_key:
            return self.by_key[key]
        result = self._apply(tool, args)
        if key is not None:
            self.by_key[key] = result
            self.effects[(tool, key)] += 1
        return result

    def _apply(self, tool: str, a: dict[str, Any]) -> Any:
        if tool == "helpdesk_get_ticket":
            return self.tickets[a["ticket_id"]]
        if tool == "payments_get_order":
            if a["order_id"] not in self.orders:
                raise RuntimeError("order not found")
            return self.orders[a["order_id"]]
        if tool == "payments_find_orders":
            return {"orders": [o for o in self.orders.values() if o["customer_email"] == a["email"]]}
        if tool == "helpdesk_customer_returns":
            return {"count": self.returns.get(a.get("customer_id") or a.get("email"), 0)}
        if tool == "payments_refund":
            self.refunds.append(a)
            return {"refund_id": f"rf-{len(self.refunds)}", "amount": a["amount"]}
        if tool == "payments_credit":
            self.credits.append(a)
            return {"credit_id": f"cr-{len(self.credits)}"}
        if tool == "payments_replacement":
            if self.stock_as_error and a["line_id"] in self.out_of_stock:
                from refund_desk.world import WorldError
                raise WorldError(tool, '{"error": "out_of_stock", "sku": "headlamp"}')  # as seen in run 3
            return {"status": "out_of_stock"} if a["line_id"] in self.out_of_stock else {"status": "shipped"}
        if tool == "teamchat_request_approval":
            self.approvals.append(a)
            aid = f"ap-{len(self.approvals)}"
            self.approval_status.setdefault(aid, "pending")
            return {"approval_id": aid}
        if tool == "teamchat_get_approval":
            return {"approval_id": a["approval_id"], "status": self.approval_status.get(a["approval_id"], "pending")}
        if tool == "helpdesk_set_status":
            self.status[a["ticket_id"]] = a["status"]
            return {"ok": True}
        if tool == "helpdesk_reply":
            self.replies.setdefault(a["ticket_id"], []).append(a["message"])
            return {"ok": True}
        return {"ok": True}


class FakeServices(Services):
    """Services whose calls go to a FakeWorld (with the real retry behaviour for 503s)."""

    def __init__(self, world: FakeWorld):
        super().__init__(world=None, cents=False)  # type: ignore[arg-type]  (this fake counts dollars)
        self.fake = world

    async def call(self, tool: str, **args: Any) -> Any:
        fitted = self.fit(tool, args)
        for attempt in range(5):
            try:
                return await self.fake.call(tool, fitted)
            except RuntimeError as exc:
                if "503" not in str(exc) or attempt == 4:
                    raise
        raise AssertionError("unreachable")


def order(order_id: str, email: str, delivered: str, lines: list[dict[str, Any]], **kw: Any) -> dict[str, Any]:
    return {"order_id": order_id, "customer_email": email, "delivery_date": delivered, "lines": lines,
            "gift": kw.get("gift", False), "shipping_fee": kw.get("shipping_fee", 0),
            "open_dispute": kw.get("open_dispute", False), "customer": kw.get("customer", "")}


def line(line_id: str, name: str, price: float, **kw: Any) -> dict[str, Any]:
    return {"line_id": line_id, "name": name, "price_paid": price, "final_sale": kw.get("final_sale", False),
            "amount_refunded": kw.get("refunded", 0), "kit_parts": kw.get("kit_parts", [])}
