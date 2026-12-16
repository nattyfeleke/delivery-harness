"""Call a running front door the way Sim Hours does, and print what it answers.

    uv run python scripts/selfcheck.py                      # http://127.0.0.1:8787/mcp
    uv run python scripts/selfcheck.py https://<tunnel>/mcp # through the tunnel

Uses SIMHOURS_SECRET from .env to sign. Does not place a real order (no world is called).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import httpx
from dotenv import load_dotenv

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from harness.simclient import SimHoursLikeClient  # noqa: E402


def main() -> int:
    load_dotenv(Path(__file__).resolve().parent.parent / ".env")
    url = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8787/mcp"
    secret = (os.environ.get("SIMHOURS_SIGNING_SECRET") or os.environ.get("SIMHOURS_SECRET") or "").split(",")[0].strip()
    with httpx.Client(timeout=30) as http:
        health = http.get(url.rsplit("/mcp", 1)[0] + "/healthz")
        print("healthz:", health.status_code, health.text)
        client = SimHoursLikeClient(http.post, url, secret or None)
        client.initialize()
        print("describe (unsigned):", client.call("describe", sign_it=False)[0], "(401 once a secret is set)")
        if not secret:
            print("SIMHOURS_SIGNING_SECRET not set: skipping the signed checks.")
            return 0
        print("describe (signed):  ", client.call("describe"))
        print("order_status:       ", client.call("order_status", {"order_id": "selfcheck-unknown"}))
        print("unsigned call should be 401:        ", client.call("order_status", {"order_id": "x"},
                                                                    sign_it=False)[0])
        print("hour-old call should be 401:        ", client.call("describe", timestamp=int(__import__("time").time()) - 3600)[0])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
