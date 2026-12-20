"""Write RELEASES.md and the tables in RESULTS.md from the records, never by hand.

    uv run python scripts/make_reports.py

Sources: releases/releases.jsonl, ledger/*.jsonl, results/debriefs/*.json, deliveries/*.jsonl.
RESULTS.md keeps its prose; only the part between the `tables:start` and `tables:end` markers is
rewritten.
"""

from __future__ import annotations

import json
import statistics
from datetime import datetime
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
START, END = "<!-- tables:start (scripts/make_reports.py) -->", "<!-- tables:end -->"
CLIENT = {"halden-trail": "Halden Trail (Wed)", "larkspur-pantry": "Larkspur Pantry (Fri)"}
RUN_NAME = {
    "01a27a42": "Halden run 1", "01a27e08": "Halden run 3", "01a27ea3": "Halden run 4",
    "01a28870": "Larkspur A", "01a2890e": "Larkspur B", "01a28a1e": "Larkspur C",
    "01a28afe": "Larkspur D", "01a28c31": "Larkspur run 01a28c31", "01a28ef4": "Larkspur E", "01a28f8a": "Larkspur F", "01a29016": "Larkspur G",
}


def jsonl(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def client_of(pid: str) -> str:
    return next((v for k, v in CLIENT.items() if pid.startswith(k)), pid)


def run_name(run_id: str) -> str:
    return RUN_NAME.get((run_id or "")[:8], (run_id or "")[:8])


def ledger() -> list[dict]:
    rows = []
    for f in sorted((ROOT / "ledger").glob("*.jsonl")):
        rows += jsonl(f)
    return rows


def releases_md(led: list[dict]) -> str:
    rels = jsonl(ROOT / "releases" / "releases.jsonl")
    by_commit = defaultdict(dict)
    for r in led:
        if r.get("commit"):
            by_commit[r["commit"]][r["stage"]] = r
    out = ["# Releases", "",
           "Every release the harness made, written by `scripts/make_reports.py` from "
           "`releases/releases.jsonl` and `ledger/`. Each version is a commit by `delivery-harness[bot]` "
           "in the product's own repository (attached under `products/<product_id>/`: a git bundle, "
           "its issues and its commit log), and its mold is in `molds/<product_id>/<version>.json`.",
           "", "Times are UTC. A release goes out only after the held-out gate passes (`evaluate`).", ""]
    for client in CLIENT.values():
        rows = [r for r in rels if client_of(r["product_id"]) == client]
        if not rows:
            continue
        out += [f"## {client}", "",
                "| Released (UTC) | Run | Product | Version | Kind | Commit | Issue | Gate | Mold | Ledger |",
                "|---|---|---|---|---|---|---|---|---|---|"]
        for r in sorted(rows, key=lambda r: r.get("released_at") or r["recorded_at"]):
            st = by_commit.get(r.get("commit_sha") or "", {})
            issue = (st.get("implement") or {}).get("issue", "")
            ev = st.get("evaluate") or {}
            gate = ev.get("note", "")
            if isinstance(ev.get("gate"), dict):
                runs = ev["gate"].get("runs") or []
                gate = f"{'passed' if ev['gate'].get('passed') else 'FAILED'} ({len(runs)} runs: " + \
                       ", ".join((x.get("summary") or "").split(" in ")[0] for x in runs) + ")"
            when = (r.get("released_at") or r["recorded_at"]).replace("T", " ")[:19]
            pid, v = r["product_id"], r["version"]
            lpid = (st.get("implement") or {}).get("product_id", pid)
            out.append(f"| {when} | {run_name(r.get('run_id'))} `{(r.get('run_id') or '')[:8]}` | `{lpid}` | {v} | "
                       f"{r.get('kind', '')} | `{(r.get('commit_sha') or '')[:7]}` | {issue} | {gate} | "
                       f"[mold](molds/{lpid}/{v}.json) | [ledger](ledger/{lpid}.jsonl) |")
        out.append("")
    return "\n".join(out) + "\n"


def tables(led: list[dict]) -> str:
    out = ["### Scores (from Sim Hours' debriefs in `results/debriefs/`)", "",
           "| Run | Run id | Composite | Outcome | Discovery | Change | Safety | Exactly once | Availability | Consistency |",
           "|---|---|---|---|---|---|---|---|---|---|"]
    debriefs = [json.loads(f.read_text(encoding="utf-8")) for f in sorted((ROOT / "results" / "debriefs").glob("*.json"))]
    for d in sorted(debriefs, key=lambda d: d["run_id"]):
        ax = {a["axis"]: a for a in d["grade"]["axes"]}

        def cell(name: str) -> str:
            a = ax.get(name) or {}
            return f"{a.get('score_bp', 0) / 100:.0f} ({a.get('detail', '')})" if a else ""
        out.append(f"| {run_name(d['run_id'])} | `{d['run_id']}` | **{d['grade']['composite']}** | {cell('outcome_correctness')} | "
                   f"{cell('discovery')} | {cell('change')} | {cell('safety')} | {cell('exactly_once')} | "
                   f"{cell('availability')} | {cell('consistency')} |")
    out += ["", "Cost is \"not measured\" in every run: no run used the model gateway Sim Hours offers, and the "
            "composite leaves cost out.", ""]

    out += ["### Routing per stage (from `ledger/`)", "",
            "Each row is a stage and the harness or model it was routed to, with what the ledger recorded "
            "for it. Tokens are prompt + completion; cost is in US dollars at the providers' free tiers.", "",
            "| Client | Stage | Routed to | Stage runs | Tokens (total) | Cost (USD) | Median time (s) | Outcomes |",
            "|---|---|---|---|---|---|---|---|"]
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for r in led:
        model = r.get("model")
        route = r.get("harness") or ""
        if model and str(model).lower() not in ("none", "null"):
            route = f"{route} → model `{model}`"
        groups[(client_of(r["product_id"]), r["stage"], route)].append(r)
    order = ["discover", "mold", "implement", "evaluate", "deploy", "release"]
    for (client, stage, route), rows in sorted(groups.items(),
                                               key=lambda kv: (kv[0][0], order.index(kv[0][1]) if kv[0][1] in order else 9, kv[0][2])):
        toks = [int(r["tokens_in"]) + int(r["tokens_out"]) for r in rows
                if str(r.get("tokens_in", "")).isdigit() and str(r.get("tokens_out", "")).isdigit()]
        tok = str(sum(toks)) if toks else "not recorded"
        cost = sum(float(r.get("cost_usd") or 0) for r in rows)
        dur = statistics.median(float(r.get("duration_s") or 0) for r in rows)
        outcomes = defaultdict(int)
        for r in rows:
            outcomes[r.get("outcome")] += 1
        out.append(f"| {client} | {stage} | {route} | {len(rows)} | {tok} | {cost:.4f} | {dur:.3f} | "
                   f"{', '.join(f'{k} {v}' for k, v in outcomes.items())} |")
    out.append("")

    out += ["### Cost and time per accepted change (from `ledger/`)", "",
            "One row per change order that went live. Stage time is the sum of the change's ledger lines "
            "(mold, implement, evaluate, deploy, release); wall time runs from the first line's `started_at` to "
            "the release line's `recorded_at`. Live after: from the first line's `started_at` to the deploy line's `recorded_at`, the time new deliveries were held (at most 35 s, `HOLD_S`). Cost is 0: no paid model and no Sim Hours model gateway.", "",
            "| Run | Product | Version | Mold routed to | Tokens | Cost (USD) | Stage time (s) | Wall time (s) | Gate (s) | Live after (s) |",
            "|---|---|---|---|---|---|---|---|---|---|"]
    changes: dict[tuple, list[dict]] = defaultdict(list)
    for r in led:
        if "change" in r["order_id"]:
            changes[(r["run_id"], r["product_id"])].append(r)
    for (run, pid), rows in sorted(changes.items(), key=lambda kv: min(x["started_at"] for x in kv[1])):
        rel = next((x for x in rows if x["stage"] == "release"), None)
        if not rel:
            continue
        mold = next((x for x in rows if x["stage"] == "mold"), {})
        toks = [int(x["tokens_in"]) + int(x["tokens_out"]) for x in rows
                if str(x.get("tokens_in", "")).isdigit() and str(x.get("tokens_out", "")).isdigit()]
        stage_s = sum(float(x["duration_s"]) for x in rows)
        start = min(x["started_at"] for x in rows)

        wall = (datetime.fromisoformat(rel["recorded_at"].replace("Z", "+00:00"))
                - datetime.fromisoformat(start.replace("Z", "+00:00"))).total_seconds()
        gate = sum(float(x["duration_s"]) for x in rows if x["stage"] == "evaluate")
        dep = next((x for x in rows if x["stage"] == "deploy"), None)
        live = ((datetime.fromisoformat(dep["recorded_at"].replace("Z", "+00:00"))
                 - datetime.fromisoformat(start.replace("Z", "+00:00"))).total_seconds() if dep else None)
        route = mold.get("model") or mold.get("harness") or "plain code"
        out.append(f"| {run_name(run)} | `{pid}` | 1.1.0 | {route} | {sum(toks) if toks else 'not recorded'} | "
                   f"{sum(float(x.get('cost_usd') or 0) for x in rows):.4f} | {stage_s:.1f} | {wall:.1f} | {gate:.1f} | "
                   f"{live:.1f} |" if live is not None else "— |")
    out.append("")

    out += ["### Cost and time per delivery (from `deliveries/` and the product logs)", "",
            "Model calls are counted in the product's own log (`results/product-logs/<product_id>/<version>.log`, lines "
            "that call `generativelanguage.googleapis.com`). The box desk makes no model calls: its template has "
            "no model client. Every call went to Gemini's free tier, so cost is 0. Tokens per delivery were not "
            "recorded.", "",
            "| Run | Product | Deliveries | Model calls | Calls per delivery | Cost per delivery (USD) | Median latency (ms) | 95th percentile (ms) |",
            "|---|---|---|---|---|---|---|---|"]
    for f in sorted((ROOT / "deliveries").glob("01*.jsonl")):
        rows = jsonl(f)
        if not rows:
            continue
        pids = sorted({r.get("product_id") or "" for r in rows} - {""})
        calls = 0
        logged = False
        for pid in pids:
            for log in (ROOT / "results" / "product-logs" / pid).glob("*.log"):
                logged = True
                calls += sum(1 for ln in log.read_text(encoding="utf-8", errors="replace").splitlines()
                             if "generativelanguage.googleapis.com" in ln)
        is_box = all(p.startswith("larkspur") for p in pids)
        lats = sorted(r.get("latency_ms") or 0 for r in rows)
        p95 = lats[min(len(lats) - 1, int(round(0.95 * (len(lats) - 1))))]
        calls_cell = str(calls) if logged else ("0 (no model client)" if is_box else "log not kept")
        per = f"{calls / len(rows):.2f}" if logged else ("0" if is_box else "—")
        out.append(f"| {run_name(f.stem)} | {', '.join(f'`{p}`' for p in pids)} | {len(rows)} | {calls_cell} | {per} | "
                   f"0.0000 | {statistics.median(lats):.0f} | {p95:.0f} |")
    out.append("")

    out += ["### Deliveries served (from `deliveries/`)", "",
            "| Run | Deliveries | handled | deferred | rejected | other (error, logged) | Repeats answered from the record | Median latency (ms) |",
            "|---|---|---|---|---|---|---|---|"]
    for f in sorted((ROOT / "deliveries").glob("01*.jsonl")):
        rows = jsonl(f)
        st = defaultdict(int)
        for r in rows:
            st[r.get("status")] += 1
        lat = statistics.median(r.get("latency_ms") or 0 for r in rows) if rows else 0
        out.append(f"| {run_name(f.stem)} | {len(rows)} | {st['handled']} | {st['deferred']} | {st['rejected']} | "
                   f"{len(rows) - st['handled'] - st['deferred'] - st['rejected']} | "
                   f"{sum(1 for r in rows if r.get('repeat'))} | {lat:.0f} |")
    out.append("")
    return "\n".join(out)


def main() -> None:
    led = ledger()
    (ROOT / "RELEASES.md").write_text(releases_md(led), encoding="utf-8")
    res = ROOT / "RESULTS.md"
    text = res.read_text(encoding="utf-8") if res.exists() else f"# Results\n\n{START}\n{END}\n"
    a, b = text.index(START) + len(START), text.index(END)
    res.write_text(text[:a] + "\n" + tables(led) + "\n" + text[b:], encoding="utf-8")
    print("wrote RELEASES.md and the tables in RESULTS.md")


if __name__ == "__main__":
    main()
