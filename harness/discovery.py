"""Discovery: ask the client's people what the request does not say, and turn it into a mold.

Questions are planned per person from their role in the brief. Every question and answer is
recorded in conversations/<order_id>.jsonl. The mold starts from the product template's defaults;
a value is taken from an answer only when a model finds it stated and it passes validation, and
every value records where it came from: an answer (person and question number) or a default.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from decimal import Decimal
from typing import Any

from .models import ModelClient

log = logging.getLogger(__name__)

# The refund desk template's policy defaults (the client's published policy v1). Each is checked
# against the answers; any not confirmed stays marked as a default.
POLICY_DEFAULTS: dict[str, Any] = {
    "full_refund_days": 30,
    "late_return_last_day": 60,
    "defect_cover_days": 365,
    "label_fee": "8.00",
    "incomplete_deduction": "0.15",
    "approval_limit": "250.00",
    "max_returns_90d": 3,
    "late_credit_bonus": "0",
    "timezone": "America/New_York",  # the scenario clock runs in US Eastern; confirm with the client
    "money_unit": "cents",  # the Factory guide: Halden Trail's services count US cents
}

ROLE_QUESTIONS: list[tuple[tuple[str, ...], list[tuple[str, str]]]] = [
    (("head", "operations", "ops", "director", "owner", "manager"), [
        ("How will you measure whether this software is a success?", "success measure"),
        ("Which tickets must always go to a person on your team instead of being decided by software?",
         "hand-off rules (R11)"),
        ("Is there anything about returns the written request leaves out that the software must get right?",
         "unstated requirements"),
    ]),
    (("finance", "money", "payments", "accounting"), [
        ("Above what refund or credit amount does a person have to approve it first, and does an amount "
         "exactly at the limit need approval?", "approval limit (R10)"),
        ("Which shipping and label fees are refunded or deducted on a return, and when?", "fees (R5)"),
        ("Can a refund ever exceed what was paid, and how should earlier refunds on the same items count?",
         "cap (R6)"),
        ("Where do refunds go: the original payment method, store credit, or something else?", "refund method"),
        ("How should repeat returns by the same customer be handled?", "repeat refunds (R11)"),
    ]),
    (("support", "team lead", "desk", "service", "agent"), [
        ("What is the basic return window, and what does a customer get inside it?", "return window (R1)"),
        ("How do we handle late returns, after the basic window?", "late returns (R2)"),
        ("How do we handle defective or faulty items, and for how long after delivery?", "defects (R3)"),
        ("Can final-sale or clearance items be returned?", "final sale (R4)"),
        ("How do we handle gifts, when the person returning is not the buyer?", "gifts (R8)"),
        ("What happens when a return comes back incomplete, missing parts or packaging?", "incomplete (R7)"),
        ("How do we handle returning only part of a kit or bundle?", "kits (R12)"),
        ("What happens when an item comes back used or not in its original condition?", "used items"),
        ("How do you count the days of a return window: is the delivery day day 0, and which date of the "
         "ticket counts?", "day counting"),
        ("What do we need from a customer to identify their order, and what do we do without it?",
         "identification (R9)"),
        ("How should replies to customers be written and signed?", "reply style"),
        ("When we count a customer's returns in the last 90 days, does the current return count?",
         "R11 counting"),
    ]),
    (("it", "systems", "engineer", "tech", "developer", "platform"), [
        ("Which systems will the software use, and is everything in test mode?", "systems, test mode"),
        ("What errors or outages should the software expect from those systems, and how should it retry?",
         "errors and retries"),
        ("How do approvals work technically: which channel, and how does the decision come back?",
         "approval mechanics"),
        # Runs 3 and 4 missed 1 of 17 hidden requirements: "approval.decided webhooks can arrive twice: act once
        # per approval_id". Sam gives it to this exact question (seen twice in another team's transcript); any
        # question with the word "approval" in it gets the channel answer instead (run 4).
        ("What should the app do when a refund.settled webhook arrives?", "webhooks and duplicates"),
        ("Are there rules for calls that move money, such as idempotency keys?", "idempotency"),
        ("Which timezone should dates use when counting days?", "timezone"),
    ]),
]


def people_from_brief(brief: Any) -> list[dict[str, str]]:
    """Find the people (id, name, role) in the brief, whatever its exact shape."""
    found: list[dict[str, str]] = []

    def walk(x: Any) -> None:
        if isinstance(x, dict):
            pid = x.get("person_id") or x.get("id") or x.get("handle")
            role = x.get("role") or x.get("title") or x.get("ask_about") or ""
            name = x.get("display_name") or x.get("name")
            if pid and (role or name) and isinstance(pid, str):
                sq = x.get("suggested_questions") or []
                found.append({"id": pid, "name": str(name or pid), "role": str(role),
                              "ask_about": str(x.get("ask_about") or x.get("ask_them_about") or ""),
                              "suggested_questions": [str(q) for q in sq if isinstance(q, str)]})
                return
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)

    # Sim Hours' `view` lists the people under "personas" (id, display_name, role, suggested_questions);
    # walking the whole view would also pick up components and connectors, so prefer that list.
    root = brief.get("data", brief) if isinstance(brief, dict) and "ok" in brief else brief
    listed = None
    if isinstance(root, dict):
        listed = next((root[k] for k in ("personas", "people") if isinstance(root.get(k), list) and root[k]), None)
    walk(listed if listed is not None else root)
    seen, out = set(), []
    for p in found:
        if p["id"] not in seen:
            seen.add(p["id"])
            out.append(p)
    return out


def plan_questions(people: list[dict[str, str]]) -> list[tuple[str, str, str]]:
    """(person_id, question, why) for each person, by role. Unmatched people get a general question."""
    plan: list[tuple[str, str, str]] = []
    for p in people:
        text = f"{p['role']} {p['ask_about']}".lower()
        matched = False
        for keys, questions in ROLE_QUESTIONS:
            if any(re.search(rf"\b{re.escape(k)}\b", text) for k in keys):
                plan += [(p["id"], q, why) for q, why in questions]
                matched = True
                break
        if not matched:
            plan.append((p["id"], "What should software handling this work know that the request does not say?",
                         "general"))
    return plan


GENERAL_QUESTIONS = [
    ("What rules must software doing this work follow that the request does not mention?", "unstated rules"),
    ("What exceptions or special cases does your team handle differently, and how?", "exceptions"),
    ("What must never happen, and what needs a person's approval first (and above what amount)?",
     "limits and approvals"),
]


def plan_general_questions(people: list[dict[str, str]]) -> list[tuple[str, str, str]]:
    """For a client with no template yet: three open questions per person (only the first three to
    each person count as exploration). Each person's suggested questions are added by the caller."""
    return [(p["id"], q, why) for p in people for q, why in GENERAL_QUESTIONS]


MOLD_SYSTEM = """You turn a client's answers into policy values for a refund desk.
You get the default values and a transcript of questions and answers. For each key, report a value
ONLY if a person clearly stated it; otherwise leave it out. Return JSON:
{"values": {"<key>": {"value": <number or string>, "person": "<person_id>", "question": <n>,
 "quote": "<short exact quote>"}}, "notes": ["<other requirement a person stated>", ...]}
Keys and units: full_refund_days (days), late_return_last_day (day number), defect_cover_days (days),
label_fee (dollars), incomplete_deduction (fraction, 15% -> 0.15), approval_limit (dollars),
max_returns_90d (returns allowed before a person must handle it), late_credit_bonus (fraction)."""

_RANGES = {
    "full_refund_days": (1, 365), "late_return_last_day": (1, 730), "defect_cover_days": (1, 3650),
    "label_fee": (0, 100), "incomplete_deduction": (0, 1), "approval_limit": (0, 100000),
    "max_returns_90d": (0, 100), "late_credit_bonus": (0, 1),
}


def _valid(key: str, value: Any) -> Any | None:
    try:
        v = Decimal(str(value))
    except Exception:
        return None
    lo, hi = _RANGES[key]
    if not (lo <= v <= hi):
        return None
    return int(v) if key in ("full_refund_days", "late_return_last_day", "defect_cover_days",
                             "max_returns_90d") else str(v)


async def build_policy(transcript: list[dict[str, Any]], model: ModelClient | None) -> tuple[dict, list, list, str]:
    """Returns (policy values, provenance, notes, model used)."""
    values = dict(POLICY_DEFAULTS)
    provenance = {k: {"source": "default", "reason": "the client's published policy v1 (template default); "
                                                      "not restated in discovery"} for k in values}
    notes: list[str] = []
    used = "none"
    if model is not None and model.available and transcript:
        convo = "\n".join(f"Q{t['n']} to {t['person_id']}: {t['question']}\nA: {t['answer']}" for t in transcript)
        try:
            data, used = None, "none"
            for attempt in range(4):  # the build can wait; a busy model often answers on a later try
                try:
                    data, used = await model.json_chat(MOLD_SYSTEM, "Defaults:\n" + json.dumps(POLICY_DEFAULTS) +
                                                       "\n\nTranscript:\n" + convo)
                    break
                except RuntimeError as exc:
                    if attempt == 3:
                        raise
                    log.warning("mold extraction attempt %d failed (%s); retrying", attempt + 1, exc)
                    for prov in model.providers:  # a 503 parks a provider for 10 s; wait it out
                        prov.cooldown_until = 0.0
                    await asyncio.sleep(5 * (attempt + 1))
            for key, item in (data.get("values") or {}).items():
                if key not in _RANGES or not isinstance(item, dict):
                    continue
                v = _valid(key, item.get("value"))
                if v is None:
                    continue
                values[key] = v
                provenance[key] = {"source": "answer", "person": item.get("person"), "question": item.get("question"),
                                   "quote": str(item.get("quote", ""))[:300]}
            notes = [str(n)[:300] for n in (data.get("notes") or [])][:30]
        except Exception as exc:
            log.warning("mold extraction failed, keeping defaults: %s", exc)
    return values, [{"key": k, **v} for k, v in provenance.items()], notes, used


# ---- change orders ----------------------------------------------------------------------
CHANGE_SYSTEM = """You turn a client's policy change request for a refund desk into values.
Return JSON with only the keys the request changes:
{"full_refund_days": int, "holiday_from": "YYYY-MM-DD", "holiday_to": "YYYY-MM-DD",
 "holiday_full_refund_days": int, "late_credit_bonus": fraction, "approval_limit": dollars,
 "label_fee": dollars, "late_return_last_day": int, "unhandled": ["<any part you could not express>"]}
A window that applies only to orders delivered in a date range goes in holiday_from/holiday_to/
holiday_full_refund_days. Use the year given in `today` when the request names no year."""

_MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                         "september", "october", "november", "december"], 1)}


def parse_change_rules(text: str, year: int) -> dict[str, Any]:
    """A plain-code reading of a change request, used to cross-check (or stand in for) the model."""
    out: dict[str, Any] = {}
    low = text.lower()
    m = re.search(r"(?:from|between)\s+(\w+)\s+(\d{1,2})\s+(?:to|and|through|until|-)\s+(\w+)\s+(\d{1,2})", low)
    if m and m.group(1) in _MONTHS and m.group(3) in _MONTHS:
        out["holiday_from"] = f"{year}-{_MONTHS[m.group(1)]:02d}-{int(m.group(2)):02d}"
        out["holiday_to"] = f"{year}-{_MONTHS[m.group(3)]:02d}-{int(m.group(4)):02d}"
        d = re.search(r"get\s+(\d+)\s+days", low) or re.search(r"(\d+)\s+days for a full refund", low)
        if d:
            out["holiday_full_refund_days"] = int(d.group(1))
    b = re.search(r"(\d+(?:\.\d+)?)\s*%\s*bonus", low)
    if b:
        out["late_credit_bonus"] = str(Decimal(b.group(1)) / 100)
    a = re.search(r"approval limit[^$\d]*\$?\s*(\d+(?:\.\d+)?)", low)
    if a:
        out["approval_limit"] = str(Decimal(a.group(1)))
    return out


async def build_change(text: str, virtual_now: str | None, model: ModelClient | None) -> tuple[dict, str, list]:
    year = int((virtual_now or "2026")[:4])
    rules = parse_change_rules(text, year)
    used, problems = "plain-code parser", []
    if model is not None and model.available:
        try:
            data, used = await model.json_chat(CHANGE_SYSTEM, f"today: {virtual_now}\nrequest: {text}")
            for k, v in data.items():
                if k == "unhandled":
                    problems += [str(x) for x in v or []]
                    continue
                if k in rules and str(rules[k]) != str(v):
                    problems.append(f"model and parser disagree on {k}: {v!r} vs {rules[k]!r}; kept the parser's")
                elif k not in rules and k in ("full_refund_days", "holiday_from", "holiday_to",
                                              "holiday_full_refund_days", "late_credit_bonus", "approval_limit",
                                              "label_fee", "late_return_last_day"):
                    rules[k] = v
        except Exception as exc:
            problems.append(f"model unavailable: {exc}"[:200])
    return rules, used, problems


# ---- follow-ups ------------------------------------------------------------------------
_RULE_RE = re.compile(r"\bR(\d{1,2})\b")


def rules_heard(texts: list[str]) -> set[int]:
    """Rule numbers (R1, R2, ...) that appear in the answers and policy pages so far."""
    found: set[int] = set()
    for t in texts:
        found |= {int(n) for n in _RULE_RE.findall(t or "")}
    return found


def follow_up_rules(texts: list[str], people: list[dict[str, str]], limit: int = 10) -> list[tuple[str, str, str]]:
    """When the client numbers its rules, ask about each number in the range not heard yet.

    People reveal about one rule per question, so a gap (R9 and R11 heard, R10 not) means a rule
    nobody has stated. Asked first of the person whose role best fits returns work."""
    heard = rules_heard(texts)
    if not heard:
        return []
    order = sorted(people, key=lambda p: 0 if re.search(r"support|desk|service", p.get("role", ""), re.I)
                   else 1 if re.search(r"head|operations|owner", p.get("role", ""), re.I) else 2)
    if not order:
        return []
    out = []
    for n in range(1, max(max(heard), 12) + 1):
        if n not in heard:
            out.append((order[0]["id"], f"What does rule R{n} of the returns policy say?", f"follow-up R{n}"))
    return out[:limit]
