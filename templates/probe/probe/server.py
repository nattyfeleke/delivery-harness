"""The probe: one running version for a client with no product yet. POST /deliver, GET /healthz.

It moves nothing. Each delivery (and each webhook the harness passes on) is logged in full,
answered `deferred`, and then looked into with read-only world calls whose arguments come from
what the delivery carried. Everything goes to DATA_DIR/probe.jsonl, so the next product can be
built from what the live world actually sends.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from .explore import candidate_calls, collect_values, is_read_only, required_args
from .world import WorldClient

log = logging.getLogger("probe")


class Probe:
    def __init__(self, world: WorldClient | None, data_dir: Path, version: str):
        self.world = world
        self.version = version
        data_dir.mkdir(parents=True, exist_ok=True)
        self.path = data_dir / "probe.jsonl"
        self.tools: dict[str, dict[str, Any]] = {}
        self.done: set[str] = set()
        self.tasks: set[asyncio.Task] = set()

    def write(self, entry: dict[str, Any]) -> None:
        entry = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "version": self.version, **entry}
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, default=str, ensure_ascii=False) + "\n")

    async def start(self) -> None:
        if self.world is None or not self.world.mcp_url.startswith("http"):
            return
        try:
            listed = await self.world.list_tools()
            self.tools = {t["name"]: (t.get("input_schema") or {}) for t in listed}
            self.write({"type": "tools", "tools": listed})
        except Exception as exc:
            self.write({"type": "tools_error", "error": str(exc)[:500]})
            return
        for name, schema in sorted(self.tools.items()):  # lookups that need no argument (policy lists ...)
            if is_read_only(name) and not required_args(schema):
                await self.lookup(name, {}, "startup")

    async def lookup(self, tool: str, args: dict[str, Any], why: str) -> Any:
        try:
            res = await self.world.call(tool, args)
            self.write({"type": "lookup", "why": why, "tool": tool, "args": args, "result": res})
            return res
        except Exception as exc:
            self.write({"type": "lookup_error", "why": why, "tool": tool, "args": args, "error": str(exc)[:1000]})
            return None

    async def look_into(self, request_id: str, payload: dict[str, Any]) -> None:
        if self.world is None or not self.tools:
            return
        known: dict[str, set[str]] = {}
        collect_values(payload, known)
        for _round in range(3):
            calls = candidate_calls(self.tools, known, self.done)
            if not calls:
                break
            for tool, args in calls:
                res = await self.lookup(tool, args, request_id)
                if res is not None:
                    collect_values(res, known)

    def handle(self, body: dict[str, Any]) -> dict[str, Any]:
        rid = str(body.get("request_id", ""))
        self.write({"type": "delivery", "request_id": rid, "kind": body.get("kind"),
                    "virtual_now": body.get("virtual_now"), "payload": body.get("payload")})
        task = asyncio.create_task(self.look_into(rid, body.get("payload") or {}))
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return {"request_id": rid, "status": "deferred",
                "summary": "Received and logged; no action taken (read-only probe)."}


def build_app() -> Starlette:
    mold = json.loads(Path(os.environ["MOLD_PATH"]).read_text(encoding="utf-8"))
    version = os.environ.get("PRODUCT_VERSION", mold.get("version", "0.0.0"))
    url, token = os.environ.get("WORLD_MCP_URL", ""), os.environ.get("WORLD_APP_TOKEN", "")
    probe = Probe(WorldClient(url, token) if url and token else None,
                  Path(os.environ.get("DATA_DIR", "data")), version)

    @asynccontextmanager
    async def lifespan(_app):
        starter = asyncio.create_task(probe.start())
        try:
            yield
        finally:
            starter.cancel()

    async def deliver(request: Request) -> JSONResponse:
        body = await request.json()
        return JSONResponse({**probe.handle(body), "version": version})

    async def healthz(_: Request) -> JSONResponse:
        return JSONResponse({"ok": True, "version": version, "tools": len(probe.tools)})

    app = Starlette(routes=[Route("/deliver", deliver, methods=["POST"]), Route("/healthz", healthz)],
                    lifespan=lifespan)
    app.state.probe = probe
    return app


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    uvicorn.run(build_app(), host="127.0.0.1", port=int(os.environ["PORT"]), log_level="warning")


if __name__ == "__main__":
    main()
