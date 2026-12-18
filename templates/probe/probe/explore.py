"""Which world tools are safe to call, and with what arguments.

The probe only calls tools whose names read as lookups (get, list, find ...) and never one whose
name reads as a change (refund, create, set, send ...). Arguments come only from values already
seen: the delivery's payload and earlier lookup results.
"""

from __future__ import annotations

import re
from typing import Any

READ_WORDS = {"get", "list", "find", "search", "read", "view", "lookup", "show", "describe", "fetch", "query",
              "history", "status", "info", "details"}
WRITE_WORDS = {"refund", "credit", "create", "update", "set", "post", "send", "reply", "note", "cancel", "pause",
               "resume", "skip", "charge", "request", "approve", "reject", "label", "exchange", "replacement",
               "delete", "add", "remove", "assign", "mark", "report", "reset", "book", "move", "swap", "change",
               "issue", "apply", "submit", "write", "edit", "close", "notify", "email", "sms", "pay",
               "refund", "void", "hold", "release", "publish", "complete", "confirm", "substitute", "reschedule",
               "ship", "dispatch", "subscribe", "unsubscribe", "comment", "tag", "escalate", "transfer"}


def is_read_only(name: str) -> bool:
    words = set(re.split(r"[_\-.\s]+", name.lower()))
    return bool(words & READ_WORDS) and not (words & WRITE_WORDS)


def required_args(schema: dict[str, Any] | None) -> list[str]:
    return list((schema or {}).get("required") or [])


def collect_values(x: Any, into: dict[str, set[str]], depth: int = 0) -> None:
    """Every scalar under a key (ids, emails, weeks ...), to fill later lookups."""
    if depth > 6:
        return
    if isinstance(x, dict):
        for k, v in x.items():
            if isinstance(v, (str, int)) and not isinstance(v, bool) and str(v) and len(str(v)) <= 80:
                into.setdefault(str(k), set()).add(str(v))
            else:
                collect_values(v, into, depth + 1)
    elif isinstance(x, list):
        for v in x[:50]:
            collect_values(v, into, depth + 1)


def candidate_calls(tools: dict[str, dict[str, Any]], known: dict[str, set[str]],
                    done: set[str], limit: int = 12) -> list[tuple[str, dict[str, Any]]]:
    """(tool, args) lookups that every required argument can be filled for, not made before."""
    out: list[tuple[str, dict[str, Any]]] = []
    for name, schema in sorted(tools.items()):
        if not is_read_only(name):
            continue
        req = required_args(schema)
        if not req:
            continue
        props = (schema or {}).get("properties") or {}
        choices = []
        for r in req:
            vals = sorted(known.get(r, set()))[:3]
            if not vals:
                break
            typ = (props.get(r) or {}).get("type")
            choices.append([(r, int(v) if typ == "integer" and v.isdigit() else v) for v in vals])
        else:
            for combo in _product(choices)[:3]:
                args = dict(combo)
                key = f"{name}:{sorted(args.items())}"
                if key not in done:
                    done.add(key)
                    out.append((name, args))
        if len(out) >= limit:
            break
    return out[:limit]


def _product(choices: list[list[tuple[str, Any]]]) -> list[list[tuple[str, Any]]]:
    combos: list[list[tuple[str, Any]]] = [[]]
    for c in choices:
        combos = [x + [y] for x in combos for y in c]
    return combos
