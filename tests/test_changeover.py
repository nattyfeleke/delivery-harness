"""Deliveries that arrive exactly during a change-over (harness/traffic.py: begin_change, _hold, end_change).

Two versions stand in for the running processes (an httpx mock transport answers for each base URL and
says which version served). The checks:
- a delivery that arrives while the change is being built waits, then is served by the new version;
- a delivery already running on the old version when the switch happens finishes there, and is
  attributed to it; the old version's in-flight count goes back to 0, so draining can end;
- if the change takes longer than HOLD_S, a held delivery is served by the old version: traffic never stops;
- many deliveries spread across the switch: none is dropped, and each is attributed to the version
  that served it, in deliveries/ as well as in the answer.
"""

import asyncio
import json

import httpx

from harness import traffic as traffic_mod
from harness.records import Records
from harness.store import Store
from harness.traffic import Traffic

P = "larkspur-pantry-test"


def setup(tmp_path, slow_old_s=0.0):
    store = Store(tmp_path / "h.db")
    records = Records(tmp_path / "rec")
    t = Traffic(store, records, guard_s=5)
    store.upsert_version(P, "1.0.0", "http://v1", "c1", "live")

    async def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if request.url.host == "v1" and slow_old_s:
            await asyncio.sleep(slow_old_s)
        version = "1.0.0" if request.url.host == "v1" else "1.1.0"
        return httpx.Response(200, json={"status": "handled", "summary": f"{body['request_id']} by {version}"})

    t._http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return store, records, t


def switch(store):
    store.upsert_version(P, "1.1.0", "http://v2", "c2", "live")
    store.set_version_state(P, "1.0.0", "draining")


def test_a_delivery_during_the_build_waits_and_is_served_by_the_new_version(tmp_path):
    store, _, t = setup(tmp_path)

    async def run():
        t.begin_change(P)
        task = asyncio.ensure_future(t.deliver(P, "LK-21", "ticket.created", "2026-03-10T13:00:05Z", {}))
        await asyncio.sleep(0.5)
        assert not task.done()  # held, not served by the old version and not dropped
        switch(store)
        t.end_change(P)
        res = await task
        assert res["status"] == "handled" and res["served_by_version"] == "1.1.0"

    asyncio.run(run())


def test_a_delivery_running_on_the_old_version_finishes_there(tmp_path):
    store, _, t = setup(tmp_path, slow_old_s=0.6)

    async def run():
        task = asyncio.ensure_future(t.deliver(P, "LK-20", "ticket.created", "2026-03-10T12:59:59Z", {}))
        await asyncio.sleep(0.2)
        assert t.version_inflight[(P, "1.0.0")] == 1
        t.begin_change(P)
        switch(store)
        t.end_change(P)
        res = await task
        assert res["status"] == "handled" and res["served_by_version"] == "1.0.0"
        assert t.version_inflight[(P, "1.0.0")] == 0  # draining can now stop the old version

    asyncio.run(run())


def test_a_change_longer_than_the_hold_keeps_serving_on_the_old_version(tmp_path, monkeypatch):
    monkeypatch.setattr(traffic_mod, "HOLD_S", 0.4)
    store, _, t = setup(tmp_path)

    async def run():
        t.begin_change(P)  # the change never finishes in this test
        res = await t.deliver(P, "LK-22", "ticket.created", "2026-03-10T13:00:10Z", {})
        assert res["status"] == "handled" and res["served_by_version"] == "1.0.0"

    asyncio.run(run())


def test_no_delivery_is_dropped_across_the_switch_and_each_is_attributed(tmp_path):
    store, records, t = setup(tmp_path, slow_old_s=0.1)

    async def run():
        tasks = []
        for i in range(30):
            if i == 10:
                t.begin_change(P)
            if i == 20:
                switch(store)
                t.end_change(P)
            tasks.append(asyncio.ensure_future(
                t.deliver(P, f"LK-{100 + i}", "ticket.created", "2026-03-10T13:00:00Z", {})))
            await asyncio.sleep(0.05)
        results = await asyncio.gather(*tasks)
        assert [r["status"] for r in results] == ["handled"] * 30
        by = [r["served_by_version"] for r in results]
        assert set(by[:10]) == {"1.0.0"}      # before the change: the old version
        assert set(by[10:]) == {"1.1.0"}      # held during the change, then the new version
        for r in results:                     # the answer names the version that really served it
            assert r["summary"].endswith(r["served_by_version"])
        log = tmp_path / "rec" / "deliveries" / "no-run.jsonl"  # no order in this test, so no run id
        logged = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines() if x.strip()]
        assert len(logged) == 30
        assert {x["request_id"]: x["served_by_version"] for x in logged} == \
               {r["request_id"]: r["served_by_version"] for r in results}

    asyncio.run(run())
