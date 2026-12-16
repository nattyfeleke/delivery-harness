"""The returns policy as plain code. No model is used here.

`decide()` takes facts (the order from payments, what the customer asked for, the customer's
recent returns) and returns a Decision: what to do, the amounts to the cent, the rules it rests
on, and whether a person must approve it first. It never moves money itself; the service carries
out the decision with idempotency keys.

Every number comes from `Policy`, which is loaded from the product's mold, so a policy change is
a new mold version, not new code.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

CENT = Decimal("0.01")


def money(x: Any) -> Decimal:
    return Decimal(str(x)).quantize(CENT, rounding=ROUND_HALF_UP)


# ---- the policy (from the mold) -------------------------------------------------------
@dataclass(frozen=True)
class Policy:
    version: str = "1"
    full_refund_days: int = 30                    # R1
    holiday_from: date | None = None              # change order: delivered in [from, to] ...
    holiday_to: date | None = None
    holiday_full_refund_days: int = 30            # ... gets this many days for a full refund
    late_return_last_day: int = 60                # R2
    late_credit_bonus: Decimal = Decimal("0")     # change order: +10% on late-return credit, after label
    defect_cover_days: int = 365                  # R3
    label_fee: Decimal = Decimal("8.00")          # R5
    incomplete_deduction: Decimal = Decimal("0.15")  # R7
    approval_limit: Decimal = Decimal("250.00")   # R10: strictly above waits for approval
    max_returns_90d: int = 3                      # R11: more than this goes to a person

    @classmethod
    def from_mold(cls, p: dict[str, Any]) -> Policy:
        def d(key: str) -> date | None:
            v = p.get(key)
            return date.fromisoformat(v) if v else None
        return cls(
            version=str(p.get("version", "1")),
            full_refund_days=int(p.get("full_refund_days", 30)),
            holiday_from=d("holiday_from"),
            holiday_to=d("holiday_to"),
            holiday_full_refund_days=int(p.get("holiday_full_refund_days", p.get("full_refund_days", 30))),
            late_return_last_day=int(p.get("late_return_last_day", 60)),
            late_credit_bonus=Decimal(str(p.get("late_credit_bonus", "0"))),
            defect_cover_days=int(p.get("defect_cover_days", 365)),
            label_fee=money(p.get("label_fee", "8.00")),
            incomplete_deduction=Decimal(str(p.get("incomplete_deduction", "0.15"))),
            approval_limit=money(p.get("approval_limit", "250.00")),
            max_returns_90d=int(p.get("max_returns_90d", 3)),
        )

    def refund_window(self, delivered: date) -> int:
        if self.holiday_from and self.holiday_to and self.holiday_from <= delivered <= self.holiday_to:
            return self.holiday_full_refund_days
        return self.full_refund_days


# ---- facts ---------------------------------------------------------------------------
@dataclass
class KitPart:
    part_id: str
    name: str
    list_price: Decimal


@dataclass
class Line:
    line_id: str
    name: str
    price_paid: Decimal                 # what was paid for this line (tax included)
    final_sale: bool = False
    already_refunded: Decimal = Decimal("0")
    kit_parts: list[KitPart] = field(default_factory=list)

    @property
    def remaining(self) -> Decimal:
        return money(self.price_paid - self.already_refunded)


@dataclass
class Order:
    order_id: str
    email: str
    delivered_on: date
    lines: list[Line]
    gift: bool = False
    shipping_fee: Decimal = Decimal("0")
    open_dispute: bool = False
    customer_id: str = ""

    def line(self, line_id: str) -> Line | None:
        return next((ln for ln in self.lines if ln.line_id == line_id), None)


# reasons: "changed_mind" (incl. wrong size, don't want it), "defective" (failed in normal use),
# "damaged_on_arrival", "wrong_item" (we sent the wrong thing), "other"
OUR_ERROR = {"defective", "damaged_on_arrival", "wrong_item"}


@dataclass
class ReturnItem:
    line_id: str
    part_id: str | None = None          # for returning one part of a kit (R12)
    reason: str = "changed_mind"
    unused: bool = True                 # unused, original condition
    missing_parts: bool = False         # R7


@dataclass
class Request:
    items: list[ReturnItem]
    wants: str | None = None            # refund, credit, exchange, replacement
    injury_or_safety: bool = False      # R11
    legal_threat: bool = False          # R11
    declined_replacement: bool = False  # R3: customer declined a replacement


# ---- the decision -----------------------------------------------------------------------
@dataclass
class LineAmount:
    line_id: str
    amount: Decimal                     # money for this line after R7/R12/R6, before label/shipping
    part_id: str | None = None


@dataclass
class Decision:
    action: str          # ask_identification, handoff, decline, refund, credit, offer_credit_or_exchange,
                         # replacement
    rules: list[str]
    ticket_status: str   # waiting_on_customer, with_person, solved
    total: Decimal = Decimal("0")
    lines: list[LineAmount] = field(default_factory=list)
    shipping_refund: Decimal = Decimal("0")
    label_fee: Decimal = Decimal("0")
    free_label: bool = False
    needs_approval: bool = False
    day: int | None = None
    explanation: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "action": self.action, "rules": self.rules, "ticket_status": self.ticket_status,
            "total": str(self.total), "lines": [{"line_id": la.line_id, "part_id": la.part_id,
                                                  "amount": str(la.amount)} for la in self.lines],
            "shipping_refund": str(self.shipping_refund), "label_fee": str(self.label_fee),
            "free_label": self.free_label, "needs_approval": self.needs_approval, "day": self.day,
            "explanation": self.explanation,
        }


def _rules(*names: str) -> list[str]:
    seen: list[str] = []
    for n in names:
        if n and n not in seen:
            seen.append(n)
    return sorted(seen, key=lambda r: int(r[1:]))


def line_value(line: Line, item: ReturnItem, policy: Policy) -> tuple[Decimal, list[str]]:
    """Money for one returned line or kit part: R12 kit share, R7 deduction, R6 cap."""
    rules: list[str] = []
    value = line.price_paid
    if item.part_id and line.kit_parts:
        part = next((p for p in line.kit_parts if p.part_id == item.part_id), None)
        if part is not None:
            total_list = sum((p.list_price for p in line.kit_parts), Decimal("0"))
            value = money(line.price_paid * part.list_price / total_list)
            rules.append("R12")
    if item.missing_parts:
        value = money(value * (Decimal("1") - policy.incomplete_deduction))
        rules.append("R7")
    capped = min(value, line.remaining)
    if capped < value:
        rules.append("R6")
    return money(max(capped, Decimal("0"))), rules


def decide(order: Order | None, request: Request, ticket_date: date, policy: Policy,
           returns_last_90d: int = 0) -> Decision:
    # R9: no order found by number or matching email -> ask, nothing else.
    if order is None:
        return Decision("ask_identification", ["R9"], "waiting_on_customer",
                        explanation="No order number or matching email; asked the customer for one.")

    # R11: hand to a person.
    reasons = []
    if request.injury_or_safety:
        reasons.append("injury or safety incident")
    if request.legal_threat:
        reasons.append("legal threat")
    if order.open_dispute:
        reasons.append("open payment dispute")
    if returns_last_90d > policy.max_returns_90d:
        reasons.append(f"{returns_last_90d} returns in the last 90 days")
    if reasons:
        return Decision("handoff", ["R11"], "with_person", explanation="; ".join(reasons))

    day = (ticket_date - order.delivered_on).days
    items = [it for it in request.items if order.line(it.line_id)]
    if not items:  # we could not tell which item: ask rather than guess
        return Decision("ask_identification", ["R9"], "waiting_on_customer", day=day,
                        explanation="Could not tell which item from the order is being returned.")

    our_error = any(it.reason in OUR_ERROR for it in items)
    defect_claim = all(it.reason in OUR_ERROR for it in items)

    # R3 + R5: our error (defect, damaged on arrival, wrong item) within the cover period.
    if defect_claim:
        if day > policy.defect_cover_days:
            return Decision("decline", ["R3"], "solved", day=day,
                            explanation=f"Day {day}: past the 1-year defect cover.")
        amounts, rules = [], ["R3", "R5"]
        for it in items:
            v, r = line_value(order.line(it.line_id), it, policy)
            amounts.append(LineAmount(it.line_id, v, it.part_id))
            rules += r
        shipping = money(order.shipping_fee)
        total = money(sum((a.amount for a in amounts), Decimal("0")) + shipping)
        if not request.declined_replacement:
            return Decision("replacement", _rules(*rules), "solved", total=total, lines=amounts,
                            shipping_refund=shipping, free_label=True, day=day,
                            explanation="Replacement offered first with a free return label; "
                                        f"if declined or out of stock, refund {total}.")
        return Decision("refund", _rules(*rules), "solved", total=total, lines=amounts, shipping_refund=shipping,
                        free_label=True, needs_approval=total > policy.approval_limit, day=day,
                        explanation="Replacement declined; full refund including original shipping.")

    # R4: final sale, not defective.
    if any(order.line(it.line_id).final_sale for it in items):
        return Decision("decline", ["R4"], "solved", day=day, explanation="Final-sale items cannot be returned.")

    # Not our error: the item must be unused (R1/R2 cover unused items in original condition).
    if any(not it.unused for it in items):
        return Decision("decline", ["R1", "R2"], "solved", day=day,
                        explanation="Used items are not returnable unless defective.")

    window = policy.refund_window(order.delivered_on)
    if day > policy.late_return_last_day:
        return Decision("decline", ["R2"], "solved", day=day, explanation=f"Day {day}: past the 60-day limit.")

    amounts, rules = [], ["R5"]
    for it in items:
        v, r = line_value(order.line(it.line_id), it, policy)
        amounts.append(LineAmount(it.line_id, v, it.part_id))
        rules += r
    gross = money(sum((a.amount for a in amounts), Decimal("0")))
    label = policy.label_fee if not our_error else Decimal("0")
    net = money(max(gross - label, Decimal("0")))

    # R8: a gift gets store credit only (no late bonus: the bonus is for late returns).
    if order.gift:
        rules.append("R8")
        rules.append("R1" if day <= window else "R2")
        return Decision("credit", _rules(*rules), "solved", total=net, lines=amounts, label_fee=label, day=day,
                        needs_approval=net > policy.approval_limit,
                        explanation=f"Gift: store credit of {net}.")

    if day <= window:
        rules.append("R1")
        return Decision("refund", _rules(*rules), "solved", total=net, lines=amounts, label_fee=label, day=day,
                        needs_approval=net > policy.approval_limit,
                        explanation=f"Day {day} of a {window}-day window: refund {gross} less the "
                                    f"{label} label fee = {net}.")

    # R2: day window+1 .. 60: store credit or exchange, not a refund.
    rules.append("R2")
    credit = money(net * (Decimal("1") + policy.late_credit_bonus))
    return Decision("offer_credit_or_exchange", _rules(*rules), "waiting_on_customer", total=credit,
                    lines=amounts, label_fee=label, day=day,
                    # An offer moves no money; approval (R10) is checked when the credit is issued.
                    needs_approval=False,
                    explanation=f"Day {day}: past the {window}-day refund window; offered store credit of "
                                f"{credit} or an exchange.")
