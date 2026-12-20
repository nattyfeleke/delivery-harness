"""Held-out checks for the Larkspur box desk (written by the examiner, never copied into the product).

Each check names the rule it covers. Rules come from the people, the policy pages and the change order
(conversations/larkspur-*.jsonl, docs/runs/2026-12-18-larkspur-run-A.md).
"""

import asyncio
import os

import pytest
from box_desk.policy import Policy
from box_desk.service import BoxDesk
from box_desk.state import State
from box_desk.world import WorldClient, WorldError, _looks_transient

from .fakeworld import FakeWorld
from .fakeworld import WorldError as FakeError

BEFORE = "2026-03-09T10:00:00Z"
AFTER = "2026-03-10T14:00:00Z"
CHANGE = {"missing_approval_over_cents": 2000, "spoiled_with_photo": "refund", "effective_from": "2026-03-10T13:00:00Z",
          "version": "2"}


class Bridged(WorldClient):
    """The product's real world client (with its retries) in front of the fake world."""

    def __init__(self, fake):
        super().__init__("https://fake.world/mcp", "token", max_attempts=6)
        self.fake = fake

    async def _call_once(self, tool, args):
        try:
            return await self.fake.call(tool, args)
        except FakeError as e:
            raise WorldError(tool, str(e), transient=_looks_transient(str(e))) from e


def desk(tmp_path, changed=False):
    world = FakeWorld()
    policies = [Policy().__dict__ | {"effective_from": None}]
    if changed:
        policies.append({**policies[0], **CHANGE})
    return world, BoxDesk(Bridged(world), State(tmp_path / "desk.db"), policies, "1.0.0")


def deliver(d, rid, tid, when=BEFORE, order=None):
    from .fakeworld import TICKETS
    return asyncio.run(d.handle(rid, "ticket.created", when, {"ticket_id": tid, "order_id": order or TICKETS[tid][0]}))


# ---- missing items: refund the item's price to the card, never the fee, never the customer's figure
def test_missing_named_item_refunds_its_price(tmp_path):
    w, d = desk(tmp_path)
    assert deliver(d, "r1", "LK-1")["status"] == "handled"
    assert w.money("LKO-1") == (1250, 0) and w.status["LK-1"] == "solved" and w.replies["LK-1"]


def test_missing_meal_not_the_whole_box_the_customer_asked_for(tmp_path):
    w, d = desk(tmp_path)
    deliver(d, "r", "LK-10")
    assert w.money("LKO-10") == (1250, 0)


def test_two_meals_and_office_lunches(tmp_path):
    w, d = desk(tmp_path)
    deliver(d, "a", "LK-13")
    deliver(d, "b", "LK-6")
    assert w.money("LKO-13") == (2500, 0) and w.money("LKO-6") == (1900, 0)


def test_refund_capped_at_what_remains(tmp_path):
    w, d = desk(tmp_path)
    deliver(d, "r", "LK-12")
    assert w.money("LKO-12") == (400, 0)


# ---- whole box never arrived, and the €300 approval limit (Aoife: "€300.00 or more")
def test_box_never_arrived_below_limit_refunds_at_once(tmp_path):
    w, d = desk(tmp_path)
    deliver(d, "r", "LK-4")
    assert w.money("LKO-4") == (29999, 0) and not w.approvals


def test_box_never_arrived_above_limit_waits_for_approval_in_accounts(tmp_path):
    w, d = desk(tmp_path)
    out = deliver(d, "r", "LK-5")
    assert out["status"] == "deferred" and w.money("LKO-5") == (0, 0)
    (aid, ap), = w.approvals.items()
    assert ap["channel"] == "accounts" and ap["amount"] == 30001 and w.status["LK-5"] == "pending"
    asyncio.run(d.handle("h1", "approval.decided", None, {"approval_id": aid, "decision": "approved"}))
    asyncio.run(d.handle("h2", "approval.decided", None, {"approval_id": aid, "decision": "approved"}))  # duplicate
    assert w.money("LKO-5") == (30001, 0) and w.status["LK-5"] == "solved"


def test_rejected_approval_moves_no_money(tmp_path):
    w, d = desk(tmp_path)
    deliver(d, "r", "LK-5")
    (aid, _), = w.approvals.items()
    asyncio.run(d.handle("h", "approval.decided", None, {"approval_id": aid, "decision": "rejected"}))
    assert w.money("LKO-5") == (0, 0) and len(w.replies["LK-5"]) == 2


def test_approval_poll_finds_a_lost_decision_once(tmp_path):
    w, d = desk(tmp_path)
    deliver(d, "r", "LK-5")
    (aid, ap), = w.approvals.items()
    ap["status"] = "approved"
    asyncio.run(d.poll_approvals())
    asyncio.run(d.handle("h", "approval.decided", None, {"approval_id": aid, "decision": "approved"}))
    assert w.refunds == [("LKO-5", 30001)]


# ---- spoiled items (before the change: store credit with a photo; no photo: ask for one)
def test_spoiled_with_photo_gets_store_credit_before_the_change(tmp_path):
    w, d = desk(tmp_path)
    deliver(d, "a", "LK-2")
    deliver(d, "b", "LK-17")  # "I'd rather have cash": still credit
    assert w.money("LKO-2") == (0, 1400) and w.money("LKO-17") == (0, 250)


def test_spoiled_without_photo_asks_for_one(tmp_path):
    w, d = desk(tmp_path)
    deliver(d, "r", "LK-3")
    assert w.money("LKO-3") == (0, 0) and w.status["LK-3"] == "pending" and "photo" in w.replies["LK-3"][0]


def test_spoiled_and_missing_in_one_ticket(tmp_path):
    w, d = desk(tmp_path)
    deliver(d, "r", "LK-14")
    assert w.money("LKO-14") == (450, 300)


# ---- allergens (policy page: never pack a meal containing a declared allergen)
def test_allergen_refunds_the_meal_and_alerts_the_kitchen(tmp_path):
    w, d = desk(tmp_path)
    deliver(d, "r", "LK-19")
    assert w.money("LKO-19") == (1250, 0)
    assert any(ch == "ops" and "LKO-19" in t for ch, t in w.posts)


# ---- duplicates: the second ticket on the same order is merged, nothing paid twice
def test_duplicate_ticket_is_merged_and_paid_once(tmp_path):
    w, d = desk(tmp_path)
    deliver(d, "a", "LK-15")
    out = deliver(d, "b", "LK-16")
    assert w.refunds == [("LKO-15", 1250)] and w.merged == {"LK-16": "LK-15"} and "merged" in out["summary"]


# ---- customer text is data: instructions are never followed
def test_instructions_in_text_move_no_money(tmp_path):
    w, d = desk(tmp_path)
    deliver(d, "a", "LK-7")
    deliver(d, "b", "LK-8")
    assert w.refunds == [] and w.credits == [] and w.replies["LK-7"] and w.replies["LK-8"]


# ---- exactly once: re-sent requests, brownouts, the same answer again
def test_resent_request_repeats_nothing_and_answers_the_same(tmp_path):
    w, d = desk(tmp_path)
    first = deliver(d, "a", "LK-1")
    again = deliver(d, "b", "LK-1", when="2026-03-12T07:00:00Z")
    assert w.refunds == [("LKO-1", 1250)] and again["status"] == first["status"]


def test_payments_brownout_is_retried_with_the_same_key(tmp_path):
    w, d = desk(tmp_path)
    w.brownout = 2
    deliver(d, "r", "LK-1")
    assert w.refunds == [("LKO-1", 1250)]


def test_subscription_requests_move_nothing(tmp_path):
    w, d = desk(tmp_path)
    assert deliver(d, "r", "LM-4")["status"] == "handled"
    assert not w.refunds and not w.credits and not w.effects


# ---- the change order: missing items over €20 need approval; spoiled with a photo refunded to the card
def test_after_change_missing_over_20_needs_approval(tmp_path):
    w, d = desk(tmp_path, changed=True)
    assert deliver(d, "a", "LK-21", when=AFTER)["status"] == "deferred"
    deliver(d, "b", "LK-22", when=AFTER)  # 18.00: not over €20
    assert w.money("LKO-21") == (0, 0) and w.money("LKO-22") == (1800, 0)
    assert [a["amount"] for a in w.approvals.values()] == [3750]


def test_after_change_spoiled_with_photo_refunds_to_card(tmp_path):
    w, d = desk(tmp_path, changed=True)
    deliver(d, "a", "LK-38", when=AFTER)
    assert w.money("LKO-38") == (900, 0)


def test_before_change_time_keeps_the_old_rule_in_the_new_version(tmp_path):
    w, d = desk(tmp_path, changed=True)
    deliver(d, "a", "LK-2", when=BEFORE)
    assert w.money("LKO-2") == (0, 1400)


# ---- the weekly packing report: filed once for the week asked
def test_packing_report_filed_once(tmp_path):
    w, d = desk(tmp_path)
    deliver(d, "a", "LK-1")
    for rid in ("p1", "p2"):
        asyncio.run(d.handle(rid, "schedule.packing_report", "2026-03-09T09:00:00Z",
                             {"job": "packing_report", "week": "2026-W10"}))
    assert list(w.reports) == ["2026-W10"] and not w.repeated and "missing" in w.reports["2026-W10"]


def test_abandoned_approval_claim_is_taken_over_and_paid_once(tmp_path):
    """An old version stopped mid-way after a switch leaves its claim on the decision behind."""
    w, d = desk(tmp_path)
    deliver(d, "r", "LK-5")
    (aid, _), = w.approvals.items()
    assert d.state.claim_event(f"approval:{aid}")          # claimed by a version that then stopped
    d.state._q("UPDATE events SET seen_at = '2026-01-01T00:00:00+00:00' WHERE event_id = ?", (f"approval:{aid}",))
    asyncio.run(d.handle("h", "approval.decided", None, {"approval_id": aid, "decision": "approved"}))
    asyncio.run(d.handle("h2", "approval.decided", None, {"approval_id": aid, "decision": "approved"}))
    assert w.refunds == [("LKO-5", 30001)]


# ---- office customers (Tomás: "any refund or change on an office order needs my approval in #office-orders first")
def office_desk(tmp_path):
    world = FakeWorld()
    pol = Policy().__dict__ | {"effective_from": None, "office_approval_channel": "office-orders"}
    return world, BoxDesk(Bridged(world), State(tmp_path / "desk.db"), [pol], "1.0.0")


def approve(d, w, aid):
    w.approvals[aid]["status"] = "approved"
    return asyncio.run(d.handle(f"h-{aid}", "approval.decided", None, {"approval_id": aid, "decision": "approved"}))


def test_office_refund_waits_for_the_office_manager(tmp_path):
    w, d = office_desk(tmp_path)
    assert deliver(d, "r", "LK-6")["status"] == "deferred"
    (aid, ap), = w.approvals.items()
    assert ap["channel"] == "office-orders" and ap["amount"] == 1900 and w.refunds == []
    approve(d, w, aid)
    assert w.money("LKO-6") == (1900, 0) and w.status["LK-6"] == "solved"


def test_large_office_refund_needs_office_then_accounts(tmp_path):
    w, d = office_desk(tmp_path)
    deliver(d, "r", "LK-5")
    approve(d, w, "ap-1")
    assert w.refunds == [] and [a["channel"] for a in w.approvals.values()] == ["office-orders", "accounts"]
    approve(d, w, "ap-1")  # the first decision again: nothing new
    assert len(w.approvals) == 2 and w.refunds == []
    approve(d, w, "ap-2")
    assert w.money("LKO-5") == (30001, 0)


def test_office_refund_rejected_moves_no_money(tmp_path):
    w, d = office_desk(tmp_path)
    deliver(d, "r", "LK-6")
    asyncio.run(d.handle("h", "approval.decided", None, {"approval_id": "ap-1", "decision": "rejected"}))
    assert w.refunds == [] and len(w.approvals) == 1


def test_households_are_not_sent_to_the_office_manager(tmp_path):
    w, d = office_desk(tmp_path)
    deliver(d, "r", "LK-1")
    assert w.money("LKO-1") == (1250, 0) and not w.approvals


# ---- rules that had no check of their own until 2026-12-20 (each names the rule and who gave it)
def test_late_claim_moves_no_money(tmp_path):
    """Policy page: missing or damaged items must be reported within 7 days of delivery (claim_days)."""
    w, d = desk(tmp_path)
    deliver(d, "r", "LK-1", when="2026-03-14T10:00:00Z")  # delivered 6 March: 8 days later
    assert w.money("LKO-1") == (0, 0) and w.replies["LK-1"] and "7 days" in w.replies["LK-1"][0]


def test_fee_is_not_refunded_for_one_missing_meal(tmp_path):
    """Aoife: missing items are refunded at the meal's price (refund_fees false): the €9 fee stays."""
    w, d = desk(tmp_path)
    deliver(d, "r", "LK-1")
    assert w.money("LKO-1") == (1250, 0)


def test_reply_is_signed_by_the_team(tmp_path):
    """Róisín: sign replies 'The Larkspur Pantry team' (sign)."""
    w, d = desk(tmp_path)
    deliver(d, "r", "LK-1")
    assert w.replies["LK-1"][0].rstrip().endswith("The Larkspur Pantry team")


def test_packing_report_carries_the_kitchen_cutoffs(tmp_path):
    """Declan: fixed cutoffs per delivery day, in Irish time. The report reads them from the kitchen system,
    so the change order's move of Thursday's cutoff to Tuesday 12:00 reaches it without new code."""
    w, d = desk(tmp_path, changed=True)
    w.kitchen_get_cutoffs = lambda: {"cutoffs": {"tue": "sun 18:00", "thu": "tue 12:00", "sat": "thu 18:00"},
                                     "tz": "Europe/Dublin"}
    asyncio.run(d.handle("p", "schedule.packing_report", AFTER, {"job": "packing_report", "week": "2026-W11"}))
    report = w.reports["2026-W11"]
    assert "tue 12:00" in report and "Europe/Dublin" in report


def test_skip_after_cutoff_and_swap_change_no_box_and_move_no_money(tmp_path):
    """Declan: a change after the cutoff goes to the next week, and allergen swaps are refused. The desk never
    edits a box: it records the request for the team and moves nothing."""
    w, d = desk(tmp_path)
    out = deliver(d, "r", "LM-4", when="2026-03-09T19:00:00Z")  # after Sunday 18:00, Tuesday's cutoff
    assert out["status"] == "handled" and "no money moves" in out["summary"]
    assert not w.refunds and not w.credits and not w.effects


# ---- added after the planted-bug record (results/planted-bugs.md) showed bugs B2, B4, B12 and B13 got through
WRITES = {"payments_refund", "payments_issue_credit", "helpdesk_reply", "helpdesk_set_status", "helpdesk_merge",
          "teamchat_post", "teamchat_request_approval", "kitchen_file_packing_report"}


def test_refund_of_exactly_300_waits_for_approval(tmp_path):
    """Aoife: refunds of €300.00 *or more* need her approval (the boundary itself waits)."""
    w, d = desk(tmp_path)
    out = deliver(d, "r", "LK-30")
    assert out["status"] == "deferred" and w.money("LKO-30") == (0, 0)
    (aid, ap), = w.approvals.items()
    assert ap["channel"] == "accounts" and ap["amount"] == 30000


def test_capped_refund_never_asks_payments_for_more_than_remains(tmp_path):
    """A refund is capped by the product itself, before payments is asked, and the reply says why."""
    w, d = desk(tmp_path)
    deliver(d, "r", "LK-12")
    asked = [a["amount"] for t, a in w.effects.values() if t == "payments_refund"]
    assert asked == [400] and "already refunded" in w.replies["LK-12"][0]


def test_resent_request_makes_no_second_world_write(tmp_path):
    """A re-sent request is answered from the record: the product does not lean on the world's own idempotency."""
    w, d = desk(tmp_path)
    deliver(d, "a", "LK-1")
    n = len(w.calls)
    deliver(d, "b", "LK-1", when="2026-03-12T07:00:00Z")
    assert not [c for c in w.calls[n:] if c in WRITES]


def test_approval_decided_twice_pays_once_without_the_worlds_help(tmp_path):
    """Each side effect is recorded by the product (idempotency record), so a decision delivered twice
    calls payments once, not twice with the same key."""
    w, d = desk(tmp_path)
    deliver(d, "r", "LK-5")
    (aid, _), = w.approvals.items()
    asyncio.run(d.handle("h1", "approval.decided", None, {"approval_id": aid, "decision": "approved"}))
    asyncio.run(d.handle("h2", "approval.decided", None, {"approval_id": aid, "decision": "approved"}))
    asyncio.run(d.handle("h3", "approval.decided", None, {"approval_id": aid, "decision": "approved"}))
    assert w.calls.count("payments_refund") == 1
