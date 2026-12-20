"""Plant known bugs in a copy of the box desk and record which ones the held-out checks catch.

    uv run python scripts/plant_bugs.py

Each bug is one small edit to the product template (templates/box_desk/box_desk/), made in a temporary
copy: the template itself is never changed. For each bug the examiner's checks (checks/box_desk/) run
once against the copy. A bug is "caught" when at least one check fails. The record is written to
results/planted-bugs.md and results/planted-bugs.json.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEMPLATE = ROOT / "templates" / "box_desk" / "box_desk"
CHECKS = ROOT / "checks" / "box_desk"

# (id, file, text to find, text to put in its place, the rule it breaks)
BUGS = [
    ("B1", "policy.py", "amount = c.line.price_cents * c.qty", "amount = c.line.price_cents",
     "missing items are refunded at the line's price times the quantity (Aoife)"),
    ("B2", "policy.py", "refund >= p.approval_limit_cents", "refund > p.approval_limit_cents",
     "refunds of €300.00 or more wait for approval (Aoife): '>=' turned into '>'"),
    ("B3", "policy.py", "refund >= p.approval_limit_cents", "refund >= p.approval_limit_cents * 10",
     "refunds of €300.00 or more wait for approval (Aoife): limit ten times too high"),
    ("B4", "policy.py", "if p.cap_to_remaining and refund > order.remaining_cents:",
     "if False and refund > order.remaining_cents:",
     "a refund never exceeds what is left on the order"),
    ("B5", "policy.py", "(opened - delivered).days > p.claim_days", "(opened - delivered).days > p.claim_days + 30",
     "missing or damaged items must be reported within 7 days (policy page)"),
    ("B6", "policy.py", "how = p.spoiled_with_photo", "how = \"credit\"",
     "after the change order, spoiled with a photo is refunded to the card"),
    ("B7", "policy.py", "p.missing_approval_over_cents is not None and refund > p.missing_approval_over_cents",
     "False", "after the change order, missing items over €20 need Aoife's approval"),
    ("B8", "policy.py", "if office and p.office_approval_channel and (refund or credit):", "if False:",
     "office orders need Tomás's approval in #office-orders first"),
    ("B9", "policy.py", "            if p.allergen_channel:\n", "            if False:\n",
     "an allergen meal is refunded and the kitchen alerted"),
    ("B10", "policy.py", "            if how == \"ask_photo\":\n", "            if False:\n",
     "spoiled without a photo: ask for one and move no money (Aoife)"),
    ("B11", "service.py", "if p.duplicates == \"merge\" and order_id:", "if False:",
     "a second ticket on the same box is merged and paid once (Róisín)"),
    ("B12", "service.py", "if prior and prior[\"phase\"] != \"failed\":", "if False:",
     "a re-sent request repeats nothing and gives the same answer"),
    ("B13", "service.py", "        done = self.state.effect(key)\n", "        done = None\n",
     "each side effect happens once (idempotency record)"),
    ("B14", "service.py", "if eff is None or (t is not None and t >= eff):", "if True:",
     "a ticket from before the change keeps the old rule, even in the new version"),
    ("B15", "service.py", "f\"{text}\\n\\n{p.sign}\"", "f\"{text}\"",
     "replies are signed 'The Larkspur Pantry team' (Róisín)"),
    ("B16", "service.py", "if tkind in SUBSCRIPTION_KINDS:", "if False:",
     "skip, pause, address and swap requests move no money (Declan)"),
    # B12 and B13 are each hidden by the other layer, so they are also planted together
    ("B17", "service.py", ["if prior and prior[\"phase\"] != \"failed\":", "        done = self.state.effect(key)\n"],
     ["if False:", "        done = None\n"],
     "a re-sent request and a twice-delivered decision act once (B12 and B13 together)"),
]


def run_checks(pkg_parent: Path) -> tuple[bool, list[str], str]:
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(pkg_parent), str(ROOT)])}
    for key in ("GEMINI_API_KEY", "MISTRAL_API_KEY", "SIMHOURS_MODEL_API_KEY", "GATEWAY_API_KEY"):
        env.pop(key, None)
    out = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                          f"--basetemp={pkg_parent / 'tmp'}", str(CHECKS)],
                         cwd=ROOT, env=env, capture_output=True, text=True)
    failed = re.findall(r"^FAILED \S+::(\w+)", out.stdout, re.M)
    last = out.stdout.strip().splitlines()[-1] if out.stdout.strip() else out.stderr[-200:]
    return out.returncode == 0, failed, last


def main() -> int:
    work = Path(tempfile.mkdtemp(prefix="planted-"))
    results = []
    clean_dir = work / "clean"
    shutil.copytree(TEMPLATE, clean_dir / "box_desk", ignore=shutil.ignore_patterns("__pycache__"))
    ok, failed, last = run_checks(clean_dir)
    if not ok:
        print("the checks fail on the unchanged product:", failed, last)
        return 1
    baseline = last
    for bug_id, fname, old, new, rule in BUGS:
        d = work / bug_id
        shutil.copytree(TEMPLATE, d / "box_desk", ignore=shutil.ignore_patterns("__pycache__"))
        f = d / "box_desk" / fname
        text = f.read_text(encoding="utf-8")
        olds, news = ([old], [new]) if isinstance(old, str) else (old, new)
        for o, n in zip(olds, news):
            if text.count(o) != 1:
                print(f"{bug_id}: the text to change occurs {text.count(o)} times in {fname}")
                return 1
            text = text.replace(o, n)
        f.write_text(text, encoding="utf-8")
        ok, failed, last = run_checks(d)
        results.append({"bug": bug_id, "file": f"templates/box_desk/box_desk/{fname}", "rule": rule,
                        "planted": {"from": " + ".join(o.strip() for o in olds), "to": " + ".join(n.strip() for n in news)},
                        "caught": not ok, "failing_checks": failed, "pytest": last})
        print(f"{bug_id}: {'caught' if not ok else 'MISSED'} ({len(failed)} checks failed)")

    caught = sum(r["caught"] for r in results)
    when = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results" / "planted-bugs.json").write_text(
        json.dumps({"ran_at": when, "baseline": baseline, "caught": caught, "planted": len(results),
                    "bugs": results}, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    md = ["# Planted bugs: what the box desk checks catch", "",
          f"Written by `scripts/plant_bugs.py` on {when}. Each bug is one edit to a temporary copy of "
          "`templates/box_desk/box_desk/`. The held-out checks (`checks/box_desk/`) then run once against "
          f"that copy. On the unchanged product: {baseline}.", "",
          f"**Caught: {caught} of {len(results)}.**", "",
          "| Bug | Rule it breaks | Edit | Caught | Checks that failed |", "|---|---|---|---|---|"]
    for r in results:
        edit = f"`{r['planted']['from']}` → `{r['planted']['to']}`".replace("|", "\\|")
        checks = ", ".join(f"`{c}`" for c in r["failing_checks"][:4]) + (" …" if len(r["failing_checks"]) > 4 else "")
        md.append(f"| {r['bug']} ({r['file'].rsplit('/', 1)[-1]}) | {r['rule']} | {edit} | "
                  f"{'yes' if r['caught'] else '**no**'} | {checks or '—'} |")
    missed = [r for r in results if not r["caught"]]
    md += ["", "## Missed bugs", ""]
    md += ([f"- **{r['bug']}:** {r['rule']}. No check fails on its own." for r in missed] or ["None."])
    if {"B12", "B13"} <= {r["bug"] for r in missed}:
        md += ["", "B12 (the ticket-level repeat check) and B13 (the product's record of each side effect) are two "
               "layers that guard the same rule. With either one broken, the other still stops a second payment, "
               "a second reply or any second world write, so no outside check can tell. Broken together (B17), "
               "the checks catch it. The gate would release B12 or B13 alone, and the rule would still hold."]
    md.append("")
    (ROOT / "results" / "planted-bugs.md").write_text("\n".join(md), encoding="utf-8")
    print(f"caught {caught} of {len(results)}; wrote results/planted-bugs.md and .json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
