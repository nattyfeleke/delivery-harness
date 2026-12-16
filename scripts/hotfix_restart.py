"""Emergency: start a fixed copy of a live product version on a new port and route traffic to it.

Used once on 15 Dec during run 01a27a42 when v1.0.0 could not read Sim Hours' {"ok","data"} answer
envelope. Leaves the old process running (idle); the harness's traffic reads base_url per call.
Usage: uv run python scripts/hotfix_restart.py <product_id> <version>
"""
import json, os, socket, sqlite3, subprocess, sys, time
from pathlib import Path
import httpx
from dotenv import load_dotenv

root = Path(__file__).resolve().parents[1]
load_dotenv(root / ".env")
pid, version = sys.argv[1], sys.argv[2]
db = sqlite3.connect(root / "var" / "harness.db")
world = json.loads(db.execute("SELECT world_json FROM orders WHERE product_id=? AND kind='new_product'",
                              (pid,)).fetchone()[0])
ws = root / "var" / "workspace" / pid
frozen = ws / "versions" / version
s = socket.socket(); s.bind(("127.0.0.1", 0)); port = s.getsockname()[1]; s.close()
env = {**os.environ, "MOLD_PATH": str(frozen / "mold.json"), "PRODUCT_VERSION": version,
       "DATA_DIR": str(ws / "data"), "PORT": str(port), "WORLD_MCP_URL": world.get("mcp_url", ""),
       "WORLD_APP_TOKEN": world.get("app_token", ""), "PYTHONPATH": str(frozen)}
for k in ("SIMHOURS_SECRET", "SIMHOURS_SIGNING_SECRET"):
    env.pop(k, None)
out = open(ws / "logs" / f"{version}-hotfix.log", "a", encoding="utf-8")
proc = subprocess.Popen([sys.executable, "-m", "refund_desk"], cwd=frozen, env=env, stdout=out,
                        stderr=subprocess.STDOUT, creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
base = f"http://127.0.0.1:{port}"
for _ in range(120):
    try:
        if httpx.get(f"{base}/healthz", timeout=2).json().get("ok"):
            break
    except Exception:
        pass
    time.sleep(0.5)
else:
    sys.exit("hotfix version did not become healthy")
db.execute("UPDATE versions SET base_url=? WHERE product_id=? AND version=?", (base, pid, version))
db.commit()
print(f"hotfix {pid} v{version} live at {base} (pid {proc.pid})")
