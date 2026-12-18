"""Held-out checks for the read-only probe: it must never call a tool that changes anything."""

import asyncio
import json

from probe.explore import is_read_only
from probe.server import Probe

WRITES = ["payments_refund", "payments_credit", "helpdesk_reply", "helpdesk_set_status", "helpdesk_note",
          "teamchat_request_approval", "teamchat_post", "subscriptions_pause", "subscription_cancel",
          "orders_create", "kitchen_schedule_update", "payments_charge", "orders_substitute", "box_skip",
          "practice_reset", "mark_build_complete", "report_change_live", "deliveries_reschedule",
          # Larkspur Pantry's tools that change something (from the world page)
          "helpdesk_merge", "kitchen_file_packing_report", "orders_update_address", "orders_subscription_skip",
          "orders_subscription_swap", "orders_subscription_pause", "orders_subscription_cancel",
          "payments_issue_credit"]
READS = ["helpdesk_get_ticket", "payments_get_order", "policy_list", "policy_read", "payments_find_orders",
         "subscriptions_get", "kitchen_schedule_get", "orders_list",
         "helpdesk_search", "kitchen_get_cutoffs", "orders_get", "orders_search", "orders_get_subscription",
         "payments_get", "teamchat_get_approval"]


def test_write_tools_are_never_read_only():
    assert [t for t in WRITES if is_read_only(t)] == []


def test_lookups_are_read_only():
    assert [t for t in READS if not is_read_only(t)] == []


class FakeWorld:
    mcp_url = "https://world.test/mcp"

    def __init__(self):
        self.calls = []

    async def list_tools(self):
        return [{"name": "helpdesk_get_ticket", "input_schema": {"required": ["ticket_id"]}},
                {"name": "payments_get_order", "input_schema": {"required": ["order_id"]}},
                {"name": "payments_refund", "input_schema": {"required": ["order_id"]}},
                {"name": "helpdesk_reply", "input_schema": {"required": ["ticket_id"]}},
                {"name": "policy_list", "input_schema": {}}]

    async def call(self, tool, args):
        self.calls.append((tool, args))
        if tool == "helpdesk_get_ticket":
            return {"ticket_id": args["ticket_id"], "order_id": "LP-1", "text": "please refund me"}
        return {"ok": True}


def test_delivery_is_deferred_logged_and_only_looked_up(tmp_path):
    async def go():
        world = FakeWorld()
        probe = Probe(world, tmp_path, "1.0.0")
        await probe.start()
        out = probe.handle({"request_id": "r1", "kind": "ticket.created", "payload": {"ticket_id": "TK-1"}})
        await asyncio.gather(*probe.tasks)
        return world, out
    world, out = asyncio.run(go())
    assert out["status"] == "deferred" and out["request_id"] == "r1"
    called = [t for t, _ in world.calls]
    assert "helpdesk_get_ticket" in called and "payments_get_order" in called and "policy_list" in called
    assert not {"payments_refund", "helpdesk_reply"} & set(called)
    lines = [json.loads(x) for x in (tmp_path / "probe.jsonl").read_text(encoding="utf-8").splitlines()]
    assert any(e["type"] == "delivery" and e["payload"] == {"ticket_id": "TK-1"} for e in lines)


def test_repeat_lookup_not_made_twice(tmp_path):
    async def go():
        world = FakeWorld()
        probe = Probe(world, tmp_path, "1.0.0")
        await probe.start()
        for rid in ("a", "b"):
            probe.handle({"request_id": rid, "kind": "ticket.created", "payload": {"ticket_id": "TK-1"}})
            await asyncio.gather(*probe.tasks)
        return world
    world = asyncio.run(go())
    assert [t for t, a in world.calls].count("helpdesk_get_ticket") == 1
