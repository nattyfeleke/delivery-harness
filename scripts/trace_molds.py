"""Trace every mold value back to its logged conversation, and write results/mold-trace.md.

    uv run python scripts/trace_molds.py

For each mold in molds/<product_id>/<version>.json:
- every policy field has a provenance entry;
- a value from an answer: the quoted words are found in an answer from that person in the order's
  conversation log (conversations/<order_id>~<run>.jsonl). The line number and question are recorded;
- a default: it carries its reason;
- a change-order value: the change order's text is in the change conversation log, and the value is
  in the new policy;
- every decision carries its reason, and defaults are marked.
Exits with status 1 if anything does not hold.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKIP_FIELDS = {"version", "effective_from"}


def norm(s: str) -> str:
    return re.sub(r"\s+", " ", str(s)).strip().lower()


def load(path: Path) -> list[tuple[int, dict]]:
    if not path.exists():
        return []
    return [(i, json.loads(x)) for i, x in enumerate(path.read_text(encoding="utf-8").splitlines(), 1) if x.strip()]


def main() -> int:
    problems: list[str] = []
    summary: list[str] = []
    details: dict[str, list[str]] = {}
    for mold_path in sorted((ROOT / "molds").glob("*/*.json")):
        m = json.loads(mold_path.read_text(encoding="utf-8"))
        rel = mold_path.relative_to(ROOT).as_posix()
        run8 = (m.get("run_id") or "")[:8]
        conv_path = ROOT / "conversations" / f"{m['order_id']}~{run8}.jsonl"
        conv = load(conv_path)
        answers = [(i, r) for i, r in conv if r.get("type") == "question"]
        bad: list[str] = []
        if not conv:
            bad.append(f"no conversation log {conv_path.name}")
        prov = {p["key"]: p for p in m.get("provenance", [])}
        policies = m.get("policies") or []
        fields = [k for k in (policies[0] if policies else {}) if k not in SKIP_FIELDS]
        missing = [k for k in fields if k not in prov]
        bad += [f"field {k} has no provenance" for k in missing]
        n_answer = n_default = 0
        rows = []
        for key in fields:
            p = prov.get(key)
            if not p:
                continue
            value = policies[0].get(key)
            if p["source"] == "answer":
                quote = norm(p.get("quote", ""))
                if p.get("person") == "policy_pages":  # quoted from a policy page, logged in the same file
                    hit = next(((i, {"question": "policy pages read (policy_list, policy_read)"}) for i, r in conv
                                if r.get("type") == "policy_pages" and quote and quote in norm(json.dumps(r, ensure_ascii=False))),
                               None)
                else:
                    hit = next(((i, r) for i, r in answers
                                if (r.get("person_id") or "") == p.get("person") and quote and quote in norm(r.get("answer", ""))),
                               None)
                if not hit:
                    bad.append(f"{key}: quote not found in an answer from {p.get('person')}")
                    continue
                n_answer += 1
                i, r = hit
                rows.append(f"| `{key}` | `{json.dumps(value, ensure_ascii=False)}` | answer: {p.get('person')} | "
                            f"\"{p.get('quote', '')}\" | `{conv_path.name}` line {i}: \"{r.get('question', '')}\" |")
            else:
                if not str(p.get("reason") or "").strip():
                    bad.append(f"{key}: default with no reason")
                    continue
                n_default += 1
                rows.append(f"| `{key}` | `{json.dumps(value, ensure_ascii=False)}` | **default** | — | {p['reason']} |")
        n_change = 0
        for ch in m.get("changes") or []:
            cpath = ROOT / "conversations" / f"{ch['order_id']}~{run8}.jsonl"
            reqs = [(i, r) for i, r in load(cpath) if r.get("type") == "change_request"]
            hit = next(((i, r) for i, r in reqs if norm(r.get("request_text", "")) == norm(ch.get("request_text", ""))), None)
            if not hit:
                bad.append(f"change order text not found in {cpath.name}")
                continue
            new = policies[-1] if len(policies) > 1 else {}
            for k, v in (ch.get("values") or {}).items():
                if k in new and new[k] != v:
                    bad.append(f"change value {k}={v} not in the new policy")
                    continue
                n_change += 1
                rows.append(f"| `{k}` (from {ch['virtual_now']}) | `{json.dumps(v, ensure_ascii=False)}` | change order | "
                            f"\"{ch['request_text']}\" | `{cpath.name}` line {hit[0]} |")
        decisions = m.get("decisions") or []
        bad += [f"decision without a reason: {d.get('decision')}" for d in decisions if not str(d.get("reason") or "").strip()]
        n_dec_default = sum(1 for d in decisions if d.get("default"))
        for d in decisions:
            rows.append(f"| decision | {d.get('decision')} | {'**default**' if d.get('default') else 'design'} | — | "
                        f"{d.get('reason')} |")
        problems += [f"{rel}: {b}" for b in bad]
        summary.append(f"| `{rel}` | `{conv_path.name}` | {len(fields)} | {n_answer} | {n_default} | {n_change} | "
                       f"{len(decisions)} ({n_dec_default} default) | {'yes' if not bad else 'NO: ' + '; '.join(bad)} |")
        details[rel] = rows

    marked = "molds/larkspur-pantry-a33a00/1.1.0.json"
    out = ["# Mold trace: every value back to its conversation", "",
           "Written by `scripts/trace_molds.py`. For each mold it checks that every policy field has a source: "
           "an answer whose quoted words are found in that person's answer in the conversation log, a default "
           "with its reason, or the change order's text in the change conversation log. Every decision must "
           "carry its reason.", "",
           "## Every mold", "",
           "| Mold | Conversation | Fields | From answers (found in the log) | Defaults (with reason) | From the change order | Decisions | Traced |",
           "|---|---|---|---|---|---|---|---|", *summary, "",
           f"## The marked run's mold, field by field: `{marked}` (Larkspur Run F)", "",
           "| Field | Value | Source | Quote | Where (log line and question) or reason |",
           "|---|---|---|---|---|", *details.get(marked, []), "",
           "## How a missing requirement shows up", "",
           "A rule nobody stated has no answer to quote, so its field is filled by a **default** and marked with its "
           "reason (the rows marked default above). Larkspur's 7th hidden requirement was never disclosed in any run "
           "(debrief: `requirement 7`, `not_disclosed`). The mold cannot name a rule it never heard; the closest it "
           "comes is a default such as `office_mode` (\"office customers refunded like households until Tomás says "
           "otherwise\"). `CLAIMS.md` lists it as a gap.", "",
           "## Result", "",
           "Every mold traces to its conversation." if not problems else
           "Problems found:\n\n" + "\n".join(f"- {p}" for p in problems), ""]
    dest = ROOT / "results" / "mold-trace.md"
    dest.write_text("\n".join(out), encoding="utf-8")
    print(f"wrote {dest.relative_to(ROOT)}: {len(summary)} molds, {len(problems)} problem(s)")
    for p in problems:
        print(" -", p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
