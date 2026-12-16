"""The front door: an MCP server implementing Factory contract v1.

Tools: describe, submit_order, order_status, deliver.
Signature checking happens before any of these run (see app.py).
"""

from __future__ import annotations

import json
import logging
from typing import Any

from mcp.server.mcpserver import MCPServer

from . import __version__
from .config import Settings
from .orders import OrderRunner, product_id_for
from .records import Records
from .store import Store
from .traffic import Traffic

log = logging.getLogger(__name__)

ORDER_STATES = {"queued", "discovering", "building", "testing", "deploying", "live", "failed"}

# What this harness can route stages to. Kept honest: only what is actually wired.
HARNESSES = ["delivery-harness-stage-loop", "template-instantiation", "examiner-checks"]
MODELS = ["gemini-3.5-flash-lite", "mistral-small-latest"]


def build_server(settings: Settings, store: Store, records: Records, traffic: Traffic,
                 runner: OrderRunner) -> MCPServer:
    server = MCPServer(name="delivery-harness", version=__version__,
                       instructions="Factory contract v1 front door.")

    @server.tool(description="Describe this harness (Factory contract v1).")
    async def describe() -> dict[str, Any]:
        return {
            "contract_version": "1",
            "name": "delivery-harness",
            "version": __version__,
            "repo_url": settings.repo_url,
            "harnesses": HARNESSES,
            "models": MODELS,
        }

    @server.tool(description="Place an order for a new product or a change. Answers at once; works in the background.")
    async def submit_order(
        order_id: str,
        run_id: str,
        kind: str,
        client_name: str = "",
        request_text: str = "",
        world: dict[str, Any] | None = None,
        virtual_now: str | None = None,
        product_id: str | None = None,
        model_gateway: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        existing = store.get_order(order_id)
        if existing and existing["run_id"] == run_id:  # the same order_id twice in one run is one order
            return json.loads(existing["answer_json"])
        if existing:  # a new run reusing an order id: the earlier run is over, move it aside
            store.archive_run(existing["run_id"])

        if kind not in ("new_product", "change"):
            return {"accepted": False, "product_id": product_id or "", "message": f"unknown kind {kind!r}"}
        if kind == "change":
            if not product_id:
                return {"accepted": False, "product_id": "", "message": "a change order needs product_id"}
            pid = product_id
        else:
            pid = product_id or product_id_for(client_name, order_id, run_id)

        answer = {"accepted": True, "product_id": pid,
                  "message": f"{kind} order accepted; work continues in the background"}
        order = {
            "order_id": order_id, "run_id": run_id, "kind": kind, "product_id": pid,
            "client_name": client_name, "request_text": request_text, "world": world or {},
            "virtual_now": virtual_now, "model_gateway": model_gateway,
        }
        if not store.insert_order(order, answer):  # lost a race with an identical call
            return json.loads(store.get_order(order_id)["answer_json"])
        records.order({**order, "answer": answer,
                       "model_gateway_offered": bool(model_gateway)})
        runner.start(order_id)
        return answer

    @server.tool(description="The state of an order.")
    async def order_status(order_id: str) -> dict[str, Any]:
        # factory@1.0.0 schema guide: state is required; stage, note and release are optional strings,
        # and release is the version string ("1.0.0"), not an object. Optional fields are left out
        # rather than sent as null, which the contract check's output_schema rule refuses.
        order = store.get_order(order_id)
        if not order:
            return {"state": "failed", "stage": "unknown", "note": f"unknown order_id {order_id}"}
        answer: dict[str, Any] = {
            "state": order["state"],
            "stage": order["stage"] or order["state"],
            "note": order["note"] or "",
        }
        if order["release_json"]:
            version = json.loads(order["release_json"]).get("version")
            if version:
                answer["release"] = str(version)
        return answer

    @server.tool(description="Deliver live traffic to a product's live version.")
    async def deliver(
        product_id: str,
        request_id: str,
        kind: str,
        virtual_now: str | None = None,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        return await traffic.deliver(product_id, request_id, kind, virtual_now, payload)

    return server
