"""The box desk's own state, in SQLite. Every running version of the product opens the same
file, so a request that moves between versions during a change-over still sees what was done.

tickets   the decision taken for each ticket, the policy version it used, and its approval
events    every approval.decided event_id already handled (duplicates change nothing)
effects   every side effect already done, by idempotency key (a second attempt is skipped)
"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tickets (
    ticket_id      TEXT PRIMARY KEY,
    order_id       TEXT,
    email          TEXT,
    phase          TEXT NOT NULL,   -- decided, awaiting_approval, done, waiting_on_customer, handed_off
    decision_json  TEXT,
    policy_version TEXT,
    served_by      TEXT,
    approval_id    TEXT,
    summary        TEXT,
    settled        TEXT,
    updated_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS tickets_by_approval ON tickets(approval_id);
CREATE TABLE IF NOT EXISTS events (
    event_id   TEXT PRIMARY KEY,
    seen_at    TEXT NOT NULL,
    result     TEXT
);
CREATE TABLE IF NOT EXISTS seen (
    ticket_id  TEXT PRIMARY KEY,
    kind       TEXT,
    order_id   TEXT,
    at         TEXT
);
CREATE TABLE IF NOT EXISTS effects (
    key        TEXT PRIMARY KEY,
    tool       TEXT NOT NULL,
    result     TEXT,
    done_at    TEXT NOT NULL
);
"""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


class State:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None, timeout=30)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA busy_timeout=30000")
        self._db.executescript(_SCHEMA)
        self._lock = threading.Lock()

    def _q(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    # tickets
    def ticket(self, ticket_id: str) -> dict[str, Any] | None:
        rows = self._q("SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,))
        if not rows:
            return None
        t = dict(rows[0])
        t["decision"] = json.loads(t["decision_json"]) if t["decision_json"] else None
        return t

    def ticket_by_approval(self, approval_id: str) -> dict[str, Any] | None:
        rows = self._q("SELECT ticket_id FROM tickets WHERE approval_id = ?", (approval_id,))
        return self.ticket(rows[0]["ticket_id"]) if rows else None

    def save_ticket(self, ticket_id: str, **fields: Any) -> None:
        if "decision" in fields:
            fields["decision_json"] = json.dumps(fields.pop("decision"), default=str)
        fields["updated_at"] = _now()
        existing = self._q("SELECT 1 FROM tickets WHERE ticket_id = ?", (ticket_id,))
        if existing:
            sets = ", ".join(f"{k} = ?" for k in fields)
            self._q(f"UPDATE tickets SET {sets} WHERE ticket_id = ?", (*fields.values(), ticket_id))
        else:
            fields.setdefault("phase", "decided")
            cols = ", ".join(["ticket_id", *fields])
            marks = ", ".join("?" for _ in range(len(fields) + 1))
            self._q(f"INSERT INTO tickets ({cols}) VALUES ({marks})", (ticket_id, *fields.values()))

    # events
    def claim_event(self, event_id: str, stale_s: float = 30.0) -> bool:
        """True the first time an event_id is seen; False for a duplicate. A claim with no result after
        `stale_s` was abandoned (its process stopped mid-way, as an old version does after a switch) and
        may be taken over: the side effects it may have started carry idempotency keys."""
        try:
            self._q("INSERT INTO events (event_id, seen_at) VALUES (?, ?)", (event_id, _now()))
            return True
        except sqlite3.IntegrityError:
            row = self.get_event(event_id) or {}
            if row.get("result") is not None:
                return False
            try:
                age = (datetime.now(UTC) - datetime.fromisoformat(row["seen_at"])).total_seconds()
            except (KeyError, TypeError, ValueError):
                return False
            if age < stale_s:
                return False
            self._q("UPDATE events SET seen_at = ? WHERE event_id = ? AND result IS NULL", (_now(), event_id))
            return True

    def release_event(self, event_id: str) -> None:
        """Forget a claimed event whose handling failed, so a repeat or the approval poll can finish it."""
        self._q("DELETE FROM events WHERE event_id = ? AND result IS NULL", (event_id,))

    def awaiting_approval(self) -> list[dict[str, Any]]:
        """Tickets still waiting for an approval decision."""
        rows = self._q("SELECT ticket_id FROM tickets WHERE phase = 'awaiting_approval' AND approval_id IS NOT NULL")
        return [t for t in (self.ticket(r["ticket_id"]) for r in rows) if t]

    def event_result(self, event_id: str, result: str) -> None:
        self._q("UPDATE events SET result = ? WHERE event_id = ?", (result, event_id))

    def get_event(self, event_id: str) -> dict[str, Any] | None:
        rows = self._q("SELECT * FROM events WHERE event_id = ?", (event_id,))
        return dict(rows[0]) if rows else None

    # effects
    def effect(self, key: str) -> dict[str, Any] | None:
        rows = self._q("SELECT * FROM effects WHERE key = ?", (key,))
        return dict(rows[0]) if rows else None

    def record_effect(self, key: str, tool: str, result: Any) -> None:
        self._q("INSERT OR IGNORE INTO effects (key, tool, result, done_at) VALUES (?,?,?,?)",
                (key, tool, json.dumps(result, default=str)[:4000], _now()))

    # what each ticket was about (for the weekly packing report)
    def saw(self, ticket_id: str, kind: str, order_id: str, at: str) -> None:
        self._q("INSERT OR IGNORE INTO seen (ticket_id, kind, order_id, at) VALUES (?,?,?,?)",
                (ticket_id, kind, order_id, at))

    def counts(self) -> dict[str, int]:
        return {r["kind"]: r["n"] for r in self._q("SELECT kind, COUNT(*) AS n FROM seen GROUP BY kind")}

    def tickets_for_order(self, order_id: str) -> list[dict[str, Any]]:
        rows = self._q("SELECT ticket_id FROM tickets WHERE order_id = ? ORDER BY updated_at", (order_id,))
        return [t for t in (self.ticket(r["ticket_id"]) for r in rows) if t]

