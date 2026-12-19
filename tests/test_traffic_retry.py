"""Larkspur Run B lost LK-37: Sim Hours' gateway answered 502 for ~10 s, all four attempts failed and the
delivery was answered `rejected`. Now such a delivery is answered `deferred`, retried in the background,
and a re-sent request gets the finished result."""

import asyncio
import json

from harness import traffic as traffic_mod
from harness.records import Records
from harness.store import Store
from harness.traffic import Traffic


def test_a_delivery_that_keeps_failing_is_deferred_then_finished(tmp_path, monkeypatch):
    monkeypatch.setattr(traffic_mod, "RETRY_WAITS_S", (0.05, 0.05, 0.05))
    store = Store(tmp_path / "h.db")
    t = Traffic(store, Records(tmp_path / "rec"), guard_s=5)
    calls = {"n": 0}

    async def fake_serve_once(product_id, request_id, kind, virtual_now, payload):
        calls["n"] += 1
        if calls["n"] <= 5:  # the four first attempts and the first background retry fail
            return {"request_id": request_id, "status": "error", "served_by_version": "1.0.0",
                    "summary": "502 Bad Gateway"}
        return {"request_id": request_id, "status": "handled", "served_by_version": "1.0.0",
                "summary": "credit 900"}

    monkeypatch.setattr(t, "_serve_once", fake_serve_once)

    async def run():
        real_sleep = asyncio.sleep
        monkeypatch.setattr(traffic_mod.asyncio, "sleep", lambda s: real_sleep(min(s, 0.05)))
        first = await t.deliver("p1", "LK-37", "ticket.created", "2026-03-10T09:04:00Z",
                                {"ticket_id": "LK-37", "order_id": "LKO-37"})
        assert first["status"] == "deferred"
        await real_sleep(0.5)
        row = store.get_delivery("LK-37")
        assert json.loads(row["final_json"])["status"] == "handled"
        again = await t.deliver("p1", "LK-37", "ticket.created", "2026-03-10T09:04:00Z",
                                {"ticket_id": "LK-37", "order_id": "LKO-37"})
        assert again["status"] == "handled"
        assert calls["n"] == 6  # the re-send used the background result, it did not act again

    asyncio.run(run())


def test_a_version_whose_process_died_is_restarted(tmp_path):
    """Larkspur Run C: from Wed 18:40 the product made no more world calls. Whatever the cause, a
    version that cannot be reached and whose process has exited is started again."""
    import httpx

    store = Store(tmp_path / "h.db")
    t = Traffic(store, Records(tmp_path / "rec"), guard_s=5)
    store.upsert_version("p1", "1.0.0", "http://127.0.0.1:9", None, "live")  # nothing listens here
    revived = []

    async def revive(pid, version):
        revived.append((pid, version))
        return "http://127.0.0.1:12345"

    t.revive = revive

    async def run():
        res = await t._serve_once("p1", "LK-34", "ticket.created", None, {})
        assert res["status"] == "error"
        assert revived == [("p1", "1.0.0")]
        assert store.live_version("p1")["base_url"] == "http://127.0.0.1:12345"
        await t._http.aclose()

    asyncio.run(run())
