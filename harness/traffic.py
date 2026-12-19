"""The traffic channel: every `deliver` call passes through here to the product's live version.

Guarantees:
- The same request_id twice returns the first result and changes nothing
  (stored in SQLite, so it holds across restarts).
- A repeat that arrives while the first is still being worked on waits for that same work
  instead of starting a second one.
- Each delivery is attributed to the version that actually served it.
- If work runs past the guard time, the delivery is answered `deferred` and finishes in the background.
- If every attempt fails (e.g. the world's gateway is down), the delivery is answered `deferred` and
  retried in the background for about 10 minutes; a re-sent request gets the finished result.
- While a change order is being built, a product's deliveries are held (up to HOLD_S) and then served
  by whichever version is live, so a request that arrives just after the change follows the new rule.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import defaultdict
from typing import Any, Awaitable, Callable

import httpx

from .records import Records
from .store import Store

log = logging.getLogger(__name__)

HOLD_S = 35.0          # longest a delivery waits for a change-over (the deliver deadline is 60 s)
CHANGE_MAX_S = 180.0   # a change-over that takes longer stops holding traffic
RETRY_WAITS_S = (5, 10, 20, 30, 45, 60, 90, 120, 180)  # background retries of a delivery that kept failing


class Traffic:
    def __init__(self, store: Store, records: Records, guard_s: float):
        self.store = store
        self.records = records
        self.guard_s = guard_s
        self._inflight: dict[str, asyncio.Future] = {}
        self.version_inflight: dict[tuple[str, str], int] = defaultdict(int)  # used to drain an old version
        self._http = httpx.AsyncClient(timeout=httpx.Timeout(300.0, connect=5.0))
        self._background: set[asyncio.Task] = set()
        self.changing: dict[str, float] = {}  # product_id -> when holding stops (monotonic)
        # Set by the order runner: restart a version whose process exited; returns its new base URL.
        self.revive: Callable[[str, str], Awaitable[str | None]] | None = None

    def begin_change(self, product_id: str) -> None:
        self.changing[product_id] = time.monotonic() + CHANGE_MAX_S

    def end_change(self, product_id: str) -> None:
        self.changing.pop(product_id, None)

    async def _hold(self, product_id: str) -> float:
        """Wait while the product's change-over is in progress (at most HOLD_S); seconds waited."""
        start = time.monotonic()
        while (product_id in self.changing and time.monotonic() < self.changing.get(product_id, 0)
               and time.monotonic() - start < HOLD_S):
            await asyncio.sleep(0.2)
        return time.monotonic() - start

    async def deliver(self, product_id: str, request_id: str, kind: str, virtual_now: str | None,
                      payload: dict[str, Any] | None) -> dict[str, Any]:
        started = time.monotonic()
        run_id = self.store.run_id_for_product(product_id)

        # 1. A repeat of a request already answered: the first answer, nothing else.
        existing = self.store.get_delivery(request_id)
        if existing and existing["result_json"]:
            self.store.count_repeat(request_id)
            result = json.loads(existing["result_json"])
            if result.get("status") == "deferred" and request_id not in self._inflight:
                # "deferred" was a promise, not an answer: a re-sent request gets the finished result.
                result = await self._finished(product_id, request_id, kind, virtual_now, payload, existing, result)
            self._log(run_id, request_id, product_id, kind, virtual_now, result, started, repeat=True)
            return result

        # 2. A repeat of a request still being worked on: wait for the same work.
        if request_id in self._inflight:
            self.store.count_repeat(request_id)
            result = await asyncio.shield(self._inflight[request_id])
            self._log(run_id, request_id, product_id, kind, virtual_now, result, started, repeat=True)
            return result

        # 3. A new request.
        fut: asyncio.Future = asyncio.get_running_loop().create_future()
        self._inflight[request_id] = fut
        try:
            self.store.insert_delivery({
                "request_id": request_id, "product_id": product_id, "run_id": run_id, "kind": kind,
                "virtual_now": virtual_now, "payload": payload,
            })
            work = asyncio.ensure_future(self._serve(product_id, request_id, kind, virtual_now, payload))
            try:
                result = await asyncio.wait_for(asyncio.shield(work), timeout=self.guard_s)
            except TimeoutError:
                result = {
                    "request_id": request_id,
                    "status": "deferred",
                    "served_by_version": self._routed_version(product_id) or "",
                    "summary": "Accepted; still working, will finish in the background.",
                }
                self._finish_later(request_id, work)
            if result.get("status") == "error":
                # Every attempt failed (Larkspur Run B: Sim Hours answered 502 for ~10 s and LK-37 was lost).
                # Accept it as `deferred` and keep trying in the background; a re-sent request gets the result.
                self._retry_later(product_id, request_id, kind, virtual_now, payload)
                result = {"request_id": request_id, "status": "deferred",
                          "served_by_version": result.get("served_by_version") or self._routed_version(product_id) or "",
                          "summary": "Accepted; a temporary failure is being retried in the background."}
            latency_ms = int((time.monotonic() - started) * 1000)
            if result.get("status") != "error":
                self.store.answer_delivery(request_id, result, latency_ms)
            self._log(run_id, request_id, product_id, kind, virtual_now, result, started)
            public = self._public(result)
            fut.set_result(public)
            return public
        except Exception as exc:  # never leave a waiter hanging
            public = {"request_id": request_id, "status": "rejected", "served_by_version": "",
                      "summary": f"harness error: {type(exc).__name__}"}
            fut.set_result(public)
            self._log(run_id, request_id, product_id, kind, virtual_now, {**public, "status": "error"}, started)
            return public
        finally:
            self._inflight.pop(request_id, None)

    async def _finished(self, product_id: str, request_id: str, kind: str, virtual_now: str | None,
                        payload: dict[str, Any] | None, existing: dict[str, Any],
                        first: dict[str, Any]) -> dict[str, Any]:
        """The final answer for a request first answered `deferred`: the background result if it is in,
        else the request served again (safe: the product keeps each ticket's decision and keys every
        side effect). Still unfinished, or failing: the first answer, unchanged."""
        if existing.get("final_json"):
            final = json.loads(existing["final_json"])
            if final.get("status") in ("handled", "rejected"):
                return self._public({**final, "request_id": request_id})
        try:
            res = await asyncio.wait_for(self._serve(product_id, request_id, kind, virtual_now, payload),
                                         timeout=self.guard_s)
        except Exception as exc:  # TimeoutError included
            log.info("re-sent deferred %s still unfinished: %s", request_id, type(exc).__name__)
            return first
        if res.get("status") in ("handled", "rejected"):
            self.store.finish_delivery(request_id, res)
            return self._public({**res, "request_id": request_id})
        return first

    async def _serve(self, product_id: str, request_id: str, kind: str, virtual_now: str | None,
                     payload: dict[str, Any] | None, attempts: int = 4) -> dict[str, Any]:
        """Serve on the live version; a failed attempt is tried again (on whichever version is live
        then). Safe because the product's side effects carry idempotency keys."""
        result: dict[str, Any] = {}
        waited = await self._hold(product_id)
        if waited > 0.5:
            log.info("delivery %s held %.1fs for the change-over of %s", request_id, waited, product_id)
        for attempt in range(attempts):
            result = await self._serve_once(product_id, request_id, kind, virtual_now, payload)
            if result.get("status") != "error":
                return result
            await asyncio.sleep(1.0 * (attempt + 1))
        return result

    async def _serve_once(self, product_id: str, request_id: str, kind: str, virtual_now: str | None,
                          payload: dict[str, Any] | None) -> dict[str, Any]:
        live = self.store.live_version(product_id)
        if not live:
            return {"request_id": request_id, "status": "rejected", "served_by_version": "",
                    "summary": f"no live version for product {product_id}"}
        version = live["version"]
        key = (product_id, version)
        self.version_inflight[key] += 1
        try:
            resp = await self._http.post(
                f"{live['base_url']}/deliver",
                json={"request_id": request_id, "kind": kind, "virtual_now": virtual_now, "payload": payload or {}},
            )
            resp.raise_for_status()
            body = resp.json()
        except Exception as exc:
            # Not stored as the answer, so a retry with the same request_id tries again; the app's own
            # idempotency keys stop a second side effect.
            if isinstance(exc, httpx.TransportError) and self.revive is not None:
                await self._revive(product_id, version, live)
            return {"request_id": request_id, "status": "error", "served_by_version": version,
                    "summary": f"version {version} failed: {type(exc).__name__}: {exc}"[:500]}
        finally:
            self.version_inflight[key] -= 1
        return {
            "request_id": request_id,
            "status": body.get("status", "rejected"),
            "served_by_version": version,
            "summary": body.get("summary", ""),
        }

    async def _revive(self, product_id: str, version: str, live: dict[str, Any]) -> None:
        """The version could not be reached: if its process has exited, start it again (same code and
        data) and route to its new address; the caller's next attempt then reaches it."""
        try:
            base = await self.revive(product_id, version)
        except Exception as exc:
            log.error("could not restart %s %s: %s", product_id, version, exc)
            return
        if base:
            self.store.upsert_version(product_id, version, base, live.get("commit_sha"), "live")
            log.warning("restarted %s %s at %s", product_id, version, base)

    def _routed_version(self, product_id: str) -> str | None:
        live = self.store.live_version(product_id)
        return live["version"] if live else None

    def _retry_later(self, product_id: str, request_id: str, kind: str, virtual_now: str | None,
                     payload: dict[str, Any] | None) -> None:
        async def again() -> None:
            for wait_s in RETRY_WAITS_S:
                await asyncio.sleep(wait_s)
                res = await self._serve(product_id, request_id, kind, virtual_now, payload, attempts=2)
                if res.get("status") != "error":
                    self.store.finish_delivery(request_id, res)
                    log.info("delivery %s finished in the background: %s", request_id, res.get("status"))
                    return
            log.warning("delivery %s still failing after background retries", request_id)

        task = asyncio.ensure_future(again())
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    def _finish_later(self, request_id: str, work: asyncio.Future) -> None:
        def done(task: asyncio.Future) -> None:
            try:
                final = task.result()
            except Exception as exc:
                final = {"status": "error", "summary": repr(exc)}
            self.store.finish_delivery(request_id, final)

        work.add_done_callback(done)

    @staticmethod
    def _public(result: dict[str, Any]) -> dict[str, Any]:
        out = dict(result)
        if out.get("status") not in ("handled", "deferred", "rejected"):
            out["status"] = "rejected"  # the contract has exactly these three
        out["served_by_version"] = out.get("served_by_version") or ""
        out["summary"] = (out.get("summary") or "")[:2000]  # contract: summary <= 2,000 chars
        return out

    def _log(self, run_id: str | None, request_id: str, product_id: str, kind: str, virtual_now: str | None,
             result: dict[str, Any], started: float, repeat: bool = False) -> None:
        self.records.delivery(run_id or "no-run", {
            "request_id": request_id,
            "product_id": product_id,
            "kind": kind,
            "virtual_now": virtual_now,
            "status": result.get("status"),
            "served_by_version": result.get("served_by_version"),
            "summary": result.get("summary"),
            "latency_ms": int((time.monotonic() - started) * 1000),
            "repeat": repeat,
        })
