"""The harness's own state in SQLite (var/harness.db, gitignored because it holds world tokens).

orders      one row per order_id (the same order_id twice is one order)
deliveries  one row per request_id (the same request_id twice returns the first result)
versions    each running version of each product, and which one is live
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from .records import now_iso

_SCHEMA = """
CREATE TABLE IF NOT EXISTS orders (
    order_id      TEXT PRIMARY KEY,
    run_id        TEXT,
    kind          TEXT NOT NULL,
    product_id    TEXT NOT NULL,
    client_name   TEXT,
    request_text  TEXT,
    world_json    TEXT,          -- holds tokens: never copied to records
    virtual_now   TEXT,
    gateway_json  TEXT,          -- holds a key: never copied to records
    state         TEXT NOT NULL,
    stage         TEXT,
    note          TEXT,
    release_json  TEXT,
    answer_json   TEXT NOT NULL, -- the first answer to submit_order, returned on repeats
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS deliveries (
    request_id        TEXT PRIMARY KEY,
    product_id        TEXT NOT NULL,
    run_id            TEXT,
    kind              TEXT,
    virtual_now       TEXT,
    payload_json      TEXT,
    status            TEXT,
    served_by_version TEXT,
    result_json       TEXT,      -- the first answer, returned on repeats
    received_at       TEXT NOT NULL,
    answered_at       TEXT,
    latency_ms        INTEGER,
    repeats           INTEGER NOT NULL DEFAULT 0,
    final_json        TEXT       -- outcome of work finished after a `deferred` answer
);
CREATE TABLE IF NOT EXISTS webhooks (
    webhook_id   TEXT PRIMARY KEY,  -- Standard Webhooks message id: a repeat gets the first answer
    status       INTEGER NOT NULL,
    content_type TEXT,
    body         BLOB,
    seen_at      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS versions (
    product_id   TEXT NOT NULL,
    version      TEXT NOT NULL,
    base_url     TEXT NOT NULL,
    commit_sha   TEXT,
    state        TEXT NOT NULL,  -- starting, healthy, live, draining, stopped, failed
    started_at   TEXT NOT NULL,
    live_since   TEXT,
    PRIMARY KEY (product_id, version)
);
"""


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.executescript(_SCHEMA)
        self._lock = threading.Lock()

    def _q(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._db.execute(sql, args).fetchall()

    # ---- orders -------------------------------------------------------------
    def get_order(self, order_id: str) -> dict[str, Any] | None:
        rows = self._q("SELECT * FROM orders WHERE order_id = ?", (order_id,))
        return dict(rows[0]) if rows else None

    def archive_run(self, run_id: str) -> None:
        """Move one finished run's orders and deliveries aside under `<id>~<run8>`. Sim Hours reuses
        order ids ("halden-order-1") and request ids across runs of the same scenario; without this a
        second run's order was taken as a repeat of the first run's (Halden run 2, 15 Dec)."""
        tag = "~" + (run_id or "none")[:8]
        self._q("UPDATE orders SET order_id = order_id || ? WHERE run_id IS ? AND order_id NOT LIKE '%~%'",
                (tag, run_id))
        self._q("UPDATE deliveries SET request_id = request_id || ? WHERE run_id IS ? AND request_id NOT LIKE '%~%'",
                (tag, run_id))

    def insert_order(self, order: dict[str, Any], answer: dict[str, Any]) -> bool:
        """Insert a new order. Returns False if the order_id already exists."""
        ts = now_iso()
        try:
            self._q(
                "INSERT INTO orders (order_id, run_id, kind, product_id, client_name, request_text, world_json,"
                " virtual_now, gateway_json, state, stage, note, answer_json, created_at, updated_at)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    order["order_id"], order.get("run_id"), order["kind"], order["product_id"],
                    order.get("client_name"), order.get("request_text"), json.dumps(order.get("world") or {}),
                    order.get("virtual_now"), json.dumps(order.get("model_gateway")) if order.get("model_gateway") else None,
                    "queued", None, "order received", json.dumps(answer), ts, ts,
                ),
            )
            return True
        except sqlite3.IntegrityError:
            return False

    def set_order_state(self, order_id: str, state: str, stage: str | None = None, note: str | None = None,
                        release: dict[str, Any] | None = None) -> None:
        sets, args = ["state = ?", "updated_at = ?"], [state, now_iso()]
        if stage is not None:
            sets.append("stage = ?"); args.append(stage)
        if note is not None:
            sets.append("note = ?"); args.append(note)
        if release is not None:
            sets.append("release_json = ?"); args.append(json.dumps(release))
        self._q(f"UPDATE orders SET {', '.join(sets)} WHERE order_id = ?", (*args, order_id))

    def run_id_for_product(self, product_id: str) -> str | None:
        rows = self._q(
            "SELECT run_id FROM orders WHERE product_id = ? ORDER BY created_at DESC LIMIT 1", (product_id,)
        )
        return rows[0]["run_id"] if rows else None

    # ---- deliveries ---------------------------------------------------------
    def get_delivery(self, request_id: str) -> dict[str, Any] | None:
        rows = self._q("SELECT * FROM deliveries WHERE request_id = ?", (request_id,))
        return dict(rows[0]) if rows else None

    def insert_delivery(self, d: dict[str, Any]) -> bool:
        try:
            self._q(
                "INSERT INTO deliveries (request_id, product_id, run_id, kind, virtual_now, payload_json, received_at)"
                " VALUES (?,?,?,?,?,?,?)",
                (d["request_id"], d["product_id"], d.get("run_id"), d.get("kind"), d.get("virtual_now"),
                 json.dumps(d.get("payload")), now_iso()),
            )
            return True
        except sqlite3.IntegrityError:
            return False

    def answer_delivery(self, request_id: str, result: dict[str, Any], latency_ms: int) -> None:
        self._q(
            "UPDATE deliveries SET status = ?, served_by_version = ?, result_json = ?, answered_at = ?, latency_ms = ?"
            " WHERE request_id = ? AND result_json IS NULL",
            (result.get("status"), result.get("served_by_version"), json.dumps(result), now_iso(), latency_ms,
             request_id),
        )

    def finish_delivery(self, request_id: str, final: dict[str, Any]) -> None:
        self._q("UPDATE deliveries SET final_json = ? WHERE request_id = ?", (json.dumps(final), request_id))

    def count_repeat(self, request_id: str) -> None:
        self._q("UPDATE deliveries SET repeats = repeats + 1 WHERE request_id = ?", (request_id,))

    # ---- webhook messages ----------------------------------------------------------
    def get_webhook(self, webhook_id: str) -> dict[str, Any] | None:
        rows = self._q("SELECT * FROM webhooks WHERE webhook_id = ?", (webhook_id,))
        return dict(rows[0]) if rows else None

    def save_webhook(self, webhook_id: str, status: int, content_type: str | None, body: bytes) -> None:
        self._q("INSERT OR IGNORE INTO webhooks (webhook_id, status, content_type, body, seen_at) VALUES (?,?,?,?,?)",
                (webhook_id, status, content_type, body, now_iso()))

    # ---- versions -----------------------------------------------------------
    def upsert_version(self, product_id: str, version: str, base_url: str, commit_sha: str | None, state: str) -> None:
        self._q(
            "INSERT INTO versions (product_id, version, base_url, commit_sha, state, started_at) VALUES (?,?,?,?,?,?)"
            " ON CONFLICT(product_id, version) DO UPDATE SET base_url = excluded.base_url,"
            " commit_sha = excluded.commit_sha, state = excluded.state",
            (product_id, version, base_url, commit_sha, state, now_iso()),
        )

    def set_version_state(self, product_id: str, version: str, state: str) -> None:
        self._q("UPDATE versions SET state = ? WHERE product_id = ? AND version = ?", (state, product_id, version))

    def make_live(self, product_id: str, version: str) -> str | None:
        """Switch the product's live version. Returns the version that was live before, if any."""
        with self._lock:
            cur = self._db.execute(
                "SELECT version FROM versions WHERE product_id = ? AND state = 'live'", (product_id,)
            ).fetchone()
            previous = cur["version"] if cur else None
            self._db.execute("BEGIN IMMEDIATE")
            try:
                if previous and previous != version:
                    self._db.execute(
                        "UPDATE versions SET state = 'draining' WHERE product_id = ? AND version = ?",
                        (product_id, previous),
                    )
                self._db.execute(
                    "UPDATE versions SET state = 'live', live_since = ? WHERE product_id = ? AND version = ?",
                    (now_iso(), product_id, version),
                )
                self._db.execute("COMMIT")
            except Exception:
                self._db.execute("ROLLBACK")
                raise
            return previous

    def live_version(self, product_id: str) -> dict[str, Any] | None:
        rows = self._q("SELECT * FROM versions WHERE product_id = ? AND state = 'live'", (product_id,))
        return dict(rows[0]) if rows else None
