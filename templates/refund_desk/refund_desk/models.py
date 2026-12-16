"""One OpenAI-compatible chat client over several providers, tried in order.

Order: the Sim Hours model gateway (when the order offered one; Sim Hours then measures cost),
then Google AI Studio (Gemini, free tier), then Mistral (free plan). A provider that fails or is
rate-limited is skipped for a short cool-down. Usage is counted for the ledger.
"""

from __future__ import annotations

import json
import logging
import os
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

log = logging.getLogger(__name__)


@dataclass
class Provider:
    name: str
    base_url: str
    api_key: str
    model: str
    cooldown_until: float = 0.0


@dataclass
class Usage:
    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    by_provider: dict[str, int] = field(default_factory=dict)


def providers_from_env() -> list[Provider]:
    out: list[Provider] = []
    gw_url = os.environ.get("SIMHOURS_MODEL_OPENAI_BASE_URL") or os.environ.get("GATEWAY_OPENAI_BASE_URL")
    gw_key = os.environ.get("SIMHOURS_MODEL_API_KEY") or os.environ.get("GATEWAY_API_KEY")
    if gw_url and gw_key:
        out.append(Provider("gateway", gw_url.rstrip("/"), gw_key, os.environ.get("GATEWAY_MODEL", "gpt-4o-mini")))
    if os.environ.get("GEMINI_API_KEY"):
        out.append(Provider("gemini", "https://generativelanguage.googleapis.com/v1beta/openai",
                            os.environ["GEMINI_API_KEY"], os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")))
        # A second free model on the same key: Google's busy models answer 503 for minutes at a time.
        out.append(Provider("gemini-backup", "https://generativelanguage.googleapis.com/v1beta/openai",
                            os.environ["GEMINI_API_KEY"],
                            os.environ.get("GEMINI_BACKUP_MODEL", "gemini-3.1-flash-lite")))
    if os.environ.get("MISTRAL_API_KEY"):
        out.append(Provider("mistral", "https://api.mistral.ai/v1", os.environ["MISTRAL_API_KEY"],
                            os.environ.get("MISTRAL_MODEL", "mistral-small-latest")))
    return out


class ModelClient:
    def __init__(self, providers: list[Provider] | None = None, timeout_s: float = 30.0):
        self.providers = providers if providers is not None else providers_from_env()
        self.usage = Usage()
        self._http = httpx.AsyncClient(timeout=timeout_s)

    @property
    def available(self) -> bool:
        return bool(self.providers)

    async def json_chat(self, system: str, user: str) -> tuple[dict[str, Any], str]:
        """Ask for a JSON object. Returns (object, provider name). Raises if every provider fails."""
        errors = []
        for p in self.providers:
            if time.monotonic() < p.cooldown_until:
                continue
            try:
                body_out: dict[str, Any] = {
                    "model": p.model, "temperature": 0, "response_format": {"type": "json_object"},
                    "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
                if p.name.startswith("gemini"):
                    # Gemini 3.x "thinks" by default (about 8 s a call); minimal brings it to about 1.6 s.
                    body_out["reasoning_effort"] = "minimal"
                resp = await self._http.post(f"{p.base_url}/chat/completions",
                                             headers={"Authorization": f"Bearer {p.api_key}"}, json=body_out)
                if resp.status_code == 400 and "reasoning_effort" in body_out:
                    body_out.pop("reasoning_effort")
                    resp = await self._http.post(f"{p.base_url}/chat/completions",
                                                 headers={"Authorization": f"Bearer {p.api_key}"}, json=body_out)
                if resp.status_code in (401, 402, 403, 404):
                    # Bad key, no plan, or a retired model: it will not work on the next ticket either.
                    p.cooldown_until = time.monotonic() + 3600
                    errors.append(f"{p.name}: HTTP {resp.status_code}")
                    continue
                if resp.status_code in (429, 500, 502, 503, 504):
                    p.cooldown_until = time.monotonic() + (30 if resp.status_code == 429 else 10)
                    errors.append(f"{p.name}: HTTP {resp.status_code}")
                    continue
                resp.raise_for_status()
                body = resp.json()
                text = body["choices"][0]["message"]["content"] or ""
                usage = body.get("usage") or {}
                self.usage.calls += 1
                self.usage.tokens_in += int(usage.get("prompt_tokens", 0))
                self.usage.tokens_out += int(usage.get("completion_tokens", 0))
                self.usage.by_provider[p.name] = self.usage.by_provider.get(p.name, 0) + 1
                return _parse_json(text), f"{p.name}:{p.model}"
            except Exception as exc:  # network error, bad JSON: try the next provider
                p.cooldown_until = time.monotonic() + 5
                errors.append(f"{p.name}: {type(exc).__name__}: {exc}"[:200])
        raise RuntimeError("no model answered: " + "; ".join(errors))


def _parse_json(text: str) -> dict[str, Any]:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{"):]
    start, end = text.find("{"), text.rfind("}")
    return json.loads(text[start:end + 1])
