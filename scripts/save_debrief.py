"""Keep the graded part of a Sim Hours debrief (the server-verified replay of a run) as evidence.

    uv run python scripts/save_debrief.py <debrief.json> [...]

Writes results/debriefs/<run_id>.json with the grade (composite, axes, misses per phase), how the
people were explored, and the replay's own verification flags. The full step-by-step replay is left
out (hundreds of KB per run); Sim Hours serves it again from the run id.
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEEP = ("run_id", "verified", "reexecuted", "grade_match", "kernel_match", "engine_match", "chain_ok",
        "baseline", "final_submission", "hidden_event_counts")

for path in sys.argv[1:]:
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(d, list):  # the tool's wrapper: [{"type": "text", "text": "<json>"}]
        d = json.loads(d[0]["text"])
    out = {k: d.get(k) for k in KEEP}
    out["grade"] = d["grade"]
    out["exploration_people"] = (d.get("exploration") or {}).get("people")
    out["steps_kept"] = "left out; Sim Hours serves the full replay from the run id"
    dest = ROOT / "results" / "debriefs" / f"{d['run_id']}.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(dest.name, d["grade"]["composite"])
