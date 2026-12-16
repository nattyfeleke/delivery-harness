"""Re-serve a run's deliveries that never got an answer (the app failed), through the front door.

Calls the harness's own `deliver`, signed the way Sim Hours signs, with the original request_id,
payload and virtual_now, so the same dedupe and records apply. The app's idempotency keys stop a
second side effect. Usage: uv run python scripts/retry_failed.py <run_id_prefix> [request_id ...]
"""
import json, os, sqlite3, sys
from pathlib import Path
import httpx
from dotenv import load_dotenv

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root))
load_dotenv(root / ".env")
from harness.simclient import SimHoursLikeClient

run, only = sys.argv[1], set(sys.argv[2:])
db = sqlite3.connect(root / "var" / "harness.db")
rows = db.execute("SELECT request_id, product_id, kind, virtual_now, payload_json FROM deliveries "
                  "WHERE run_id LIKE ? AND result_json IS NULL ORDER BY virtual_now", (run + "%",)).fetchall()
secret = os.environ["SIMHOURS_SIGNING_SECRET"].split(",")[0].strip()
with httpx.Client(timeout=120) as h:
    c = SimHoursLikeClient(h.post, f"http://127.0.0.1:{os.environ.get('PORT', '8787')}/mcp", secret)
    c.initialize()
    for rid, pid, kind, vnow, payload in rows:
        if only and rid not in only:
            continue
        status, out = c.call("deliver", {"product_id": pid, "request_id": rid, "kind": kind,
                                         "virtual_now": vnow, "payload": json.loads(payload or "{}")})
        print(rid, status, out.get("status"), str(out.get("summary"))[:160].replace("\n", " "), flush=True)
