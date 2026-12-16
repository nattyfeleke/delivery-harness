"""Checking that a call came from Sim Hours and is fresh.

Sim Hours signs every request with Standard Webhooks (https://www.standardwebhooks.com/):
    webhook-id         unique per message (a repeat of the same message keeps its id)
    webhook-timestamp  unix seconds
    webhook-signature  space-separated "v1,<base64 HMAC-SHA256>" entries
The signed content is "<webhook-id>.<webhook-timestamp>.<raw body>", keyed with the endpoint's
signing secret ("whsec_<base64 key>"). A timestamp more than 5 minutes off is refused.

The brief's earlier scheme (Authorization: Bearer <secret> + X-SimHours-Signature: t=..,v1=<hex>)
is still accepted, in case a caller uses it.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
from dataclasses import dataclass


@dataclass(frozen=True)
class Verdict:
    ok: bool
    reason: str
    webhook_id: str | None = None


def _keys(secret: str) -> list[bytes]:
    """The key bytes a secret may stand for: base64 after 'whsec_' (the standard), else raw text."""
    keys: list[bytes] = []
    s = secret.strip()
    body = s[len("whsec_"):] if s.startswith("whsec_") else s
    try:
        keys.append(base64.b64decode(body + "=" * (-len(body) % 4), validate=True))
    except Exception:
        pass
    keys.append(s.encode())
    if body != s:
        keys.append(body.encode())
    return keys


def sign_standard(secret: str, webhook_id: str, timestamp: int, body: bytes) -> str:
    key = _keys(secret)[0]
    mac = hmac.new(key, f"{webhook_id}.{timestamp}.".encode() + body, hashlib.sha256).digest()
    return "v1," + base64.b64encode(mac).decode()


def verify_standard(secrets: list[str], webhook_id: str | None, timestamp: str | None, signature: str | None,
                    body: bytes, now: float, tolerance_s: int = 300) -> Verdict:
    if not secrets:
        return Verdict(False, "no_secret_configured", webhook_id)
    if not webhook_id or not timestamp or not signature:
        return Verdict(False, "missing_webhook_headers", webhook_id)
    try:
        ts = int(timestamp)
    except ValueError:
        return Verdict(False, "malformed_timestamp", webhook_id)
    if abs(now - ts) > tolerance_s:
        return Verdict(False, "stale_timestamp", webhook_id)
    given = []
    for part in signature.split():
        version, _, sig = part.partition(",")
        if version == "v1" and sig:
            try:
                given.append(base64.b64decode(sig))
            except Exception:
                continue
    if not given:
        return Verdict(False, "malformed_signature", webhook_id)
    content = f"{webhook_id}.{ts}.".encode() + body
    for secret in secrets:
        for key in _keys(secret):
            expected = hmac.new(key, content, hashlib.sha256).digest()
            if any(hmac.compare_digest(expected, g) for g in given):
                return Verdict(True, "ok", webhook_id)
    return Verdict(False, "bad_signature", webhook_id)


# ---- the brief's earlier scheme -------------------------------------------------------------
def sign(secret: str, body: bytes, t: int) -> str:
    mac = hmac.new(secret.encode(), f"{t}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={t},v1={mac}"


def _parse(header: str) -> tuple[int | None, list[str]]:
    t: int | None = None
    sigs: list[str] = []
    for part in header.split(","):
        key, _, value = part.strip().partition("=")
        if key == "t":
            try:
                t = int(value)
            except ValueError:
                return None, []
        elif key == "v1" and value:
            sigs.append(value.lower())
    return t, sigs


def verify(secret: str, authorization: str | None, signature: str | None, body: bytes, now: float,
           tolerance_s: int = 300) -> Verdict:
    if not secret:
        return Verdict(False, "no_secret_configured")
    expected_auth = f"Bearer {secret}"
    if not authorization or not hmac.compare_digest(authorization.strip().encode(), expected_auth.encode()):
        return Verdict(False, "bad_bearer")
    if not signature:
        return Verdict(False, "no_signature")
    t, sigs = _parse(signature)
    if t is None or not sigs:
        return Verdict(False, "malformed_signature")
    if abs(now - t) > tolerance_s:
        return Verdict(False, "stale_timestamp")
    expected = hmac.new(secret.encode(), f"{t}.".encode() + body, hashlib.sha256).hexdigest()
    if any(hmac.compare_digest(expected, s) for s in sigs):
        return Verdict(True, "ok")
    return Verdict(False, "bad_signature")


def verify_any(secrets: list[str], headers: dict[str, str], body: bytes, now: float,
               tolerance_s: int = 300) -> Verdict:
    """Standard Webhooks when its headers are present, else the brief's scheme."""
    if "webhook-signature" in headers or "webhook-id" in headers:
        return verify_standard(secrets, headers.get("webhook-id"), headers.get("webhook-timestamp"),
                               headers.get("webhook-signature"), body, now, tolerance_s)
    if "x-simhours-signature" in headers:
        last = Verdict(False, "no_secret_configured")
        for s in secrets:
            last = verify(s, headers.get("authorization"), headers.get("x-simhours-signature"), body, now,
                          tolerance_s)
            if last.ok:
                return last
        return last
    return Verdict(False, "unsigned")
