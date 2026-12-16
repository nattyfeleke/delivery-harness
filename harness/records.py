"""Append-only records that the final docs are built from.

    ledger/<product_id>.jsonl         every stage run
    conversations/<order_id>.jsonl    every brief read and question asked, with its answer
    deliveries/<run_id>.jsonl         every delivery served (request id, version, status, time)
    releases/releases.jsonl           every release
    orders/orders.jsonl               every order received (tokens removed)

One JSON object per line. Records never hold tokens or keys: `redact` removes them.
"""

from __future__ import annotations

import json
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_SECRET_MARKERS = ("token", "secret", "api_key", "apikey", "authorization", "password")
_SECRET_EXACT = {"key"}
# Counts, not secrets: kept so the ledger shows model use.
_NOT_SECRET = {"tokens_in", "tokens_out", "max_tokens", "total_tokens"}


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def redact(value: Any) -> Any:
    """Copy `value` with every secret-looking field replaced."""
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            lk = str(k).lower()
            if lk not in _NOT_SECRET and (lk in _SECRET_EXACT or any(m in lk for m in _SECRET_MARKERS)):
                out[k] = "[redacted]"
            else:
                out[k] = redact(v)
        return out
    if isinstance(value, list):
        return [redact(v) for v in value]
    return value


def _safe_name(name: str) -> str:
    keep = "".join(c if c.isalnum() or c in "-_." else "_" for c in name)
    return keep[:120] or "unknown"


class Records:
    def __init__(self, root: Path):
        self.root = root
        self._lock = threading.Lock()
        for sub in ("ledger", "conversations", "deliveries", "releases", "orders"):
            (root / sub).mkdir(parents=True, exist_ok=True)

    def _append(self, sub: str, name: str, record: dict[str, Any]) -> None:
        record = {"recorded_at": now_iso(), **redact(record)}
        line = json.dumps(record, ensure_ascii=False, default=str)
        path = self.root / sub / f"{_safe_name(name)}.jsonl"
        with self._lock, path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    def order(self, record: dict[str, Any]) -> None:
        self._append("orders", "orders", record)

    def stage(self, product_id: str, record: dict[str, Any]) -> None:
        """One stage run: product, stage, harness, model, tokens, cost, time, outcome, commit."""
        self._append("ledger", product_id, {"product_id": product_id, **record})

    def conversation(self, order_id: str, record: dict[str, Any]) -> None:
        self._append("conversations", order_id, {"order_id": order_id, **record})

    def delivery(self, run_id: str, record: dict[str, Any]) -> None:
        self._append("deliveries", run_id or "unknown-run", record)

    def release(self, record: dict[str, Any]) -> None:
        self._append("releases", "releases", record)
