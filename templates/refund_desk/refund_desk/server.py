"""One running version of the refund desk: POST /deliver, GET /healthz.

Started by the harness with:
    MOLD_PATH        the mold (JSON) this version was built from
    PRODUCT_VERSION  e.g. 1.0.0
    DATA_DIR         shared state directory (the same for every version of the product)
    WORLD_MCP_URL, WORLD_APP_TOKEN   the live services
    PORT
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

from .models import ModelClient
from .service import RefundDesk
from .state import State
from .world import WorldClient
from .worldapi import Services

log = logging.getLogger("refund_desk")


def build_app() -> Starlette:
    mold = json.loads(Path(os.environ["MOLD_PATH"]).read_text(encoding="utf-8"))
    version = os.environ.get("PRODUCT_VERSION", mold.get("version", "0.0.0"))
    services = Services(WorldClient(os.environ["WORLD_MCP_URL"], os.environ["WORLD_APP_TOKEN"]),
                        cents=(mold.get("money_unit") or mold["policies"][-1].get("money_unit") or "cents") == "cents")
    state = State(Path(os.environ.get("DATA_DIR", "data")) / "desk.db")
    desk = RefundDesk(services, state, mold["policies"], version, ModelClient())
    ready = {"ok": False}

    poll_s = float(os.environ.get("APPROVAL_POLL_S", "20"))

    async def poll_approvals_forever() -> None:
        # Backstop for approval.decided webhooks that never arrive (a changed tunnel, a lost call).
        while True:
            await asyncio.sleep(poll_s)
            try:
                await desk.poll_approvals()
            except Exception:
                log.exception("approval poll failed")

    @asynccontextmanager
    async def lifespan(_app):
        await services.load_schemas()
        ready["ok"] = True
        poller = asyncio.create_task(poll_approvals_forever()) if poll_s > 0 else None
        try:
            yield
        finally:
            if poller:
                poller.cancel()

    async def deliver(request: Request) -> JSONResponse:
        body = await request.json()
        try:
            result = await desk.handle(body["request_id"], body.get("kind", ""), body.get("virtual_now"),
                                       body.get("payload") or {})
        except Exception as exc:
            log.exception("delivery %s failed", body.get("request_id"))
            return JSONResponse({"status": "error", "summary": f"{type(exc).__name__}: {exc}"[:400]}, status_code=500)
        return JSONResponse({**result, "version": version})

    async def healthz(_: Request) -> JSONResponse:
        return JSONResponse({"ok": ready["ok"], "version": version, "schemas": len(services.schemas),
                             "models": [p.name for p in desk.model.providers] if desk.model else []},
                            status_code=200 if ready["ok"] else 503)

    return Starlette(routes=[Route("/deliver", deliver, methods=["POST"]), Route("/healthz", healthz)],
                     lifespan=lifespan)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    uvicorn.run(build_app(), host="127.0.0.1", port=int(os.environ["PORT"]), log_level="warning")


if __name__ == "__main__":
    main()
