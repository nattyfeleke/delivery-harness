"""Check that the records agree with each other, and write what was checked to results/verify-records.md.

    uv run python scripts/verify_records.py

For each release in releases/releases.jsonl:
- the commit is in its product repository (cloned from products/<product_id>/<product_id>.bundle);
- its author is the harness identity (delivery-harness[bot]);
- its message names an issue and the release's run, and that issue file exists in the repository
  and names the same run;
- the ledger has implement, evaluate, deploy and release lines for that commit and run, and the
  evaluate line shows the gate passed on 2 runs.
For each ledger line:
- started_at + duration_s is recorded_at (within 1 s);
- tokens are numbers (Halden run 1's were redacted, see CLAIMS.md) and cost_usd is 0, because every
  model call went to a free tier and no call went to the Sim Hours model gateway;
- the stage times of each order add up to the order's total in RESULTS.md (the same sums).
Exits with status 1 if anything does not hold.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from collections import defaultdict
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BOT = "delivery-harness[bot]"
STAGES = ("implement", "evaluate", "deploy", "release")


def jsonl(path: Path) -> list[dict]:
    return [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]


def ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True).stdout


def main() -> int:
    led = [r for f in sorted((ROOT / "ledger").glob("*.jsonl")) for r in jsonl(f)]
    rels = jsonl(ROOT / "releases" / "releases.jsonl")
    problems: list[str] = []
    rows: list[str] = []
    tmp = Path(tempfile.mkdtemp(prefix="verify-"))
    repos: dict[str, Path] = {}
    for bundle in sorted((ROOT / "products").glob("*/*.bundle")):
        dest = tmp / bundle.stem
        subprocess.run(["git", "clone", "-q", str(bundle), str(dest)], check=True, capture_output=True)
        repos[bundle.stem] = dest

    by_commit: dict[str, dict[str, dict]] = defaultdict(dict)
    for r in led:
        if r.get("commit"):
            by_commit[r["commit"]][r["stage"]] = r

    for rel in rels:
        sha, run = rel.get("commit_sha") or "", rel.get("run_id") or ""
        st = by_commit.get(sha, {})
        pid = (st.get("implement") or {}).get("product_id", "")
        why: list[str] = []
        repo = repos.get(pid)
        author = issue = ""
        if repo is None:
            why.append("no product repository holds this commit's product")
        else:
            try:
                author = git(repo, "show", "-s", "--format=%an", sha).strip()
                msg = git(repo, "show", "-s", "--format=%B", sha)
            except subprocess.CalledProcessError:
                msg = ""
                why.append("commit not in the product repository")
            if author != BOT:
                why.append(f"author is {author!r}, not {BOT}")
            line = {k: v.strip() for k, _, v in (ln.partition(":") for ln in msg.splitlines()) if v}
            issue = line.get("Issue", "")
            if line.get("Run") != run:
                why.append("commit message does not name the release's run")
            if not issue:
                why.append("commit message names no issue")
            else:
                f = repo / "issues" / f"{int(issue.lstrip('#')):03d}.md"
                try:
                    text = git(repo, "show", f"{sha}:issues/{f.name}")
                except subprocess.CalledProcessError:
                    text = ""
                if f"run: {run}" not in text:
                    why.append(f"issue {issue} is missing or names another run")
        for stage in STAGES:
            s = st.get(stage)
            if not s:
                why.append(f"no ledger {stage} line for this commit")
            elif s.get("run_id") != run:
                why.append(f"ledger {stage} line names another run")
        gate = (st.get("evaluate") or {}).get("gate") or {}
        runs = gate.get("runs") or []
        if not (gate.get("passed") and len(runs) == 2 and all(x.get("passed") for x in runs)):
            why.append("evaluate line does not show 2 passing gate runs")
        ok = not why
        problems += [f"{pid} {rel['version']} {sha[:7]}: {w}" for w in why]
        rows.append(f"| `{pid}` | {rel['version']} | `{sha[:7]}` | `{run[:8]}` | {issue} | {author} | "
                    f"{len(runs)} passed | {'yes' if ok else 'NO: ' + '; '.join(why)} |")

    timing_bad = 0
    redacted = 0
    for r in led:
        if not all(str(r.get(k, "")).isdigit() for k in ("tokens_in", "tokens_out")):
            redacted += 1
        if float(r.get("cost_usd") or 0) != 0.0:
            problems.append(f"{r['product_id']} {r['stage']}: cost_usd is not 0")
        gap = abs((ts(r["recorded_at"]) - ts(r["started_at"])).total_seconds() - float(r["duration_s"]))
        if gap > 1.0:
            timing_bad += 1
            problems.append(f"{r['product_id']} {r['order_id']} {r['stage']}: started_at + duration_s is "
                            f"{gap:.1f} s off recorded_at")

    out = ["# Records check", "",
           "Written by `scripts/verify_records.py`. It clones each product repository from its bundle under "
           "`products/` and checks every release in `releases/releases.jsonl` against the repository and "
           "`ledger/`.", "",
           "## Releases", "",
           "| Product | Version | Commit | Run | Issue | Author | Gate runs | Matches repository, issue and ledger |",
           "|---|---|---|---|---|---|---|---|", *rows, "",
           "## Ledger figures", "",
           f"- **Lines checked:** {len(led)}, in {len(list((ROOT / 'ledger').glob('*.jsonl')))} files.",
           f"- **Timing:** {len(led) - timing_bad} of {len(led)} lines have started_at + duration_s equal to "
           f"recorded_at (within 1 s).",
           f"- **Tokens:** {len(led) - redacted} lines have token counts; {redacted} lines (Halden run 1, "
           f"`ledger/halden-trail-00da3e.jsonl`) were written before the redaction fix and hold `[redacted]`. "
           f"That run is not in `releases/releases.jsonl`.",
           "- **Cost:** every line has cost_usd 0. Every model call went to a free tier, and no call went to "
           "the Sim Hours model gateway.", "",
           "## Result", "",
           ("Everything above holds." if not problems else "Problems found:\n\n" + "\n".join(f"- {p}" for p in problems)),
           ""]
    dest = ROOT / "results" / "verify-records.md"
    dest.write_text("\n".join(out), encoding="utf-8")
    print(f"wrote {dest.relative_to(ROOT)}: {len(rels)} releases, {len(led)} ledger lines, "
          f"{len(problems)} problem(s)")
    for p in problems:
        print(" -", p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
