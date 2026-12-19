"""One running version of the box desk: POST /deliver, GET /healthz.

Started by the harness with MOLD_PATH, PRODUCT_VERSION, DATA_DIR (shared by every version of the
product), WORLD_MCP_URL, WORLD_APP_TOKEN and PORT.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from .service import BoxDesk
from .state import State
from .world import WorldClient

log = logging.getLogger("box_desk")


def build_app() -> Starlette:
    mold = json.loads(Path(os.environ["MOLD_PATH"]).read_text(encoding="utf-8"))
    version = os.environ.get("PRODUCT_VERSION", mold.get("version", "0.0.0"))
    world = WorldClient(os.environ.get("WORLD_MCP_URL", ""), os.environ.get("WORLD_APP_TOKEN", ""))
    state = State(Path(os.environ.get("DATA_DIR", "data")) / "desk.db")
    desk = BoxDesk(world, state, mold["policies"], version)
    poll_s = float(os.environ.get("APPROVAL_POLL_S", "20"))

    async def poll_forever() -> None:
        while True:
            await asyncio.sleep(poll_s)
            try:
                await desk.poll_approvals()
            except Exception:
                log.exception("approval poll failed")

    @asynccontextmanager
    async def lifespan(_app):
        poller = asyncio.create_task(poll_forever()) if poll_s > 0 else None
        try:
            yield
        finally:
            if poller:
                poller.cancel()

    async def deliver(request: Request) -> JSONResponse:
        body = await request.json()
        try:
            result = await desk.handle(str(body.get("request_id", "")), str(body.get("kind", "")),
                                       body.get("virtual_now"), body.get("payload") or {})
        except Exception as exc:
            log.exception("delivery %s failed", body.get("request_id"))
            return JSONResponse({"status": "error", "summary": f"{type(exc).__name__}: {exc}"[:400]}, status_code=500)
        return JSONResponse({**result, "version": version})

    async def healthz(_: Request) -> JSONResponse:
        return JSONResponse({"ok": True, "version": version, "policies": len(desk.policies)})

    app = Starlette(routes=[Route("/deliver", deliver, methods=["POST"]), Route("/healthz", healthz)],
                    lifespan=lifespan)
    app.state.desk = desk
    return app


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    uvicorn.run(build_app(), host="127.0.0.1", port=int(os.environ["PORT"]), log_level="warning")


if __name__ == "__main__":
    main()
