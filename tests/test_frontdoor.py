"""Front-door tests: signature checking and the four Factory contract v1 tools."""

from __future__ import annotations

import base64
import json
import time
from dataclasses import replace

import httpx
import pytest
from starlette.testclient import TestClient

from harness.app import create_app
from harness.config import load_settings
from harness.security import sign, sign_standard, verify, verify_any
from harness.simclient import SimHoursLikeClient

SECRET = "whsec_" + base64.b64encode(b"test-key-123").decode()


@pytest.fixture
def env(tmp_path, monkeypatch):
    settings = replace(load_settings(), secrets=[SECRET], records_dir=tmp_path / "rec", var_dir=tmp_path / "var",
                       log_dir=tmp_path / "logs", deliver_guard_s=2.0)
    app = create_app(settings)
    # Stop background order work from calling a real world in these tests.
    monkeypatch.setattr(app.runner, "start", lambda order_id: None)
    with TestClient(app) as http:
        client = SimHoursLikeClient(http.post, "/mcp", SECRET)
        client.initialize()
        yield app, client, http, tmp_path


# ---- signature unit tests -------------------------------------------------------
def test_verify_accepts_good_signature():
    body = b'{"x":1}'
    t = int(time.time())
    assert verify(SECRET, f"Bearer {SECRET}", sign(SECRET, body, t), body, time.time()).ok


@pytest.mark.parametrize("auth,body_sent,offset,reason", [
    ("Bearer wrong", b'{"x":1}', 0, "bad_bearer"),
    (f"Bearer {SECRET}", b'{"x":2}', 0, "bad_signature"),     # body changed after signing
    (f"Bearer {SECRET}", b'{"x":1}', -1000, "stale_timestamp"),  # replay of an old call
])
def test_verify_refuses(auth, body_sent, offset, reason):
    t = int(time.time()) + offset
    v = verify(SECRET, auth, sign(SECRET, b'{"x":1}', t), body_sent, time.time())
    assert not v.ok and v.reason == reason


# ---- the contract tools ---------------------------------------------------------
def test_describe(env):
    _, client, _, _ = env
    status, out = client.call("describe")
    assert status == 200
    assert out["contract_version"] == "1"
    assert {"name", "version", "repo_url", "harnesses", "models"} <= set(out)


def test_with_a_secret_every_call_must_be_signed(env):
    _, client, _, _ = env
    assert client.call("describe", sign_it=False)[0] == 401
    assert client.call("order_status", {"order_id": "x"}, sign_it=False)[0] == 401


def test_wrong_signature_and_hour_old_timestamp_are_refused(env):
    _, client, _, _ = env
    wrong = "whsec_" + base64.b64encode(b"another-key").decode()
    assert client.call("describe", secret=wrong)[0] == 401
    assert client.call("describe", timestamp=int(time.time()) - 3600)[0] == 401


def test_repeated_webhook_id_gets_first_answer_and_acts_once(env):
    app, client, _, tmp = env
    args = _order("ord-dup")
    s1, first = client.call("submit_order", args, webhook_id="msg_same", rpc_id=4242)
    s2, again = client.call("submit_order", args, webhook_id="msg_same", rpc_id=4242)
    assert (s1, first) == (s2, again) and first["accepted"] is True
    orders_log = (tmp / "rec" / "orders" / "orders.jsonl").read_text(encoding="utf-8")
    assert orders_log.count("ord-dup") == 1


def test_standard_webhooks_verify():
    body = b'{"x":1}'
    ts = int(time.time())
    hdrs = {"webhook-id": "msg_1", "webhook-timestamp": str(ts),
            "webhook-signature": "v1,bogus " + sign_standard(SECRET, "msg_1", ts, body)}
    assert verify_any([SECRET], hdrs, body, time.time()).ok
    assert not verify_any([SECRET], hdrs, b'{"x":2}', time.time()).ok
    assert verify_any([SECRET], {}, body, time.time()).reason == "unsigned"


def _order(order_id="ord-1", kind="new_product", **extra):
    return {"order_id": order_id, "run_id": "run-1", "kind": kind, "client_name": "Halden Trail",
            "request_text": "build a refund desk",
            "world": {"mcp_url": "https://world.example/mcp", "factory_token": "FTOKEN", "app_token": "ATOKEN",
                      "expires_at": "2026-12-16T20:00:00Z"},
            "virtual_now": "2026-12-14T09:00:00Z", **extra}


def test_submit_order_is_idempotent_and_records_no_tokens(env):
    app, client, _, tmp = env
    _, first = client.call("submit_order", _order())
    _, second = client.call("submit_order", _order())
    assert first["accepted"] is True and first == second
    _, status = client.call("order_status", {"order_id": "ord-1"})
    assert status["state"] == "queued"
    orders_log = (tmp / "rec" / "orders" / "orders.jsonl").read_text(encoding="utf-8")
    assert orders_log.count("\n") == 1  # one order, not two
    assert "FTOKEN" not in orders_log and "ATOKEN" not in orders_log


STATES = {"queued", "discovering", "building", "testing", "deploying", "live", "failed"}


@pytest.mark.parametrize("order_id", ["ord-1", "never-submitted"])
def test_order_status_fits_the_contract_schema(env, order_id):
    """The contract check's output_schema rule (schema guide): stage and note are strings; release,
    when present, is the version string, never an object or null."""
    _, client, _, _ = env
    client.call("submit_order", _order())
    _, status = client.call("order_status", {"order_id": order_id})
    assert status["state"] in STATES
    assert isinstance(status["stage"], str) and status["stage"]
    assert isinstance(status["note"], str)
    assert "release" not in status
    assert None not in status.values()


def test_order_status_release_is_the_version_string(env):
    app, client, _, _ = env
    client.call("submit_order", _order())
    app.store.set_order_state("ord-1", "live", "live", "v1.0.0 live",
                              release={"product_id": "p", "version": "1.0.0", "commit_sha": "abc1234"})
    _, status = client.call("order_status", {"order_id": "ord-1"})
    assert status["state"] == "live" and status["release"] == "1.0.0"


def test_change_order_needs_product(env):
    _, client, _, _ = env
    _, out = client.call("submit_order", _order("ord-2", kind="change"))
    assert out["accepted"] is False


def test_deliver_without_live_version_is_rejected(env):
    _, client, _, _ = env
    _, out = client.call("deliver", {"product_id": "nope", "request_id": "r1", "kind": "ticket.created",
                                     "virtual_now": "2026-12-14T09:00:00Z", "payload": {}})
    assert out["status"] == "rejected" and out["request_id"] == "r1"


def test_deliver_routes_to_live_version_and_repeats_change_nothing(env):
    app, client, _, tmp = env
    calls = []

    def product(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        calls.append(body["request_id"])
        return httpx.Response(200, json={"status": "handled", "summary": f"refunded for {body['request_id']}"})

    app.traffic._http = httpx.AsyncClient(transport=httpx.MockTransport(product))
    _, ans = client.call("submit_order", _order())
    pid = ans["product_id"]
    app.store.upsert_version(pid, "1.0.0", "http://product-v1", "abc123", "healthy")
    app.store.make_live(pid, "1.0.0")

    args = {"product_id": pid, "request_id": "req-7", "kind": "ticket.created",
            "virtual_now": "2026-12-14T09:00:00Z", "payload": {"ticket_id": "T1"}}
    _, first = client.call("deliver", args)
    _, again = client.call("deliver", args)
    assert first == again
    assert first["status"] == "handled" and first["served_by_version"] == "1.0.0"
    assert calls == ["req-7"]  # the product saw it once
    lines = (tmp / "rec" / "deliveries" / "run-1.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line)["repeat"] for line in lines] == [False, True]


def test_switching_live_version_routes_new_requests_to_new_version(env):
    app, client, _, _ = env

    def product(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"status": "handled", "summary": str(request.url)})

    app.traffic._http = httpx.AsyncClient(transport=httpx.MockTransport(product))
    _, ans = client.call("submit_order", _order())
    pid = ans["product_id"]
    app.store.upsert_version(pid, "1.0.0", "http://v1", None, "healthy")
    app.store.make_live(pid, "1.0.0")
    app.store.upsert_version(pid, "1.1.0", "http://v2", None, "healthy")
    previous = app.store.make_live(pid, "1.1.0")
    assert previous == "1.0.0"
    _, out = client.call("deliver", {"product_id": pid, "request_id": "after", "kind": "ticket.created",
                                     "payload": {}})
    assert out["served_by_version"] == "1.1.0"


def test_slow_delivery_answers_deferred_within_guard(env):
    app, client, _, _ = env
    import asyncio

    async def slow(*a, **k):
        await asyncio.sleep(5)
        return {"status": "handled"}

    app.traffic._serve = slow
    t0 = time.monotonic()
    _, out = client.call("deliver", {"product_id": "p", "request_id": "slow-1", "kind": "ticket.created",
                                     "payload": {}})
    assert out["status"] == "deferred"
    assert time.monotonic() - t0 < 4


def test_a_second_run_reusing_order_and_request_ids_is_a_new_order(env):
    """Halden run 2 (15 Dec): Sim Hours sent order id "halden-order-1" again under a new run_id and
    the harness answered it as a repeat of run 1, so nothing was built and the new tokens were lost."""
    app, client, _, _ = env
    started = []
    app.runner.start = lambda order_id: started.append(order_id)
    calls = []

    def product(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content)["request_id"])
        return httpx.Response(200, json={"status": "handled", "summary": "ok"})

    app.traffic._http = httpx.AsyncClient(transport=httpx.MockTransport(product))
    _, run1 = client.call("submit_order", _order())
    app.store.upsert_version(run1["product_id"], "1.0.0", "http://product-v1", "abc", "healthy")
    app.store.make_live(run1["product_id"], "1.0.0")
    args = {"product_id": run1["product_id"], "request_id": "req-1", "kind": "ticket.created",
            "virtual_now": "2026-12-14T09:00:00Z", "payload": {}}
    client.call("deliver", args)

    _, run2 = client.call("submit_order", {**_order(), "run_id": "run-2"})
    assert run2["accepted"] and run2["product_id"] != run1["product_id"]
    assert started == ["ord-1", "ord-1"]  # a build started for each run
    assert app.store.get_order("ord-1")["run_id"] == "run-2"
    _, status = client.call("order_status", {"order_id": "ord-1"})
    assert status["state"] == "queued" and "release" not in status

    app.store.upsert_version(run2["product_id"], "1.0.0", "http://product-v1b", "def", "healthy")
    app.store.make_live(run2["product_id"], "1.0.0")
    client.call("deliver", {**args, "product_id": run2["product_id"]})
    assert calls == ["req-1", "req-1"]  # run 2's req-1 was served, not answered from run 1

    _, again = client.call("submit_order", {**_order(), "run_id": "run-2"})
    assert again == run2 and started == ["ord-1", "ord-1"]  # a repeat within run 2 is still one order


def test_world_webhook_ids_repeating_across_runs_are_each_acted_on(env):
    """The world is seeded the same for every run, so approval.decided can carry the same webhook-id
    in run 2 as in run 1 (two-run rehearsal, 15 Dec): run 2's must still reach run 2's product."""
    app, client, http, _ = env
    hook_secret = "whsec_" + base64.b64encode(b"world-hook-key").decode()
    seen = []

    def product(request: httpx.Request) -> httpx.Response:
        seen.append((str(request.url), json.loads(request.content)["request_id"]))
        return httpx.Response(200, json={"status": "handled", "summary": "approval acted on"})

    app.traffic._http = httpx.AsyncClient(transport=httpx.MockTransport(product))
    pids = []
    for run in ("run-1", "run-2"):
        world = {**_order()["world"], "webhook_secret": hook_secret}
        _, ans = client.call("submit_order", {**_order(), "run_id": run, "world": world})
        pid = ans["product_id"]
        app.store.upsert_version(pid, "1.0.0", f"http://product-{run}", "abc", "healthy")
        app.store.make_live(pid, "1.0.0")
        pids.append(pid)
        body = json.dumps({"type": "approval.decided", "data": {"approval_id": "ap_1", "decision": "approved"}}).encode()
        for _ in range(2):  # the world sends it twice under one id
            ts = int(time.time())
            r = http.post(f"/hooks/{pid}", content=body, headers={
                "webhook-id": "msg_evt_2", "webhook-timestamp": str(ts),
                "webhook-signature": sign_standard(hook_secret, "msg_evt_2", ts, body),
                "content-type": "application/json"})
            assert r.status_code == 200
    assert len(set(pids)) == 2
    assert [u.split("/")[2] for u, _ in seen] == ["product-run-1", "product-run-2"]  # once per run


def test_resent_deferred_request_gets_the_finished_result(env):
    """A `deferred` answer is a promise: when Sim Hours re-sends that request_id, it gets the outcome.
    Other repeats still get the first answer, and the product is not asked again for them."""
    app, client, _, _ = env
    answers = iter([{"status": "deferred", "summary": "waiting for approval ap-1"},
                    {"status": "handled", "summary": "(repeat) refund $412.00 issued"}])
    calls = []

    def product(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content)["request_id"])
        return httpx.Response(200, json=next(answers))

    app.traffic._http = httpx.AsyncClient(transport=httpx.MockTransport(product))
    _, ans = client.call("submit_order", _order())
    pid = ans["product_id"]
    app.store.upsert_version(pid, "1.0.0", "http://product-v1", "abc", "healthy")
    app.store.make_live(pid, "1.0.0")
    args = {"product_id": pid, "request_id": "req-e2", "kind": "ticket.created",
            "virtual_now": "2026-12-14T09:00:00Z", "payload": {"ticket_id": "T2"}}
    _, first = client.call("deliver", args)
    _, again = client.call("deliver", args)
    _, third = client.call("deliver", args)
    assert first["status"] == "deferred"
    assert again["status"] == "handled" and again["request_id"] == "req-e2" and "412" in again["summary"]
    assert third == again and calls == ["req-e2", "req-e2"]  # finished once; later repeats are stored


def test_replayed_answer_carries_the_repeats_own_jsonrpc_id():
    from harness.app import _with_rpc_id
    stored = json.dumps({"jsonrpc": "2.0", "id": 7, "result": {"status": "handled"}}).encode()
    out = json.loads(_with_rpc_id(stored, json.dumps({"jsonrpc": "2.0", "id": 12, "method": "tools/call"}).encode()))
    assert out["id"] == 12 and out["result"] == {"status": "handled"}
    assert _with_rpc_id(stored, b'{"jsonrpc":"2.0","id":7}') == stored  # same id: unchanged
    assert _with_rpc_id(b"event: message", b"{}") == b"event: message"  # not JSON: unchanged
