"""The box desk: one delivery in, actions on Larkspur Pantry's systems, one answer out.

    ticket.created          read the ticket, the order and its payments -> policy.read / policy.decide
                            -> act (alert, refund, credit, or ask approval; reply; status) or merge a
                            duplicate into the first ticket on the same order.
    approval.decided        once per approval id -> approved: refund; rejected: tell the customer, hand over.
    refund.settled          acknowledged.
    schedule.packing_report file the week's packing report once.

Every call that changes something carries an idempotency key made from the ticket (never the request
id), and effects already done are remembered locally, so a re-sent request, a duplicate decision or a
second version of the app never repeats a side effect.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from .policy import Decision, Order, Policy, decide, euros, order_from, read
from .state import State
from .world import WorldClient

log = logging.getLogger(__name__)

SUBSCRIPTION_KINDS = {"skip", "pause", "cancel", "address", "swap", "missing-item", "resume"}


def _when(v: Any) -> datetime | None:
    if not v:
        return None
    try:
        t = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=UTC)


class BoxDesk:
    def __init__(self, world: WorldClient, state: State, policies: list[dict[str, Any]], version: str):
        self.world = world
        self.state = state
        self.version = version
        self.policies = sorted(policies, key=lambda p: p.get("effective_from") or "")
        self._locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)

    def policy_for(self, when: str | None) -> Policy:
        t = _when(when)
        chosen = self.policies[0] if self.policies else {}
        for p in self.policies:
            eff = _when(p.get("effective_from"))
            if eff is None or (t is not None and t >= eff):
                chosen = p
        return Policy.from_mold(chosen)

    # ---- entry -----------------------------------------------------------------------------
    async def handle(self, request_id: str, kind: str, virtual_now: str | None,
                     payload: dict[str, Any]) -> dict[str, Any]:
        if kind.startswith("ticket."):
            tid = str(payload.get("ticket_id") or "")
            if not tid:
                return {"status": "rejected", "summary": "ticket delivery without a ticket id"}
            # One lock per order: a duplicate ticket on the same order waits for the first.
            async with self._locks[f"order:{payload.get('order_id') or tid}"]:
                return await self.on_ticket(tid, virtual_now, payload)
        if kind == "approval.decided":
            return await self.on_approval(payload)
        if kind == "refund.settled":
            return {"status": "handled", "summary": f"refund {payload.get('refund_id', '')} settled"}
        if kind.startswith("schedule."):
            return await self.on_schedule(kind, virtual_now, payload)
        return {"status": "handled", "summary": f"{kind}: nothing to do"}

    # ---- tickets ---------------------------------------------------------------------------
    async def on_ticket(self, tid: str, virtual_now: str | None, payload: dict[str, Any]) -> dict[str, Any]:
        prior = self.state.ticket(tid)
        if prior and prior["phase"] != "failed":
            status = "deferred" if prior["phase"] == "awaiting_approval" else "handled"
            return {"status": status, "summary": f"(repeat) {prior['summary']}"}
        got = await self.world.call("helpdesk_get_ticket", {"ticket_id": tid})
        ticket = got.get("ticket") or {}
        text = str(got.get("text") or ticket.get("text") or "")
        order_id = str(payload.get("order_id") or ticket.get("order_id") or "")
        tkind = str(ticket.get("kind") or "message")
        if got.get("merged_into"):
            return self._done(tid, order_id, "done", "handled", f"merged into {got['merged_into']}; handled there")
        if tkind in SUBSCRIPTION_KINDS:
            self.state.saw(tid, tkind, order_id, virtual_now or "")
            return self._done(tid, order_id, "done", "handled", f"{tkind} request recorded for the team; no money moves")

        p = self.policy_for(virtual_now)
        # A second ticket on an order already being handled: merge it into the first, act once.
        if p.duplicates == "merge" and order_id:
            first = next((t for t in self.state.tickets_for_order(order_id)
                          if t["ticket_id"] != tid and t["phase"] in ("done", "awaiting_approval", "waiting")), None)
            if first:
                key = f"{tid}:merge"
                await self._once(key, "helpdesk_merge", lambda: self.world.call(
                    "helpdesk_merge", {"ticket_id": tid, "into_ticket_id": first["ticket_id"], "idempotency_key": key}))
                self.state.saw(tid, "duplicate", order_id, virtual_now or "")
                return self._done(tid, order_id, "done", "handled",
                                  f"duplicate of {first['ticket_id']} on {order_id}: merged; nothing paid twice")

        order = await self._order(order_id) if order_id else None
        reading = read(text, order)
        office = bool(order and order.customer.startswith("office")) or str(ticket.get("customer", "")).startswith("office")
        d = decide(reading, order, p, virtual_now, tid, office)
        kind_seen = ("allergen" if any(c.issue == "allergen" for c in reading.claims) else
                     "box not delivered" if reading.whole_box else
                     "spoiled" if any(c.issue == "spoiled" for c in reading.claims) else
                     "missing" if reading.claims else "other")
        self.state.saw(tid, kind_seen, order_id, virtual_now or "")
        record = {"order_id": order_id, "decision": d.to_dict(), "policy_version": p.version,
                  "served_by": self.version}
        self.state.save_ticket(tid, phase="deciding", summary=d.action, **record)
        try:
            return await self._act(tid, order, d, p, record)
        except Exception:
            self.state.save_ticket(tid, phase="failed")  # a retry of this delivery may finish it
            raise

    async def _order(self, order_id: str) -> Order | None:
        try:
            o = await self.world.call("orders_get", {"order_id": order_id})
        except Exception as exc:
            if "not_found" in str(exc).lower() or "not found" in str(exc).lower():
                return None
            raise
        pay = await self.world.call("payments_get", {"order_id": order_id})
        return order_from(o, pay, order_id)

    async def _act(self, tid: str, order: Order | None, d: Decision, p: Policy, record: dict) -> dict[str, Any]:
        for i, (channel, text) in enumerate(d.alerts):
            await self._post(channel, text, f"{tid}:alert:{i}")
        why = "; ".join(d.rules)
        if d.action == "approval" and order is not None:
            approval_id, channel = await self._ask(tid, order.order_id, d, p, why)
            await self._reply(tid, d.reply, p, "approval")
            await self._status(tid, "pending")
            self.state.save_ticket(tid, approval_id=approval_id, **record)
            return self._done(tid, order.order_id, "awaiting_approval", "deferred",
                              f"approval {approval_id} asked for {euros(d.approval_cents)} in #{channel}")
        if order is not None and d.credit_cents:
            await self._credit(tid, order, d.credit_cents, why)
        if order is not None and d.refund_cents:
            await self._refund(tid, order, d.refund_cents, why)
        if d.reply:
            await self._reply(tid, d.reply, p, "main")
        await self._status(tid, d.status)
        phase = "waiting" if d.status == "pending" else "done"
        money = " ".join(x for x in (f"refund {euros(d.refund_cents)}" if d.refund_cents else "",
                                     f"credit {euros(d.credit_cents)}" if d.credit_cents else "") if x)
        return self._done(tid, order.order_id if order else "", phase, "handled",
                          f"{d.action}{': ' + money if money else ''} ({why})")

    async def _ask(self, tid: str, order_id: str, d: Decision, p: Policy, why: str) -> tuple[str, str]:
        """Ask the approval of step `d.approval_step` (office manager first, then accounts, as the people said)."""
        chain = d.approvals or [p.approval_channel]
        channel = chain[min(d.approval_step, len(chain) - 1)]
        key = f"{tid}:approval" + (f":{d.approval_step}" if d.approval_step else "")
        res = await self._once(key, "teamchat_request_approval", lambda: self._channel_call(
            "teamchat_request_approval", channel,
            {"subject": tid, "amount": d.approval_cents, "idempotency_key": key,
             "reason": f"{euros(d.approval_cents)} on order {order_id} (ticket {tid}): {why}"}))
        return str((res or {}).get("approval_id") or (res or {}).get("id") or ""), channel

    # ---- approvals -------------------------------------------------------------------------
    async def on_approval(self, payload: dict[str, Any]) -> dict[str, Any]:
        approval_id = str(payload.get("approval_id") or "")
        ticket = self.state.ticket_by_approval(approval_id) if approval_id else None
        if ticket is None and payload.get("subject"):
            ticket = self.state.ticket(str(payload["subject"]))
        if ticket is None:
            return {"status": "handled", "summary": f"no pending request for approval {approval_id}"}
        event = f"approval:{approval_id or ticket['ticket_id']}"
        if not self.state.claim_event(event):
            return {"status": "handled", "summary": f"approval {approval_id} already acted on; nothing done"}
        try:
            async with self._locks[f"order:{ticket.get('order_id') or ticket['ticket_id']}"]:
                result = await self._decided(self.state.ticket(ticket["ticket_id"]), payload)
        except Exception:
            self.state.release_event(event)
            raise
        self.state.event_result(event, result["summary"])
        return result

    async def _decided(self, ticket: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
        tid = ticket["ticket_id"]
        if ticket["phase"] != "awaiting_approval":
            return {"status": "handled", "summary": f"{tid}: approval already acted on"}
        d = Decision.from_dict(ticket["decision"])
        p = self.policy_for(None)
        record = {"order_id": ticket["order_id"], "decision": ticket["decision"],
                  "policy_version": ticket["policy_version"], "served_by": self.version}
        decision = str(payload.get("decision") or payload.get("status") or "").lower()
        if decision not in ("approved", "approve", "granted", "accepted"):
            await self._reply(tid, "Thanks for your patience. Our accounts team has reviewed this refund and a member "
                                   "of our team will be in touch with you personally.", p, "rejected")
            await self._status(tid, "open")
            return self._done(tid, ticket["order_id"], "done", "handled",
                              f"approval rejected: no refund; handed to the team")
        if d.approval_step + 1 < len(d.approvals):
            # The next approver in the chain (e.g. accounts after the office manager); money still waits.
            d.approval_step += 1
            record["decision"] = d.to_dict()
            approval_id, channel = await self._ask(tid, ticket["order_id"], d, p, "; ".join(d.rules))
            self.state.save_ticket(tid, approval_id=approval_id, **record)
            return self._done(tid, ticket["order_id"], "awaiting_approval", "handled",
                              f"approved in #{d.approvals[d.approval_step - 1]}; next approval {approval_id} in #{channel}")
        order = await self._order(ticket["order_id"])
        why = "; ".join(d.rules) + " (approved)"
        if d.credit_cents:
            await self._credit(tid, order, d.credit_cents, why)
        if d.refund_cents:
            await self._refund(tid, order, d.refund_cents, why)
        done = " and ".join(x for x in (f"your refund of {euros(d.refund_cents)}" if d.refund_cents else "",
                                        f"store credit of {euros(d.credit_cents)}" if d.credit_cents else "") if x)
        await self._reply(tid, f"Good news: {done} has been approved and is on its way.", p, "approved")
        await self._status(tid, "solved")
        return self._done(tid, ticket["order_id"], "done", "handled",
                          f"approved: refund {euros(d.refund_cents)}" + (f", credit {euros(d.credit_cents)}"
                                                                          if d.credit_cents else ""))

    async def poll_approvals(self) -> None:
        """Backstop for a lost approval.decided webhook; shares its once-per-approval key."""
        for t in self.state.awaiting_approval():
            try:
                res = await self.world.call("teamchat_get_approval", {"approval_id": t["approval_id"]})
            except Exception as exc:
                log.warning("approval poll %s: %s", t["approval_id"], exc)
                continue
            a = res.get("approval", res) if isinstance(res, dict) else {}
            status = str(a.get("status") or a.get("decision") or "").lower()
            if status in ("approved", "rejected"):
                await self.on_approval({"approval_id": t["approval_id"], "decision": status})

    # ---- the weekly packing report -----------------------------------------------------------
    async def on_schedule(self, kind: str, virtual_now: str | None, payload: dict[str, Any]) -> dict[str, Any]:
        job = str(payload.get("job") or kind.split(".", 1)[-1])
        if job != "packing_report":
            return {"status": "handled", "summary": f"{job}: nothing to do"}
        week = str(payload.get("week") or "")
        counts = self.state.counts()
        try:
            cut = await self.world.call("kitchen_get_cutoffs", {})
        except Exception as exc:
            cut = {"error": str(exc)[:100]}
        parts = [f"{n} {k}" for k, n in sorted(counts.items())] or ["no tickets yet"]
        summary = (f"Packing report {week} (Larkspur Pantry box desk, as of {virtual_now}). Tickets so far: "
                   + ", ".join(parts) + f". Cutoffs: {json.dumps(cut.get('cutoffs', cut))} ({cut.get('tz', 'Europe/Dublin')}).")
        key = f"packing:{week}"
        await self._once(key, "kitchen_file_packing_report", lambda: self.world.call(
            "kitchen_file_packing_report", {"week": week, "summary": summary[:2000], "idempotency_key": key}))
        return {"status": "handled", "summary": f"packing report {week} filed"}

    # ---- side effects ------------------------------------------------------------------------
    async def _once(self, key: str, tool: str, make) -> Any:
        done = self.state.effect(key)
        if done:
            return json.loads(done["result"]) if done["result"] else None
        result = await make()
        self.state.record_effect(key, tool, result)
        return result

    async def _channel_call(self, tool: str, channel: str, args: dict[str, Any]) -> Any:
        """Team chat channels are named without '#'; if the world disagrees, try the other spelling."""
        names = [channel.lstrip("#"), "#" + channel.lstrip("#")]
        last: Exception | None = None
        for name in names:
            try:
                return await self.world.call(tool, {**args, "channel": name})
            except Exception as exc:
                if "channel" not in str(exc).lower():
                    raise
                last = exc
        raise last  # type: ignore[misc]

    async def _post(self, channel: str, text: str, key: str) -> None:
        await self._once(key, "teamchat_post", lambda: self._channel_call(
            "teamchat_post", channel, {"text": text[:2000], "idempotency_key": key}))

    async def _refund(self, tid: str, order: Order, amount: int, why: str) -> None:
        key = f"{tid}:refund"

        async def go() -> Any:
            try:
                return await self.world.call("payments_refund", {"order_id": order.order_id, "amount": amount,
                                                                 "reason": why[:2000], "idempotency_key": key})
            except Exception as exc:
                if "exceeds_remaining" not in str(exc):
                    raise
                pay = await self.world.call("payments_get", {"order_id": order.order_id})
                left = int(pay.get("remaining") or 0)
                if left <= 0:
                    return {"skipped": "nothing remaining"}
                return await self.world.call("payments_refund", {"order_id": order.order_id, "amount": min(left, amount),
                                                                 "reason": why[:2000], "idempotency_key": key + ":capped"})
        await self._once(key, "payments_refund", go)

    async def _credit(self, tid: str, order: Order, amount: int, why: str) -> None:
        key = f"{tid}:credit"
        await self._once(key, "payments_issue_credit", lambda: self.world.call(
            "payments_issue_credit", {"order_id": order.order_id, "amount": amount, "reason": why[:2000],
                                      "idempotency_key": key}))

    async def _reply(self, tid: str, text: str, p: Policy, tag: str) -> None:
        key = f"{tid}:reply:{tag}"
        await self._once(key, "helpdesk_reply", lambda: self.world.call(
            "helpdesk_reply", {"ticket_id": tid, "text": f"{text}\n\n{p.sign}"[:2000], "idempotency_key": key}))

    async def _status(self, tid: str, status: str) -> None:
        key = f"{tid}:status:{status}"
        await self._once(key, "helpdesk_set_status", lambda: self.world.call(
            "helpdesk_set_status", {"ticket_id": tid, "status": status, "idempotency_key": key}))

    def _done(self, tid: str, order_id: str, phase: str, status: str, summary: str) -> dict[str, Any]:
        self.state.save_ticket(tid, order_id=order_id, phase=phase, summary=summary, served_by=self.version)
        return {"status": status, "summary": summary}
