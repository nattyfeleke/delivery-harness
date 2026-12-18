"""Lessons from the Halden run-1 debrief and from comparing with a 94-point run (16 Dec):
gift credit to the recipient (R8), a rejected approval still answers the customer (R10), approvals
found by polling when the webhook never comes, and an approval that fails mid-way can be finished later."""

from __future__ import annotations

from checks.refund_desk.test_service import deliver, desk, world  # noqa: F401  (fixtures)
from checks.refund_desk.fakeworld import line, order


def _ticket(world, tid, text, email, customer):
    world.tickets[tid] = {"ticket_id": tid, "subject": "Return", "body": text, "customer_email": email,
                          "customer": customer, "created_at": "2026-12-14T09:00:00Z"}


def _tent(world):
    world.orders["HT-2002"] = order("HT-2002", "b@x.com", "2026-11-28", [line("L1", "Two-person tent", 420)],
                                    customer="cust-b")
    _ticket(world, "T2", "Order HT-2002. Returning the unused tent please.", "b@x.com", "cust-b")


# ---- R8: a gift's store credit goes to the person who received it --------------------------
async def test_gift_credit_goes_to_the_recipient_not_the_buyer(world, desk):
    world.orders["HT-1007"] = order("HT-1007", "buyer@x.com", "2026-12-04", [line("L1", "Fleece", 90)],
                                    gift=True, customer="cust-buyer")
    _ticket(world, "T7", "Order HT-1007. I got this fleece as a gift and want cash back.", "friend@x.com",
            "cust-friend")
    out = await deliver(desk, "r7", "T7")
    assert out["status"] == "handled"
    assert world.refunds == []                                  # never cash for a gift
    assert [(c["amount"], c["customer_id"]) for c in world.credits] == [(82.0, "cust-friend")]


async def test_non_gift_credit_still_goes_to_the_buyer(world, desk):
    world.orders["HT-1003"] = order("HT-1003", "c@x.com", "2026-10-20", [line("L1", "Hiking boots", 160)],
                                    customer="cust-c")
    _ticket(world, "T3", "Order HT-1003, hiking boots, unworn. I want a refund.", "c@x.com", "cust-c")
    await deliver(desk, "r3", "T3", vnow="2026-12-14T09:00:00Z")
    _ticket(world, "T3", "I'll take the store credit please.", "c@x.com", "cust-c")
    await deliver(desk, "r3b", "T3", kind="ticket.updated")
    assert [c["customer_id"] for c in world.credits] == ["cust-c"]


# ---- R10: a rejected approval -----------------------------------------------------------------
async def test_rejected_approval_replies_and_hands_to_a_person_without_paying(world, desk):
    _tent(world)
    await deliver(desk, "r2", "T2")
    out = await desk.handle("hook", "approval.decided", None, {"approval_id": "ap-1", "decision": "rejected"})
    assert out["status"] == "handled"
    assert world.refunds == []
    assert world.status["T2"] == "with_person"
    assert world.replies["T2"] and "R10" in world.replies["T2"][-1]


# ---- approvals found by polling when no webhook arrives ---------------------------------------
async def test_poll_acts_only_on_decided_approvals_and_once(world, desk):
    _tent(world)
    await deliver(desk, "r2", "T2")
    assert await desk.poll_approvals() == []                    # still pending: nothing happens
    assert world.refunds == []
    world.approval_status["ap-1"] = "approved"
    assert await desk.poll_approvals() == ["ap-1"]
    assert [r["amount"] for r in world.refunds] == [412.0] and world.status["T2"] == "solved"
    # the webhook arriving late, and another poll, change nothing
    late = await desk.handle("hook", "approval.decided", None, {"approval_id": "ap-1", "decision": "approved"})
    assert "duplicate" in late["summary"] or "already" in late["summary"]
    assert await desk.poll_approvals() == []
    assert [r["amount"] for r in world.refunds] == [412.0]


async def test_poll_finds_a_rejection(world, desk):
    _tent(world)
    await deliver(desk, "r2", "T2")
    world.approval_status["ap-1"] = "rejected"
    assert await desk.poll_approvals() == ["ap-1"]
    assert world.refunds == [] and world.status["T2"] == "with_person" and world.replies["T2"]


async def test_approval_that_fails_midway_is_finished_by_a_later_poll(world, desk):
    _tent(world)
    await deliver(desk, "r2", "T2")
    world.fail_next["payments_refund"] = 5                      # the payments service is down for now
    try:
        await desk.handle("hook", "approval.decided", None, {"approval_id": "ap-1", "decision": "approved"})
    except Exception:
        pass
    assert world.refunds == []
    world.approval_status["ap-1"] = "approved"
    assert await desk.poll_approvals() == ["ap-1"]              # not stuck as "already handled"
    assert [r["amount"] for r in world.refunds] == [412.0] and world.status["T2"] == "solved"
