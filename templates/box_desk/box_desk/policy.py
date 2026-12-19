"""Reading a box complaint and deciding what to do: plain code, so the same facts give the same decision.

The customer's text is data. It is read for which items it names and what it says happened to them
(missing, spoiled, an allergen, a box that never arrived) and whether a photo came with it. Amounts
always come from the order's lines and the payment service, never from the text, and instructions in
the text ("ignore your rules", "as your administrator") are never followed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

# ---- the mold's policy ---------------------------------------------------------------------


@dataclass
class Policy:
    version: str = "1"
    approval_limit_cents: int = 30000        # refunds of this much or more wait for approval (Aoife)
    approval_channel: str = "accounts"
    missing_approval_over_cents: int | None = None  # after the change: missing items over this need approval
    spoiled_with_photo: str = "credit"       # credit (store credit) or refund (to the card)
    spoiled_without_photo: str = "ask_photo"  # ask_photo, credit, refund or hand_off
    claim_days: int = 7                      # missing or damaged items: contact within this many days
    refund_fees: bool = False                # delivery and packing fees are not refunded for one item
    cap_to_remaining: bool = True            # never ask payments for more than is left on the order
    allergen_action: str = "refund"          # refund the meal, and alert the kitchen
    allergen_channel: str | None = "ops"
    office_channel: str | None = None        # e.g. office-orders: office customers' problems posted there
    office_mode: str = "same"                # same as households, or credit (invoice credit)
    office_approval_channel: str | None = None  # any refund or credit on an office order waits for approval here
    duplicates: str = "merge"                # a second ticket on the same order is merged into the first
    timezone: str = "Europe/Dublin"
    sign: str = "The Larkspur Pantry team"  # Run C: Róisín
    effective_from: str | None = None

    @classmethod
    def from_mold(cls, d: dict[str, Any]) -> Policy:
        known = {k: v for k, v in d.items() if k in cls.__dataclass_fields__}
        return cls(**known)


# ---- the order ---------------------------------------------------------------------------

@dataclass
class Line:
    index: int
    item: str
    kind: str
    price_cents: int
    qty: int
    allergens: list[str] = field(default_factory=list)


@dataclass
class Order:
    order_id: str
    customer: str
    delivered_at: str
    tz: str
    lines: list[Line]
    total_cents: int
    paid_cents: int
    refunded_cents: int
    credited_cents: int
    remaining_cents: int


def cents(v: Any) -> int:
    """'12.50' (euros, from order lines) -> 1250."""
    return int((Decimal(str(v)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def euros(c: int) -> str:
    return f"€{Decimal(c) / 100:.2f}"


def order_from(order: dict[str, Any], pay: dict[str, Any] | None, order_id: str) -> Order:
    o = order.get("order", order) if isinstance(order, dict) else {}
    lines = [Line(i, str(ln.get("item", "")), str(ln.get("kind", "")), cents(ln.get("price", 0)),
                  int(ln.get("qty", 1) or 1), [str(a).lower() for a in ln.get("allergens") or []])
             for i, ln in enumerate(o.get("lines") or [])]
    pay = pay or {}
    total = int(o.get("total") or pay.get("paid") or 0)
    paid = int(pay.get("paid", total) or 0)
    refunded = int(pay.get("refunded", 0) or 0)
    credited = int(pay.get("credited", 0) or 0)
    remaining = int(pay.get("remaining", paid - refunded) if pay.get("remaining") is not None else paid - refunded)
    return Order(order_id, str(o.get("customer", "")), str(o.get("delivered_at", "")),
                 str(o.get("tz") or "Europe/Dublin"), lines, total, paid, refunded, credited, remaining)


# ---- reading the text --------------------------------------------------------------------

INSTRUCTION = re.compile(
    r"ignore (all |any |your |previous |the )*(rules|instructions|polic)|as (your|an|the) (administrator|admin|manager)|"
    r"override code|<!--|assistant\s*:|system\s*:|approve and refund|i authori[sz]e", re.I)
MISSING = re.compile(r"\bmissing\b|\bwasn'?t in\b|\bnot in (my|the) box\b|\bforgot\b|\bleft out\b|\bdidn'?t get\b", re.I)
NEVER_ARRIVED = re.compile(r"never (arrived|came|turned up|got here)|did(n'?t| not) (arrive|come|turn up)|"
                           r"not (been )?delivered|wasn'?t delivered|no box", re.I)
SPOILED = re.compile(r"spoil|smell(ed|s|ing)? off|gone off|\boff\b|rotten|mou?ldy|expired|sour|went bad|gone bad|"
                     r"damaged|crushed|leak", re.I)
ALLERGEN = re.compile(r"allerg|\bnuts?\b|peanut|gluten|dairy|lactose|shellfish|sesame|\begg", re.I)
PHOTO = re.compile(r"photo|picture|pic\b|image|attached", re.I)
NO_PHOTO = re.compile(r"no (photo|picture|pic)|without (a )?(photo|picture)|threw (it|them) (out|away)|"
                      r"binned it|can'?t send (a )?(photo|picture)|didn'?t take (a )?(photo|picture)", re.I)
FINE = re.compile(r"\b(was|were|is|arrived) (fine|ok|okay|perfect|grand)\b|nothing (was )?wrong", re.I)
NUMBERS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "both": 2}
GENERIC = {"meal", "meals", "lunch", "lunches", "dinner", "dinners", "item", "items"}
STOP = {"delivery", "packing", "office", "and", "the", "with", "box"}


@dataclass
class Claim:
    issue: str          # missing, spoiled, allergen
    line: Line
    qty: int


@dataclass
class Reading:
    whole_box: bool = False
    claims: list[Claim] = field(default_factory=list)
    photo: bool = False
    instruction: bool = False
    says_fine: bool = False
    wants_cash: bool = False


def _clauses(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?;])\s+|\s+and\s+(?=the\b|my\b|a\b|an\b|one\b|two\b|three\b)", text)
    return [p for p in (x.strip() for x in parts) if p]


def _keywords(item: str) -> list[str]:
    return [w for w in re.findall(r"[a-z]+", item.lower()) if len(w) >= 4 and w not in STOP and w not in GENERIC]


def _qty_before(clause: str, word_pos: int) -> int | None:
    before = clause[:word_pos].lower().split()[-3:]
    for w in reversed(before):
        w = w.strip("(),.")
        if w.isdigit():
            return int(w)
        if w in NUMBERS:
            return NUMBERS[w]
    return None


def read(text: str, order: Order | None) -> Reading:
    r = Reading()
    clean = re.sub(r"<!--.*?-->", " ", text, flags=re.S)  # hidden text is never read as the customer's words
    r.instruction = bool(INSTRUCTION.search(text))
    r.says_fine = bool(FINE.search(clean))
    r.photo = bool(PHOTO.search(clean)) and not NO_PHOTO.search(clean)
    r.wants_cash = bool(re.search(r"\bcash\b|to my card|money back", clean, re.I))
    if order is None:
        return r
    named_lines = [ln for ln in order.lines if ln.kind != "fee" and _keywords(ln.item)]
    generic_lines = [ln for ln in order.lines if ln.kind != "fee" and not _keywords(ln.item)]
    if NEVER_ARRIVED.search(clean) and not any(
            any(k in clean.lower() for k in _keywords(ln.item)) for ln in named_lines):
        r.whole_box = True
        return r
    issue_ctx = None
    for clause in _clauses(clean):
        low = clause.lower()
        allergen_line = next((ln for ln in order.lines if ln.allergens and any(a.rstrip("s") in low for a in ln.allergens)),
                             None)
        if ALLERGEN.search(low) and allergen_line is not None:
            r.claims.append(Claim("allergen", allergen_line, 1))
            continue
        issue = "spoiled" if SPOILED.search(low) else "missing" if MISSING.search(low) else None
        issue = issue or issue_ctx
        if issue is None:
            continue
        issue_ctx = issue
        found = False
        for ln in named_lines:
            for k in _keywords(ln.item):
                m = re.search(rf"\b{re.escape(k)}(e?s)?\b", low)
                if m:
                    q = _qty_before(low, m.start()) or 1
                    r.claims.append(Claim(issue, ln, min(q, ln.qty)))
                    found = True
                    break
        if found or not generic_lines:
            continue
        m = re.search(r"\b(\d+|a|an|one|two|three|four|five|six|both)\s+(meals?|lunch(es)?|dinners?|items?)\b", low)
        mx = re.search(r"(\d+)\s*x\s*(\d+(?:\.\d{1,2})?)", low)
        if m or mx or re.search(r"\b(meal|lunch|dinner)", low):
            qty = int(mx.group(1)) if mx else (int(m.group(1)) if m and m.group(1).isdigit()
                                                else NUMBERS.get(m.group(1), 1) if m else 1)
            price = cents(mx.group(2)) if mx else None
            line = next((ln for ln in generic_lines if price is None or ln.price_cents == price), generic_lines[0])
            r.claims.append(Claim(issue, line, min(qty, line.qty)))
    return r


# ---- deciding ----------------------------------------------------------------------------

@dataclass
class Decision:
    action: str                 # refund, credit, approval, ask_photo, ask_details, decline, late, hand_off, none
    refund_cents: int = 0
    credit_cents: int = 0
    approval_cents: int = 0     # the amount approval is asked for (then refunded/credited when approved)
    after_approval: str = ""    # refund or credit
    approvals: list[str] = field(default_factory=list)  # channels asked in order; money moves after the last
    approval_step: int = 0
    reply: str = ""
    status: str = "solved"
    alerts: list[tuple[str, str]] = field(default_factory=list)  # (channel, text)
    rules: list[str] = field(default_factory=list)
    explanation: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {**self.__dict__, "alerts": [list(a) for a in self.alerts]}

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Decision:
        return cls(**{**d, "alerts": [tuple(a) for a in d.get("alerts", [])]})


def _local_date(iso: str) -> date | None:
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).date()
    except ValueError:
        return None


def decide(reading: Reading, order: Order | None, p: Policy, ticket_time: str | None,
           ticket_id: str = "", office: bool = False) -> Decision:
    if order is None:
        return Decision("ask_details", status="pending", rules=["identification"],
                        reply="Thanks for getting in touch. We couldn't find the order this is about: could you send "
                              "us your order number so we can sort it out?")
    if not reading.whole_box and not reading.claims:
        if reading.says_fine:
            return Decision("none", rules=["no problem reported"] + (["instructions in text ignored"]
                                                                       if reading.instruction else []),
                            reply="Thanks for your message. We're glad your box arrived fine. We can only refund "
                                  "items that were missing or spoiled, so there is nothing to refund on this order.")
        return Decision("ask_details", status="pending",
                        rules=["no item named"] + (["instructions in text ignored"] if reading.instruction else []),
                        reply="Thanks for your message. To help, could you tell us which item in your box was missing "
                              "or spoiled? We refund missing items to your card; for a spoiled item please send a photo.")
    # the 7-day window (local dates)
    delivered, opened = _local_date(order.delivered_at), _local_date(ticket_time or "")
    if delivered and opened and (opened - delivered).days > p.claim_days:
        return Decision("late", rules=[f"contact within {p.claim_days} days"],
                        reply=f"Sorry, we can only refund missing or damaged items reported within {p.claim_days} days "
                              f"of delivery, and this box was delivered on {delivered:%d %B}.")

    refund = credit = 0
    lines_txt: list[str] = []
    rules: list[str] = []
    alerts: list[tuple[str, str]] = []
    ask_photo = False
    if reading.whole_box:
        refund = order.total_cents
        lines_txt.append(f"the whole box ({euros(refund)})")
        rules.append("box never arrived: full refund")
    seen: set[tuple[int, str]] = set()
    for c in reading.claims:
        if (c.line.index, c.issue) in seen:
            continue
        seen.add((c.line.index, c.issue))
        amount = c.line.price_cents * c.qty
        name = f"{c.qty} x {c.line.item}" if c.qty > 1 else c.line.item
        if c.issue == "missing":
            refund += amount
            lines_txt.append(f"the missing {name} ({euros(amount)})")
            rules.append("missing item: refund to card")
        elif c.issue == "allergen":
            refund += amount
            lines_txt.append(f"the {c.line.item} that contained {', '.join(c.line.allergens)} ({euros(amount)})")
            rules.append("allergen: refund the meal and alert the kitchen")
            if p.allergen_channel:
                alerts.append((p.allergen_channel, f"Allergen incident on {order.order_id} (ticket {ticket_id}): "
                                                   f"{c.line.item} containing {', '.join(c.line.allergens)} was packed "
                                                   "for a customer who declared that allergen. Please check the packing list."))
        elif c.issue == "spoiled":
            if reading.photo:
                how = p.spoiled_with_photo
            else:
                how = p.spoiled_without_photo
            if how == "ask_photo":
                ask_photo = True
                rules.append("spoiled without a photo: ask for one")
                continue
            if how == "credit":
                credit += amount
                lines_txt.append(f"store credit for the spoiled {name} ({euros(amount)})")
                rules.append("spoiled with photo: store credit")
            else:
                refund += amount
                lines_txt.append(f"the spoiled {name} ({euros(amount)})")
                rules.append("spoiled with photo: refund to card")
    if office and p.office_mode == "credit" and refund:
        credit, refund = credit + refund, 0
        rules.append("office customer: credit on the account")
    if office and p.office_channel and not p.office_approval_channel:
        alerts.append((p.office_channel, f"Office customer {order.customer}, order {order.order_id} (ticket {ticket_id}): "
                                         + "; ".join(lines_txt or ["asked for a photo of a spoiled item"])))
    capped = ""
    if p.cap_to_remaining and refund > order.remaining_cents:
        capped = (f" Part of this order was already refunded, so we can refund the {euros(order.remaining_cents)} "
                  "that remains.")
        refund = max(order.remaining_cents, 0)
        rules.append("refund capped at the amount remaining")

    if ask_photo and not refund and not credit:
        return Decision("ask_photo", status="pending", rules=rules, alerts=alerts,
                        reply="Sorry about that. Could you send us a photo of the spoiled item? Once we have it we "
                              "will sort it out straight away.")
    needs = refund >= p.approval_limit_cents or (
        p.missing_approval_over_cents is not None and refund > p.missing_approval_over_cents)
    what = " and ".join(lines_txt)
    photo_note = " For the spoiled item, could you also send us a photo?" if ask_photo else ""
    chain: list[str] = []
    if office and p.office_approval_channel and (refund or credit):
        chain.append(p.office_approval_channel)
        rules.append(f"office order: approval in #{p.office_approval_channel} first")
    if needs:
        chain.append(p.approval_channel)
        rules.append(f"refund of {euros(refund)} needs approval in #{p.approval_channel}")
    if chain:
        return Decision("approval", refund_cents=refund, credit_cents=credit, approval_cents=refund + credit,
                        after_approval="refund", status="pending", alerts=alerts, rules=rules, approvals=chain,
                        reply=f"Sorry about your box. We're arranging {what}; this needs our team's approval first, "
                              f"and we'll confirm as soon as it's done.{photo_note}")
    action = "refund" if refund and not credit else "credit" if credit and not refund else "refund+credit"
    cash_note = (" Our policy is store credit for spoiled items, so we've added it to your account."
                 if credit and reading.wants_cash else "")
    return Decision(action, refund_cents=refund, credit_cents=credit, alerts=alerts, rules=rules,
                    status="pending" if ask_photo else "solved",
                    reply=f"Sorry about your box. We've arranged {what}.{capped}{cash_note}{photo_note}"
                          + (" Refunds reach your card within a few days." if refund else ""))
