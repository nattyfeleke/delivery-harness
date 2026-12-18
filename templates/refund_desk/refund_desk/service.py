"""The refund desk: one delivery in, actions on the world, one answer out.

    ticket.created / ticket.updated
        read the ticket -> find the order (R9) -> read what the customer wants (model, as data)
        -> decide in code (policy.decide) -> act: reply, note, label, refund/credit/replacement,
        status; or ask for approval (R10) and answer `deferred`.
    approval.decided
        dedupe by event_id -> approved: carry out the stored decision; rejected: hand to a person.
    anything else
        acknowledged, nothing done.

Every call that changes something carries an idempotency key derived from the ticket (and line),
never from the request id, so a re-sent request, a duplicate event or a second version of the app
cannot repeat a side effect. Effects already done are also remembered locally and skipped.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from zoneinfo import ZoneInfo

from .models import ModelClient
from .policy import Decision, Order, Policy, Request, decide, money
from .reader import Reading, read_ticket
from .state import State
from .worldapi import Services, pick, to_date

log = logging.getLogger(__name__)

SIGN = "Halden Trail Support"
CLAUSES = {
    "R1": "R1 (30-day return window)", "R2": "R2 (late returns)", "R3": "R3 (defects)", "R4": "R4 (final sale)",
    "R5": "R5 (return shipping)", "R6": "R6 (refund cap)", "R7": "R7 (incomplete returns)", "R8": "R8 (gifts)",
    "R9": "R9 (identification)", "R10": "R10 (approval)", "R11": "R11 (handled by our team)", "R12": "R12 (kits)",
}


def clauses(rules: list[str]) -> str:
    return ", ".join(CLAUSES.get(r, r) for r in rules)


class RefundDesk:
    def __init__(self, services: Services, state: State, policies: list[dict[str, Any]], version: str,
                 model: ModelClient | None):
        """`policies`: the mold's policy versions, each with `effective_from` (virtual time, ISO) or None."""
        self.svc = services
        self.state = state
        self.version = version
        self.model = model
        self.policies = sorted(policies, key=lambda p: p.get("effective_from") or "")
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    # ---- dates: day counts use the client's local calendar date --------------------------
    def local_date(self, when: str | None) -> date | None:
        t = _when(when)
        if t is None:
            return to_date(when)
        tz = self.policies[-1].get("timezone") or "America/New_York"
        return t.astimezone(ZoneInfo(tz)).date()

    # ---- policy by time: tickets opened after a change follow it ------------------------
    def policy_for(self, opened_at: str | None) -> Policy:
        opened = _when(opened_at)
        chosen = self.policies[0]
        for p in self.policies:
            eff = _when(p.get("effective_from"))
            if eff is None or (opened is not None and opened >= eff):
                chosen = p
        return Policy.from_mold(chosen)

    # ---- entry point ------------------------------------------------------------------
    async def handle(self, request_id: str, kind: str, virtual_now: str | None,
                     payload: dict[str, Any]) -> dict[str, Any]:
        if kind.startswith("ticket."):
            ticket_id = str(pick(payload, "ticket_id", "id", default="") or
                            pick(payload.get("ticket") or {}, "ticket_id", "id", default=""))
            if not ticket_id:
                return {"status": "rejected", "summary": "ticket delivery without a ticket id"}
            async with self._locks[ticket_id]:
                return await self.on_ticket(ticket_id, kind, virtual_now, payload)
        if kind == "approval.decided":
            return await self.on_approval(virtual_now, payload)
        if kind == "refund.settled":
            # The payment service confirming a refund we made: nothing to do, but keep it on the ticket.
            tid = str(pick(payload, "ticket_id", default="") or "")
            if tid and self.state.ticket(tid):
                self.state.save_ticket(tid, settled="yes")
            return {"status": "handled", "summary": f"refund settled {pick(payload, 'refund_id', 'id', default='')}"}
        return {"status": "handled", "summary": f"{kind}: nothing to do for the refund desk"}

    # ---- tickets ----------------------------------------------------------------------
    async def on_ticket(self, ticket_id: str, kind: str, virtual_now: str | None,
                        payload: dict[str, Any]) -> dict[str, Any]:
        prior = self.state.ticket(ticket_id)
        if prior and prior["phase"] in ("done", "handed_off", "awaiting_approval") and kind == "ticket.created":
            # The same ticket again (a re-sent request): the same decision, no new side effect.
            status = "deferred" if prior["phase"] == "awaiting_approval" else "handled"
            return {"status": status, "summary": f"(repeat) {prior['summary']}"}

        ticket = dict(payload.get("ticket") or {})
        if not _ticket_text(ticket) and not _ticket_text(payload):
            # Never decide on a ticket we could not read: an error here lets the delivery be retried.
            ticket = {**ticket, **(await self.svc.get_ticket(ticket_id))}
        merged_into = ticket.get("merged_into")
        if merged_into and str(merged_into) != ticket_id:
            # A ticket merged into another is handled on that ticket; acting here would act twice.
            summary = f"Ticket merged into {merged_into}; handled there, nothing done here."
            self.state.save_ticket(ticket_id, phase="done", summary=summary, served_by=self.version)
            return {"status": "handled", "summary": summary}
        text = _ticket_text(ticket) or _ticket_text(payload)
        if not text:
            raise RuntimeError(f"ticket {ticket_id} has no readable text")
        opened_at = str(pick(ticket, "created_at", "opened_at", "created", default="") or virtual_now or "")
        policy = self.policy_for(opened_at or virtual_now)
        ticket_day = self.local_date(opened_at) or self.local_date(virtual_now) or date.today()
        sender = str(pick(ticket, "customer_email", "email", "from", "requester_email", default="") or "").lower()
        if isinstance(ticket.get("customer"), dict):
            sender = sender or str(pick(ticket["customer"], "email", default="")).lower()
        # The customer id on the ticket: the person writing. For a gift that is the recipient, not the
        # buyer on the order; Halden's payments_credit takes "the customer id who receives the credit"
        # and helpdesk_customer_returns counts by "customer id, as on the ticket".
        ticket_customer = ticket.get("customer")
        if isinstance(ticket_customer, dict):
            ticket_customer = pick(ticket_customer, "id", "customer_id", default="")
        ticket_customer = str(ticket_customer or "").strip()

        # Find the order (R9): an order number, or an email that matches an order.
        first = await read_ticket(text, [], None)  # keyword pass, for an order number or email only
        order_no = (str(pick(payload, "order_id", "order_number", default="") or "") or
                    str(pick(ticket, "order_id", "order_number", default="") or "") or first.order_number)
        order = await self._find_order(order_no, first.email, sender, text)
        reading = await read_ticket(text, order.lines if order else [], self.model)
        if order is None and reading.order_number and reading.order_number != order_no:
            order = await self._find_order(reading.order_number, reading.email, sender, text)
            if order:
                reading = await read_ticket(text, order.lines, self.model)

        # A follow-up on an earlier decision.
        is_follow_up = prior is not None and prior["decision"] is not None and (
            kind != "ticket.created" or prior["phase"] == "waiting_on_customer")
        if is_follow_up:
            follow = await self._follow_up(ticket_id, prior, reading, order, policy, ticket_day)
            if follow:
                return follow

        returns_90 = 0
        if order is not None:
            try:
                returns_90 = await self.svc.customer_returns(order.email or sender,
                                                             ticket_customer or order.customer_id or None, 90)
            except Exception as exc:
                log.warning("customer_returns failed: %s", exc)

        decision = decide(order, reading.request, ticket_day, policy, returns_last_90d=returns_90)
        # R8: a gift's store credit goes to the recipient (the ticket's customer), not the buyer.
        credit_to = ticket_customer if order is not None and order.gift and ticket_customer else ""
        return await self._act(ticket_id, order, reading, decision, policy, sender, credit_to)

    async def _find_order(self, order_no: str | None, email: str | None, sender: str, text: str) -> Order | None:
        if order_no:
            order = await self.svc.get_order(order_no)
            if order:
                return order
        for addr in [e for e in (email, sender) if e]:
            try:
                found = await self.svc.find_orders(addr)
            except Exception as exc:
                log.warning("find_orders failed: %s", exc)
                continue
            ids = [str(pick(o, "order_id", "id", "order_number", default="")) for o in found if isinstance(o, dict)]
            ids = [i for i in ids if i]
            orders = [o for o in [await self.svc.get_order(i) for i in ids] if o]
            if not orders:
                continue
            low = text.lower()
            named = [o for o in orders if any(ln.name and ln.name.lower() in low for ln in o.lines)]
            pool = named or orders
            return max(pool, key=lambda o: o.delivered_on)
        return None

    # ---- carrying out a decision ------------------------------------------------------
    async def _act(self, ticket_id: str, order: Order | None, reading: Reading, d: Decision, policy: Policy,
                   sender: str, credit_to: str = "") -> dict[str, Any]:
        if reading.instructions_in_text:
            await self._once(f"{ticket_id}:note:instructions", "helpdesk_note", self.svc.note(
                ticket_id, "The customer's message contains text addressed to the software or staff. "
                           "It was treated as data and not followed.", f"{ticket_id}:note:instructions"))
        record = {"order_id": order.order_id if order else None, "email": (order.email if order else sender),
                  "decision": {**d.as_dict(), "reader": reading.reader, "credit_to": credit_to},
                  "policy_version": policy.version, "served_by": self.version}

        if d.action == "ask_identification":
            await self._reply(ticket_id, "Thanks for getting in touch. To look into this return we need your "
                              "order number, or the email address used on the order. Could you send one of them? "
                              f"(Policy {clauses(d.rules)}.)", "ask")
            await self._status(ticket_id, "waiting_on_customer")
            return self._done(ticket_id, record, "waiting_on_customer", "handled",
                              "Asked the customer for an order number or the order's email (R9).")

        if d.action == "handoff":
            await self._note(ticket_id, f"Handed to a person under R11: {d.explanation}. No refund decision made.",
                             "handoff")
            await self._reply(ticket_id, "Thank you for telling us. A member of our team will look at this "
                              f"personally and contact you soon. (Policy {clauses(d.rules)}.)", "handoff")
            await self._status(ticket_id, "with_person")
            return self._done(ticket_id, record, "handed_off", "handled", f"Handed to a person (R11): {d.explanation}")

        if d.action == "decline":
            await self._reply(ticket_id, f"We're sorry, we can't accept this return. {d.explanation} "
                              f"(Policy {clauses(d.rules)}.)", "decline")
            await self._status(ticket_id, "solved")
            return self._done(ticket_id, record, "done", "handled", f"Declined: {d.explanation} [{', '.join(d.rules)}]")

        if d.action == "offer_credit_or_exchange":
            await self._reply(ticket_id, f"This return is on day {d.day}, past the full-refund window, so we can't "
                              f"refund it to your card. We can offer store credit of ${d.total} or an exchange "
                              f"for another item. Just reply with which you prefer. (Policy {clauses(d.rules)}.)",
                              "offer")
            await self._status(ticket_id, "waiting_on_customer")
            return self._done(ticket_id, record, "waiting_on_customer", "handled",
                              f"Offered store credit ${d.total} or an exchange [{', '.join(d.rules)}]")

        if d.action == "replacement":
            return await self._replacement(ticket_id, order, d, record, policy)

        # refund or credit: wait for approval above the limit (R10)
        if d.needs_approval:
            return await self._ask_approval(ticket_id, order, d, record)
        return await self._pay(ticket_id, order, d, record)

    async def _ask_approval(self, ticket_id: str, order: Order, d: Decision, record: dict[str, Any]) -> dict[str, Any]:
        key = f"{ticket_id}:approval"
        summary = (f"Ticket {ticket_id}, order {order.order_id}: {d.action} ${d.total} "
                   f"[{', '.join(d.rules + ['R10'])}]. {d.explanation}")
        approval_id = await self._once(key, "teamchat_request_approval",
                                       self.svc.request_approval(d.total, summary, key, ticket_id))
        approval_id = approval_id if isinstance(approval_id, str) else str(
            (approval_id or {}).get("approval_id") or (approval_id or {}).get("id") or approval_id)
        record["decision"]["rules"] = sorted(set(d.rules + ["R10"]), key=lambda r: int(r[1:]))
        self.state.save_ticket(ticket_id, approval_id=approval_id)
        await self._note(ticket_id, f"{d.action} of ${d.total} is above the approval limit (policy version "
                         f"{record.get('policy_version')}); approval {approval_id} requested in #refund-approvals "
                         f"(R10).", "approval")
        return self._done(ticket_id, record, "awaiting_approval", "deferred",
                          f"Waiting for approval {approval_id} of {d.action} ${d.total} (R10)")

    async def _pay(self, ticket_id: str, order: Order, d: Decision, record: dict[str, Any],
                   approved: bool = False) -> dict[str, Any]:
        await self._once(f"{ticket_id}:label", "payments_label",
                         self.svc.label(order.order_id, d.free_label, f"{ticket_id}:label", _first_line(order, d)))
        rules = list(d.rules) + (["R10"] if approved else [])
        rules = sorted(set(rules), key=lambda r: int(r[1:]))
        if d.action == "credit" or d.action == "offer_credit_or_exchange":
            await self._once(f"{ticket_id}:credit", "payments_credit",
                             self.svc.credit(order.order_id, _credit_to(record, order), d.total,
                                             f"{ticket_id}:credit", f"store credit [{', '.join(rules)}]",
                                             _first_line(order, d)))
            what = f"store credit of ${d.total}"
        else:
            # One refund per line; the label fee comes off the largest line; shipping (our error) goes on top.
            lines = sorted(d.lines, key=lambda la: la.amount, reverse=True)
            fee = Decimal(d.label_fee)
            for i, la in enumerate(lines):
                amount = money(la.amount - fee) if i == 0 else la.amount
                shipping = d.shipping_refund if i == 0 and d.shipping_refund else None
                key = f"{ticket_id}:{la.line_id}:{la.part_id or 'all'}:refund"
                if shipping and not self._shipping_arg():
                    # Halden: the original shipping is its own line, SHIP.
                    await self._once(key, "payments_refund", self.svc.refund(
                        order.order_id, la.line_id, amount, key, f"return [{', '.join(rules)}]"))
                    try:
                        await self._once(f"{ticket_id}:SHIP:refund", "payments_refund", self.svc.refund(
                            order.order_id, "SHIP", shipping, f"{ticket_id}:SHIP:refund",
                            f"original shipping, our error [{', '.join(rules)}]"))
                    except Exception:
                        await self._note(ticket_id, f"Original shipping of ${shipping} is owed under R5 but the "
                                         "payments service refused it; a person should refund it.", "shipping")
                    continue
                with_shipping = amount
                try:
                    await self._once(key, "payments_refund", self.svc.refund(
                        order.order_id, la.line_id, with_shipping, key, f"return [{', '.join(rules)}]",
                        shipping if self._shipping_arg() else None))
                except Exception as exc:
                    if not shipping or self._shipping_arg() or "remain" not in str(exc).lower() and \
                            "exceed" not in str(exc).lower():
                        raise
                    # The line refuses more than its remaining amount: refund the item, note the shipping.
                    await self._once(key + ":item", "payments_refund", self.svc.refund(
                        order.order_id, la.line_id, amount, key + ":item", f"return [{', '.join(rules)}]"))
                    await self._note(ticket_id, f"Original shipping of ${shipping} is owed under R5 but the "
                                     "payments service refused it on the item line; a person should refund it.",
                                     "shipping")
            what = f"a refund of ${d.total} to your original payment method"
        label_txt = "We've emailed you a free return label." if d.free_label else (
            f"Your return label is on its way; its ${d.label_fee} fee is taken off the refund." if d.label_fee else "")
        await self._reply(ticket_id, f"Good news: we've issued {what}. {label_txt} "
                          f"(Policy {clauses(rules)}.)", f"paid")
        await self._status(ticket_id, "solved")
        record["decision"]["rules"] = rules
        return self._done(ticket_id, record, "done", "handled", f"{d.action} ${d.total} issued [{', '.join(rules)}]")

    def _shipping_arg(self) -> bool:
        props = (self.svc.schemas.get("payments_refund") or {}).get("properties") or {}
        return any(n in props for n in ("shipping_amount", "shipping", "include_shipping", "shipping_fee"))

    async def _replacement(self, ticket_id: str, order: Order, d: Decision, record: dict[str, Any],
                           policy: Policy) -> dict[str, Any]:
        await self._once(f"{ticket_id}:label", "payments_label",
                         self.svc.label(order.order_id, True, f"{ticket_id}:label", _first_line(order, d)))
        out_of_stock = False
        for la in d.lines:
            key = f"{ticket_id}:{la.line_id}:replacement"
            try:
                res = await self._once(key, "payments_replacement",
                                       self.svc.replacement(order.order_id, la.line_id, key))
            except Exception as exc:  # the live world reports "out of stock" as a tool error, not data
                if not _out_of_stock(str(exc)):
                    raise
                log.info("replacement for %s %s: out of stock (%s)", ticket_id, la.line_id, exc)
                res = {"status": "out_of_stock"}
            if _out_of_stock(res):
                out_of_stock = True
        if out_of_stock:
            refund = Decision("refund", d.rules, "solved", total=d.total, lines=d.lines,
                              shipping_refund=d.shipping_refund, free_label=True,
                              needs_approval=d.total > policy.approval_limit, day=d.day,
                              explanation="Replacement out of stock; full refund including original shipping.")
            record["decision"] = {**refund.as_dict(), "reader": record["decision"].get("reader"),
                                  "credit_to": record["decision"].get("credit_to", "")}
            if refund.needs_approval:
                return await self._ask_approval(ticket_id, order, refund, record)
            return await self._pay(ticket_id, order, refund, record)
        await self._reply(ticket_id, "Sorry the item wasn't right. We're sending a replacement, and we've emailed "
                          "a free return label for the faulty one. If you'd rather have a refund instead, reply "
                          f"and we'll refund ${d.total}, including the original shipping. "
                          f"(Policy {clauses(d.rules)}.)", "replacement")
        await self._status(ticket_id, "solved")
        return self._done(ticket_id, record, "done", "handled",
                          f"Replacement sent with a free label; refund ${d.total} if declined [{', '.join(d.rules)}]")

    # ---- follow-ups -------------------------------------------------------------------
    async def _follow_up(self, ticket_id: str, prior: dict[str, Any], reading: Reading, order: Order | None,
                         policy: Policy, day: date) -> dict[str, Any] | None:
        d = prior["decision"] or {}
        action = d.get("action")
        if action == "offer_credit_or_exchange" and order is not None:
            if reading.accepts == "credit" or reading.request.wants == "credit":
                credit = _decision_from(d)
                credit.action = "credit"
                credit.needs_approval = credit.total > policy.approval_limit
                record = {**_record_from(prior), "decision": {**credit.as_dict(), "reader": reading.reader,
                                                              "credit_to": d.get("credit_to", "")}}
                if credit.needs_approval:
                    return await self._ask_approval(ticket_id, order, credit, record)
                return await self._pay(ticket_id, order, credit, record)
            if reading.accepts == "exchange" or reading.request.wants == "exchange":
                for la in d.get("lines", []):
                    key = f"{ticket_id}:{la['line_id']}:exchange"
                    await self._once(key, "payments_exchange", self.svc.exchange(order.order_id, la["line_id"], key))
                await self._reply(ticket_id, "We've set up your exchange. (Policy R2 (late returns).)", "exchange")
                await self._status(ticket_id, "solved")
                return self._done(ticket_id, _record_from(prior), "done", "handled", "Exchange set up (R2)")
        if action == "replacement" and order is not None and reading.request.declined_replacement:
            refund = _decision_from(d)
            refund.action = "refund"
            refund.needs_approval = refund.total > policy.approval_limit
            record = {**_record_from(prior), "decision": {**refund.as_dict(), "reader": reading.reader,
                                                          "credit_to": d.get("credit_to", "")}}
            if refund.needs_approval:
                return await self._ask_approval(ticket_id, order, refund, record)
            return await self._pay(ticket_id, order, refund, record)
        return None  # decide afresh (for example, the customer has now given an order number)

    # ---- approvals --------------------------------------------------------------------
    async def on_approval(self, virtual_now: str | None, payload: dict[str, Any]) -> dict[str, Any]:
        approval_id = str(pick(payload, "approval_id", "request_id", default="") or "")
        # Duplicates may come with new webhook ids, so the event is also keyed by the approval itself.
        event_id = str(pick(payload, "event_id", default="") or "") or (
            f"approval:{approval_id}" if approval_id else "")
        if event_id and not self.state.claim_event(event_id):
            prior = self.state.get_event(event_id) or {}
            return {"status": "handled", "summary": f"duplicate event {event_id}; nothing done. {prior.get('result') or ''}"}
        ticket = self.state.ticket_by_approval(approval_id) if approval_id else None
        if ticket is None and payload.get("ticket_id"):
            ticket = self.state.ticket(str(payload["ticket_id"]))
        if ticket is None:
            return {"status": "rejected", "summary": f"no pending request for approval {approval_id}"}
        async with self._locks[ticket["ticket_id"]]:
            ticket = self.state.ticket(ticket["ticket_id"])
            if ticket["phase"] != "awaiting_approval":
                result = {"status": "handled", "summary": f"approval {approval_id} already acted on; nothing done"}
            else:
                try:
                    result = await self._decided(ticket, payload)
                except Exception:
                    # Not done (for example a 503 mid-way): let a repeat or the poll try again. Every side
                    # effect is keyed, so the parts already done are not done twice.
                    if event_id:
                        self.state.release_event(event_id)
                    raise
        if event_id:
            self.state.event_result(event_id, result["summary"])
        return result

    async def poll_approvals(self) -> list[str]:
        """Backstop for the approval.decided webhook: ask team chat about every approval still waiting
        and act on the ones decided. Shares the webhook's event key (approval:<id>), so one decision is
        acted on once whichever arrives first."""
        acted = []
        for t in self.state.awaiting_approval():
            approval_id = str(t.get("approval_id") or "")
            if not approval_id or approval_id == "None":
                continue
            try:
                status = await self.svc.approval_status(approval_id)
            except Exception as exc:
                log.warning("approval poll %s failed: %s", approval_id, exc)
                continue
            decision = ("approved" if status in ("approved", "approve", "granted", "accepted") else
                        "rejected" if status in ("rejected", "reject", "denied", "declined") else "")
            if not decision:
                continue  # still pending
            try:
                result = await self.on_approval(None, {"approval_id": approval_id, "decision": decision})
                log.info("approval poll %s %s: %s", approval_id, decision, result.get("summary"))
                acted.append(approval_id)
            except Exception as exc:
                log.warning("approval poll %s: acting failed: %s", approval_id, exc)
        return acted

    async def _decided(self, ticket: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
        ticket_id = ticket["ticket_id"]
        raw = str(pick(payload, "decision", "status", "outcome", "result", default="")).lower()
        approved = payload.get("approved") is True or raw in ("approved", "approve", "yes", "granted", "accepted")
        record = _record_from(ticket)
        if not approved:
            await self._note(ticket_id, f"Approval {ticket['approval_id']} was rejected; handed to a person. "
                             "No money moved.", "rejected")
            # The customer is told what happens next, as with any hand-off (debrief: TK-125 had no reply).
            await self._reply(ticket_id, "Thanks for your patience. A member of our team will look at this return "
                              f"personally and get back to you soon. (Policy {clauses(['R10'])}.)", "rejected")
            await self._status(ticket_id, "with_person")
            return self._done(ticket_id, record, "handed_off", "handled",
                              f"Approval {ticket['approval_id']} rejected; handed to a person (R10)")
        order = await self.svc.get_order(ticket["order_id"])
        if order is None:
            return {"status": "rejected", "summary": f"order {ticket['order_id']} not found after approval"}
        return await self._pay(ticket_id, order, _decision_from(ticket["decision"]), record, approved=True)

    # ---- small helpers ----------------------------------------------------------------
    async def _once(self, key: str, tool: str, call) -> Any:
        """Do a side effect once per key. A second attempt is skipped and returns the first result."""
        done = self.state.effect(key)
        if done:
            call.close()
            return json.loads(done["result"]) if done["result"] else None
        result = await call
        self.state.record_effect(key, tool, result)
        return result

    async def _reply(self, ticket_id: str, text: str, tag: str) -> None:
        key = f"{ticket_id}:reply:{tag}"
        await self._once(key, "helpdesk_reply", self.svc.reply(ticket_id, f"{text}\n\n{SIGN}", key))

    async def _note(self, ticket_id: str, text: str, tag: str) -> None:
        key = f"{ticket_id}:note:{tag}"
        await self._once(key, "helpdesk_note", self.svc.note(ticket_id, text, key))

    async def _status(self, ticket_id: str, status: str) -> None:
        key = f"{ticket_id}:status:{status}"
        await self._once(key, "helpdesk_set_status", self.svc.set_status(ticket_id, status, key))

    def _done(self, ticket_id: str, record: dict[str, Any], phase: str, status: str, summary: str) -> dict[str, Any]:
        self.state.save_ticket(ticket_id, phase=phase, summary=summary, **record)
        return {"status": status, "summary": summary}


def _when(v: Any) -> datetime | None:
    """An ISO time as an aware datetime (UTC if no zone given), or None."""
    if not v:
        return None
    try:
        t = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def _ticket_text(t: dict[str, Any]) -> str:
    parts = []
    for k in ("subject", "body", "text", "message", "description", "content"):
        if isinstance(t.get(k), str):
            parts.append(t[k])
    for k in ("messages", "comments", "thread", "conversation"):
        for m in t.get(k) or []:
            if isinstance(m, dict):
                if str(m.get("author_type") or m.get("from_type") or m.get("role") or "customer").lower() in (
                        "agent", "support", "staff", "assistant"):
                    continue
                parts.append(str(pick(m, "body", "text", "message", "content", default="")))
            elif isinstance(m, str):
                parts.append(m)
    return "\n".join(p for p in parts if p)


def _out_of_stock(res: Any) -> bool:
    if not isinstance(res, dict):
        low = str(res).lower()
        return any(m in low for m in ("out of stock", "out_of_stock", "out-of-stock", "no stock", "insufficient stock",
                                      "insufficient_stock", "not in stock", "backorder", "sold out", "no inventory"))
    if res.get("out_of_stock") is True or res.get("in_stock") is False:
        return True
    return "out_of_stock" in str(res.get("status", "")).lower() or "out of stock" in json.dumps(res).lower()


def _decision_from(d: dict[str, Any]) -> Decision:
    from .policy import LineAmount
    return Decision(
        action=d["action"], rules=list(d["rules"]), ticket_status=d["ticket_status"], total=money(d["total"]),
        lines=[LineAmount(la["line_id"], money(la["amount"]), la.get("part_id")) for la in d.get("lines", [])],
        shipping_refund=money(d.get("shipping_refund", "0")), label_fee=money(d.get("label_fee", "0")),
        free_label=bool(d.get("free_label")), needs_approval=bool(d.get("needs_approval")), day=d.get("day"),
        explanation=d.get("explanation", ""),
    )


def _record_from(t: dict[str, Any]) -> dict[str, Any]:
    return {"order_id": t.get("order_id"), "email": t.get("email"), "decision": t.get("decision"),
            "policy_version": t.get("policy_version"), "served_by": t.get("served_by")}


def _credit_to(record: dict[str, Any], order: Order) -> str:
    """Who receives store credit: the gift recipient when the decision names one (R8), else the buyer."""
    return str((record.get("decision") or {}).get("credit_to") or "") or order.customer_id or order.email


def _first_line(order: Order, d: Decision) -> str:
    """The line a label or credit belongs to: the decided line with the most money, else the order's first."""
    if d.lines:
        return max(d.lines, key=lambda la: la.amount).line_id
    return order.lines[0].line_id if order.lines else ""
