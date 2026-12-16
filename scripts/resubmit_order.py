"""Hand a run's submit_order (copied from the run page's `endpoint.called` payload) to the local
harness, signed like Sim Hours signs it. Used when the harness lost an order (Halden run 2, 15 Dec:
the order was taken for a repeat of run 1's). Prints no secrets.

    uv run python scripts/resubmit_order.py var/run2_submit.json [http://127.0.0.1:8787/mcp]
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from harness.simclient import SimHoursLikeClient  # noqa: E402


def find_args(o):
    """The submit_order arguments: the dict holding order_id, run_id and kind, wherever it sits."""
    if isinstance(o, str):
        try:
            return find_args(json.loads(o))
        except ValueError:
            return None
    if isinstance(o, dict):
        if {"order_id", "run_id", "kind"} <= set(o):
            return o
        for v in o.values():
            if (found := find_args(v)) is not None:
                return found
    if isinstance(o, list):
        for v in o:
            if (found := find_args(v)) is not None:
                return found
    return None


def main() -> None:
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    raw = Path(sys.argv[1]).read_text(encoding="utf-8-sig")
    args = find_args(json.loads(raw))
    if not args:
        sys.exit("no submit_order arguments (order_id, run_id, kind) found in that file")
    world = args.get("world") or {}
    print("order:", args["order_id"], "| run:", args["run_id"], "| kind:", args["kind"],
          "| client:", args.get("client_name"), "| world keys:", sorted(world),
          "| expires:", world.get("expires_at"))
    url = sys.argv[2] if len(sys.argv) > 2 else f"http://127.0.0.1:{os.getenv('PORT', '8787')}/mcp"
    with httpx.Client(timeout=60) as http:
        client = SimHoursLikeClient(http.post, url, os.environ["SIMHOURS_SIGNING_SECRET"])
        client.initialize()
        status, out = client.call("submit_order", args)
        print("submit_order:", status, out)
        status, out = client.call("order_status", {"order_id": args["order_id"]})
        print("order_status:", status, out)


if __name__ == "__main__":
    main()
