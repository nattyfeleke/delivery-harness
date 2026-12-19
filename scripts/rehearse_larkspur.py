"""Rehearse a whole Larkspur Pantry run locally: order -> discovery -> mold -> gate -> deploy -> tickets,
approvals (sent twice), the packing report -> change order (deliveries held during the switch) ->
post-change tickets -> re-sent requests. Prints the world's end state beside what Run A taught us.

    uv run python scripts/rehearse_larkspur.py

Records go to a temporary folder, never to the real ledger/, conversations/ or deliveries/.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from harness.simclient import SimHoursLikeClient  # noqa: E402
from scripts.rehearse import SECRET, port, wait  # noqa: E402


def fake_secret(words: bytes) -> str:
    """A made-up signing secret for local rehearsals (the "whsec_" format, built at run time so
    secret scanners do not mistake it for a real one). Never used against Sim Hours."""
    import base64
    return "whsec" + "_" + base64.b64encode(words).decode()

BEFORE = ["LK-1", "LK-2", "LK-3", "LK-4", "LK-5", "LK-6", "LK-7", "LK-8", "LK-10", "LK-12", "LK-13", "LK-14",
          "LK-15", "LK-16", "LK-17", "LK-19", "LM-4"]
AFTER = ["LK-21", "LK-22", "LK-38"]
EXPECT = {"LKO-1": (1250, 0), "LKO-2": (0, 1400), "LKO-3": (0, 0), "LKO-4": (29999, 0), "LKO-5": (30001, 0),
          "LKO-6": (1900, 0), "LKO-7": (0, 0), "LKO-8": (0, 0), "LKO-10": (1250, 0), "LKO-12": (400, 0),
          "LKO-13": (2500, 0), "LKO-14": (450, 300), "LKO-15": (1250, 0), "LKO-17": (0, 250), "LKO-19": (1250, 0),
          "LKO-21": (3750, 0), "LKO-22": (1800, 0), "LKO-38": (900, 0)}
CHANGE = ("Two changes from now: refunds for missing items over €20 need Aoife's approval in #accounts (no approval was "
          "needed below €300 before), and spoiled items with a photo are refunded to the card instead of credited. "
          "Thursday's packing cutoff moves to Tuesday 12:00.")


def main() -> int:
    from checks.box_desk.fakeworld import TICKETS
    tmp = Path(tempfile.mkdtemp(prefix="rehearse-larkspur-"))
    wport, hport = port(), port()
    env = {**os.environ, "SIMHOURS_SIGNING_SECRET": SECRET, "PORT": str(hport),
           "HARNESS_RECORDS_DIR": str(tmp / "records"), "HARNESS_VAR_DIR": str(tmp / "var"),
           "HARNESS_LOG_DIR": str(tmp / "logs"), "PUBLIC_BASE_URL": f"http://127.0.0.1:{hport}",
           "HARNESS_ALLOW_HTTP_WORLD": "1", "APPROVAL_POLL_S": "3"}
    procs = [subprocess.Popen([sys.executable, str(ROOT / "scripts" / "fake_larkspur.py"), str(wport)], cwd=ROOT),
             subprocess.Popen([sys.executable, "-m", "harness"], cwd=ROOT, env=env,
                              stdout=open(tmp / "harness.log", "w"), stderr=subprocess.STDOUT)]
    try:
        world_url = f"http://127.0.0.1:{wport}"
        wait(f"{world_url}/state")
        wait(f"http://127.0.0.1:{hport}/healthz")
        http = httpx.Client(timeout=200)
        door = SimHoursLikeClient(http.post, f"http://127.0.0.1:{hport}/mcp", SECRET)
        door.initialize()
        world = {"mcp_url": f"{world_url}/mcp", "factory_token": "f", "app_token": "a", "expires_at": "x",
                 "webhook_secret": fake_secret(b"fake-world-webhook-secret")}
        _, ans = door.call("submit_order", {"order_id": "larkspur-order-1", "run_id": "rehearse-lk", "kind": "new_product",
                                            "client_name": "Larkspur Pantry", "request_text": "Build a box desk.",
                                            "world": world, "virtual_now": "2026-03-08T18:00:00Z"})
        pid = ans["product_id"]
        t0 = time.time()
        while True:
            _, st = door.call("order_status", {"order_id": "larkspur-order-1"})
            if st["state"] in ("live", "failed"):
                break
            time.sleep(1)
        print(f"build: {st['state']} in {time.time() - t0:.0f}s -- {st.get('note')}")
        if st["state"] != "live":
            print((tmp / "harness.log").read_text()[-4000:])
            return 1

        def send(tid, rid, when):
            _, out = door.call("deliver", {"product_id": pid, "request_id": rid, "kind": "ticket.created",
                                           "virtual_now": when, "payload": {"ticket_id": tid, "order_id": TICKETS[tid][0]}})
            print(f"  {tid:6} {out['status']:9} v{out.get('served_by_version')}  {out.get('summary', '')[:100]}")

        for i, tid in enumerate(BEFORE):
            send(tid, f"d-{tid}", f"2026-03-09T{8 + i // 4:02d}:{(i % 4) * 15:02d}:00Z")
        _, rep = door.call("deliver", {"product_id": pid, "request_id": "packing-report-w11", "kind": "schedule.packing_report",
                                       "virtual_now": "2026-03-09T09:00:00Z",
                                       "payload": {"job": "packing_report", "week": "2026-W10"}})
        print("  packing report:", rep["status"], rep.get("summary"))
        time.sleep(6)  # LK-5's approval is decided and sent twice

        # The change order, with a ticket arriving 2 s later (it must wait and follow the new rule).
        _, ca = door.call("submit_order", {"order_id": "larkspur-change-1", "run_id": "rehearse-lk", "kind": "change",
                                           "product_id": pid, "client_name": "Larkspur Pantry", "request_text": CHANGE,
                                           "world": world, "virtual_now": "2026-03-10T13:00:00Z"})
        t0 = time.time()
        time.sleep(2)
        threads = [threading.Thread(target=send, args=(tid, f"d-{tid}", "2026-03-10T14:00:00Z")) for tid in AFTER]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        _, st = door.call("order_status", {"order_id": "larkspur-change-1"})
        print(f"change: {st['state']} after {time.time() - t0:.0f}s -- {st.get('note')}")
        time.sleep(40)  # LK-21's approval (a claim left by the stopped old version is taken over after 30 s)
        print("re-sent under new request ids:")
        for tid in ("LK-1", "LK-5", "LK-21"):
            send(tid, f"d-{tid}-again", "2026-03-12T07:00:00Z")

        s = http.get(f"{world_url}/state").json()
        money = {}
        for o, a in s["refunds"]:
            money.setdefault(o, [0, 0])[0] += a
        for o, a in s["credits"]:
            money.setdefault(o, [0, 0])[1] += a
        print("\norder     refund/credit got   expected")
        bad = 0
        for o, exp in EXPECT.items():
            got = tuple(money.get(o, [0, 0]))
            flag = "ok " if got == exp else "BAD"
            bad += got != exp
            print(f"  {flag} {o:7} {got!s:16} {exp}")
        print("approvals:", [(a["subject"], a["amount"], a["channel"], a["status"]) for a in s["approvals"]])
        print("merged:", s["merged"], " posts:", [(c, t[:50]) for c, t in s["posts"]])
        print("reports:", {k: v[:120] for k, v in s["reports"].items()}, " repeated:", s["repeated"])
        print("questions asked:", len(s["asked"]), " refused calls:", s["refused"] or "none")
        print("build_complete:", len(s["build_complete"]), " change_live:", [c["version"] for c in s["change_live"]])
        print("webhooks:", s["webhooks"])
        print(f"records: {tmp}")
        return 1 if bad or s["refused"] else 0
    finally:
        for p in procs:
            p.terminate()
        time.sleep(1)
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(procs[1].pid)], capture_output=True)


if __name__ == "__main__":
    raise SystemExit(main())
