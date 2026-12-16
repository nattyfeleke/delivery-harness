"""Settings, read from the environment (and from .env when present).

Secrets (the registration secret, model keys) live only in the environment, never in records.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    secrets: list[str]  # Sim Hours endpoint signing secrets (one per registered endpoint)
    host: str
    port: int
    records_dir: Path  # where ledger/, conversations/, deliveries/, releases/ live
    var_dir: Path  # runtime state: SQLite, product workspaces (gitignored)
    log_dir: Path  # raw front-door logs (gitignored)
    repo_url: str
    signature_tolerance_s: int
    deliver_guard_s: float  # answer `deferred` if a delivery is still working after this long


def load_settings() -> Settings:
    load_dotenv(ROOT / ".env", override=False)
    records = Path(os.environ.get("HARNESS_RECORDS_DIR", ROOT))
    var = Path(os.environ.get("SIMHOURS_WORKDIR") or os.environ.get("HARNESS_VAR_DIR") or ROOT / "var")
    return Settings(
        secrets=[x.strip() for x in (os.environ.get("SIMHOURS_SIGNING_SECRET", "") + ","
                                      + os.environ.get("SIMHOURS_SECRET", "")).split(",") if x.strip()],
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "8787")),
        records_dir=records,
        var_dir=var,
        log_dir=Path(os.environ.get("HARNESS_LOG_DIR", ROOT / "logs")),
        repo_url=os.environ.get("HARNESS_REPO_URL", ""),
        signature_tolerance_s=int(os.environ.get("SIGNATURE_TOLERANCE_S", "300")),
        deliver_guard_s=float(os.environ.get("DELIVER_GUARD_S", "50")),
    )


# ---- the harness's own public address -----------------------------------------------------
# Needed for release.webhook_url and endpoints.health. Set PUBLIC_BASE_URL (for example the
# Cloudflare tunnel address); otherwise the address Sim Hours last called us on is used.
_runtime: dict[str, str | None] = {"seen_base": None}


def remember_public_base(base: str) -> None:
    if base.startswith("https://") and "localhost" not in base and "127.0.0.1" not in base:
        _runtime["seen_base"] = base.rstrip("/")


def public_base_url() -> str | None:
    env = os.environ.get("PUBLIC_BASE_URL", "").strip().rstrip("/")
    return env or _runtime["seen_base"]


def product_repo_url(product_id: str) -> str | None:
    """https URL of a product's hosted repository, once products are pushed (PRODUCT_REPO_BASE)."""
    base = os.environ.get("PRODUCT_REPO_BASE", "").strip().rstrip("/")
    return f"{base}/{product_id}" if base.startswith("https://") else None
