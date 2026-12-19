"""Orders and the stage loop.

`submit_order` stores the order and answers at once; `OrderRunner.run` works through the stages
in the background. Every stage run is written to ledger/<product_id>.jsonl with its harness,
model, tokens, cost, time, outcome and commit.

new_product:  discover -> mold -> implement -> evaluate (gate) -> deploy -> release (mark_build_complete)
change:       mold (change) -> implement -> evaluate (gate) -> deploy beside the live version ->
              switch traffic -> report_change_live -> drain and stop the old version
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import json
import logging
import re
import time
import traceback
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import box_mold, build, discovery
from .config import product_repo_url, public_base_url
from .models import ModelClient, Provider, providers_from_env
from .records import Records, now_iso
from .store import Store
from .world import WorldClient

log = logging.getLogger(__name__)

MAX_QUESTIONS_PER_ORDER = 60
# Larkspur Run D: Sim Hours' world API answered 504 for every call from the start of the order, the
# discover stage gave up after ~18 minutes and the run was abandoned when its 2-hour token expired.
# Discovery now keeps trying until this long after the order arrived (leaving time to build and serve).
PATIENCE_S = 55 * 60
# A template is chosen by the client it was made for. Matching on words in the request ("refund")
# would hand the Halden refund desk to any new client that mentions refunds.
TEMPLATE_FOR = [(("halden",), "refund_desk"), (("larkspur",), "box_desk")]


# A client with no product yet gets the read-only probe: it answers every delivery `deferred`, moves
# nothing, and logs what the live world sends so the real product can be built from it.
PROBE = "probe"


def template_for(client_name: str) -> str | None:
    name = (client_name or "").lower()
    return next((t for keys, t in TEMPLATE_FOR if any(k in name for k in keys)), None)


def _synthetic(world_cfg: dict[str, Any]) -> bool:
    """Check contract sends a synthetic world (not https). HARNESS_ALLOW_HTTP_WORLD=1 lets the local
    rehearsal (scripts/rehearse.py) use its http stand-in world."""
    url = str(world_cfg.get("mcp_url", ""))
    return not url.startswith("https://") and not os.environ.get("HARNESS_ALLOW_HTTP_WORLD")


def _plan_from(table: list, people: list[dict[str, Any]]) -> list[tuple[str, str, str]]:
    """(person, question, why) from a template's question table, matched on each person's role."""
    plan = []
    for person in people:
        # The role first ("account-manager"), then the display name ("Tomás · Office accounts").
        texts = [str(person.get("role", "")).lower(),
                 f"{person.get('name', '')} {person.get('ask_about', '')}".lower()]
        match = next((qs for text in texts for keys, qs in table if any(k in text for k in keys)), None)
        if match:
            plan += [(person["id"], q, why) for q, why in match]
    return plan


def product_id_for(client_name: str, order_id: str, run_id: str = "") -> str:
    """One product per run: runs of one scenario reuse order ids, and a product id shared across
    runs would also share its workspace and live version."""
    slug = re.sub(r"[^a-z0-9]+", "-", (client_name or "client").lower()).strip("-")[:40] or "client"
    return f"{slug}-{hashlib.sha256(f'{run_id}:{order_id}'.encode()).hexdigest()[:6]}"


def gateway_env(gateway: dict[str, Any] | None) -> dict[str, str]:
    """Map the order's model_gateway (shape not fixed by the contract) to the product's env names."""
    if not gateway:
        return {}
    flat: dict[str, Any] = {}

    def walk(prefix: str, x: Any) -> None:
        if isinstance(x, dict):
            for k, v in x.items():
                walk(f"{prefix}{k}.".lower(), v)
        else:
            flat[prefix.rstrip(".")] = x

    walk("", gateway)
    url = next((v for k, v in flat.items() if "openai" in k and isinstance(v, str) and v.startswith("http")), None)
    url = url or next((v for k, v in flat.items() if isinstance(v, str) and v.startswith("http")), None)
    key = next((v for k, v in flat.items() if k.split(".")[-1] in ("key", "api_key", "token", "apikey")), None)
    model = next((v for k, v in flat.items() if "model" in k and isinstance(v, str) and not v.startswith("http")),
                 None)
    if isinstance(flat.get("models.0"), str):
        model = flat["models.0"]
    env = {}
    if url and key:
        env = {"GATEWAY_OPENAI_BASE_URL": url, "GATEWAY_API_KEY": str(key)}
        if model:
            env["GATEWAY_MODEL"] = model
    return env


@dataclass
class StageResult:
    outcome: str = "ok"  # ok, failed, skipped
    harness: str = "delivery-harness"
    model: str | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0
    commit: str | None = None
    note: str = ""
    extra: dict[str, Any] = field(default_factory=dict)


class Conversation:
    """world_ask with every question and answer recorded, and the 60-question cap enforced."""

    def __init__(self, order_id: str, world: WorldClient, records: Records, run_id: str = "",
                 product_id: str = ""):
        self.order_id = order_id
        # Order ids repeat across runs (every Larkspur run sends "larkspur-order-1"): each record
        # names its run and product so one run's questions can be told from another's.
        self.tag = {"run_id": run_id, "product_id": product_id}
        self.world = world
        self.records = records
        self.asked = 0
        self.transcript: list[dict[str, Any]] = []

        self.tools: dict[str, dict[str, Any]] = {}

    async def load_tools(self) -> list[dict[str, Any]]:
        listed = await self.world.list_tools()
        self.tools = {t["name"]: (t.get("input_schema") or {}) for t in listed}
        return listed

    async def _ensure_tools(self) -> None:
        """Run D: listing the tools failed during an outage, and every later call then used a guessed
        tool name ("world_brief") that the world refused forever. No list yet: fetch it first (raises
        while the world is unreachable, so the caller's retry tries again)."""
        if not self.tools:
            await self.load_tools()

    def _pick(self, *names: str) -> str:
        """The first of `names` the world offers (the brief and the scenario page use different names)."""
        for n in names:
            if n in self.tools:
                return n
        return names[0]

    def _arg(self, tool: str, *names: str) -> str:
        props = (self.tools.get(tool) or {}).get("properties") or {}
        return next((n for n in names if n in props), names[0])

    async def brief(self) -> Any:
        await self._ensure_tools()
        tool = self._pick("world_brief", "view", "brief")
        data = await self.world.call(tool, {})
        self.records.conversation(self.order_id, {**self.tag, "type": "brief", "tool": tool, "brief": data})
        return data

    async def read_policy_pages(self) -> dict[str, Any]:
        """The client's own policy pages: policy_list, then policy_read for each page."""
        pages: dict[str, Any] = {}
        await self._ensure_tools()
        if "policy_list" not in self.tools:
            return pages
        listed = await self.world.call("policy_list", {})  # raises while unreachable: the caller retries
        pages["policy_list"] = listed
        items = listed if isinstance(listed, list) else next(
            (v for v in (listed or {}).values() if isinstance(v, list)), []) if isinstance(listed, dict) else []
        read_props = list(((self.tools.get("policy_read") or {}).get("properties") or {}).keys())
        for item in items[:20]:
            ident = item if isinstance(item, str) else (
                item.get("policy_id") or item.get("id") or item.get("slug") or item.get("name")) if isinstance(
                item, dict) else None
            if not ident or "policy_read" not in self.tools:
                continue
            arg = next((n for n in ("page_id", "policy_id", "id", "slug", "page", "name") if n in read_props),
                       read_props[0] if read_props else "policy_id")
            try:
                pages[f"policy_read:{ident}"] = await self.world.call("policy_read", {arg: ident})
            except Exception as exc:
                pages[f"policy_read:{ident}"] = {"error": str(exc)[:300]}
        if pages:
            self.records.conversation(self.order_id, {**self.tag, "type": "policy_pages", "pages": pages})
        return pages

    async def ask(self, person_id: str, question: str, why: str = "") -> str:
        if self.asked >= MAX_QUESTIONS_PER_ORDER:
            raise RuntimeError("question cap reached")
        await self._ensure_tools()
        n = self.asked + 1
        started = time.monotonic()
        tool = self._pick("world_ask", "ask_person", "ask")
        args = {self._arg(tool, "persona_id", "person_id", "person", "who", "to"): person_id,
                self._arg(tool, "question", "text", "message", "q"): question[:500]}
        data = await self.world.call(tool, args)
        self.asked += 1  # counted once the world has taken it (a refused call is not a question asked)
        answer = (data.get("answer") or data.get("reply") or data.get("text")) if isinstance(data, dict) else str(data)
        entry = {"type": "question", "n": n, "person_id": person_id, "question": question, "why": why,
                 "answer": answer, "latency_ms": int((time.monotonic() - started) * 1000)}
        self.records.conversation(self.order_id, {**self.tag, **entry, "raw": data})
        self.transcript.append(entry)
        return answer or ""


class OrderRunner:
    def __init__(self, store: Store, records: Records, var_dir: Path, traffic=None):
        self.store = store
        self.records = records
        self.var_dir = var_dir
        self.traffic = traffic
        self.fleet = build.Fleet(var_dir)
        if traffic is not None:
            traffic.revive = self.fleet.revive  # a version whose process died is restarted
        self._tasks: set[asyncio.Task] = set()
        self._product_locks: dict[str, asyncio.Lock] = {}

    def start(self, order_id: str) -> None:
        task = asyncio.get_running_loop().create_task(self.run(order_id))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def workspace(self, product_id: str) -> Path:
        path = self.var_dir / "workspace" / product_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _model(self, order: dict[str, Any]) -> ModelClient:
        env = gateway_env(json.loads(order["gateway_json"]) if order.get("gateway_json") else None)
        providers = providers_from_env()
        if env:
            providers.insert(0, Provider("gateway", env["GATEWAY_OPENAI_BASE_URL"].rstrip("/"), env["GATEWAY_API_KEY"],
                                         env.get("GATEWAY_MODEL", "gpt-4o-mini")))
        return ModelClient(providers)

    async def run(self, order_id: str) -> None:
        order = self.store.get_order(order_id)
        if not order:
            return
        lock = self._product_locks.setdefault(order["product_id"], asyncio.Lock())
        async with lock:
            try:
                if order["kind"] == "change":
                    await self._run_change(order)
                else:
                    await self._run_new(order)
            except Exception as exc:
                log.exception("order %s failed", order_id)
                self.store.set_order_state(order_id, "failed", None, f"{type(exc).__name__}: {exc}"[:300])

    # ---- stage bookkeeping ------------------------------------------------------------
    async def _stage(self, order: dict[str, Any], name: str,
                     fn: Callable[[], Awaitable[StageResult]]) -> StageResult:
        started_at, t0 = now_iso(), time.monotonic()
        try:
            result = await fn()
        except Exception as exc:
            result = StageResult(outcome="failed", note=f"{type(exc).__name__}: {exc}"[:500],
                                 extra={"trace": traceback.format_exc()[-2000:]})
        self.records.stage(order["product_id"], {
            "order_id": order["order_id"], "run_id": order["run_id"], "stage": name,
            "harness": result.harness, "model": result.model,
            "tokens_in": result.tokens_in, "tokens_out": result.tokens_out, "cost_usd": result.cost_usd,
            "started_at": started_at, "duration_s": round(time.monotonic() - t0, 3),
            "outcome": result.outcome, "commit": result.commit, "note": result.note, **result.extra,
        })
        if result.outcome == "failed":
            raise RuntimeError(f"stage {name} failed: {result.note}")
        return result

    def _world(self, order: dict[str, Any]) -> tuple[dict[str, Any], WorldClient]:
        cfg = json.loads(order["world_json"] or "{}")
        return cfg, WorldClient(cfg.get("mcp_url", ""), cfg.get("factory_token", ""))

    # ---- a new product ----------------------------------------------------------------
    async def _run_new(self, order: dict[str, Any]) -> None:
        oid, pid = order["order_id"], order["product_id"]
        ws = self.workspace(pid)
        world_cfg, world = self._world(order)
        if _synthetic(world_cfg):
            # Check contract sends a synthetic world: do no background work against it.
            self.store.set_order_state(oid, "queued", None, "synthetic world (contract check): no build started")
            return
        conv = Conversation(oid, world, self.records, order.get("run_id") or "", pid)
        model = self._model(order)
        ctx: dict[str, Any] = {}

        self.store.set_order_state(oid, "discovering", "discover", "reading the brief and asking the client's people")
        deadline = time.monotonic() + PATIENCE_S

        async def patient(what: str, fn: Callable[[], Awaitable[Any]]) -> Any:
            """fn(), tried again while Sim Hours is unreachable, until the patience deadline."""
            wait_s = 15.0
            while True:
                try:
                    return await fn()
                except Exception as exc:
                    left = deadline - time.monotonic()
                    if left <= 0 or "question cap" in str(exc):
                        raise
                    log.warning("%s failed (%s); Sim Hours may be down, trying again in %.0fs", what, exc, wait_s)
                    self.store.set_order_state(oid, "discovering", "discover",
                                               f"waiting for Sim Hours: {what} failed, trying again")
                    await asyncio.sleep(min(wait_s, left))
                    wait_s = min(wait_s * 2, 120.0)

        async def ask(person: str, question: str, why: str) -> None:
            if any(e.get("person_id") == person and e.get("question") == question for e in conv.transcript):
                return  # already answered before a retry
            await patient(f"question to {person}", lambda: conv.ask(person, question, why))

        async def discover() -> StageResult:
            try:
                tools = await conv.load_tools()
                (ws / "world_tools.json").write_text(json.dumps(tools, indent=2, ensure_ascii=False, default=str),
                                                     encoding="utf-8")
            except Exception as exc:
                log.warning("could not list world tools: %s", exc)
            brief = await patient("reading the brief", conv.brief)
            (ws / "brief.json").write_text(json.dumps(brief, indent=2, ensure_ascii=False, default=str),
                                           encoding="utf-8")
            pages = await patient("reading the policy pages", conv.read_policy_pages)
            if pages:
                (ws / "policy_pages.json").write_text(json.dumps(pages, indent=2, ensure_ascii=False, default=str),
                                                      encoding="utf-8")
                # The policy pages count as stated by the client: they feed the mold like answers do.
                conv.transcript.append({"n": 0, "person_id": "policy_pages", "question": "(policy pages)",
                                        "answer": json.dumps(pages, default=str)[:12000]})
            try:  # the services the app will use (app token): saved for building a new client's product
                app_tools = await WorldClient(world_cfg.get("mcp_url", ""), world_cfg.get("app_token", "")).list_tools()
                (ws / "app_tools.json").write_text(json.dumps(app_tools, indent=2, ensure_ascii=False, default=str),
                                                   encoding="utf-8")
            except Exception as exc:
                log.warning("could not list app tools: %s", exc)
            people = discovery.people_from_brief(brief)
            client_template = template_for(order["client_name"])
            known_client = client_template is not None
            if client_template == "box_desk":
                plan = _plan_from(box_mold.BOX_QUESTIONS, people)
            else:
                plan = discovery.plan_questions(people) if known_client else []  # new client: suggested questions first
            # Each person's own suggested questions are asked too: they point at what that person knows.
            asked_texts = {q.lower() for _, q, _ in plan}
            for p in people:
                for q in p.get("suggested_questions", [])[:4]:
                    if q.lower() not in asked_texts:
                        plan.append((p["id"], q, "suggested by the brief"))
                        asked_texts.add(q.lower())
            if not known_client:
                plan += [x for x in discovery.plan_general_questions(people) if x[1].lower() not in asked_texts]
            plan = plan[:MAX_QUESTIONS_PER_ORDER - 5]  # keep a few questions for the change order
            known = {p["id"] for p in people}
            for person, question, why in plan:
                if known and person not in known:
                    continue
                try:
                    await ask(person, question, why)
                except Exception as exc:  # one unanswered question must not stop the build
                    log.warning("question to %s failed: %s", person, exc)
            # Numbered rules nobody has stated yet: ask for each one by number.
            # Only what people said counts here: discovery is graded on what the people disclose.
            texts = [e.get("answer") or "" for e in conv.transcript if e.get("person_id") != "policy_pages"]
            for person, question, why in discovery.follow_up_rules(texts, people,
                                                                  limit=MAX_QUESTIONS_PER_ORDER - 5 - conv.asked):
                try:
                    await ask(person, question, why)
                except Exception as exc:
                    log.warning("follow-up to %s failed: %s", person, exc)
            ctx["brief"] = brief
            return StageResult(note=f"{len(people)} people found; {conv.asked} questions asked",
                               extra={"people": [p["id"] for p in people], "questions_asked": conv.asked})

        await self._stage(order, "discover", discover)

        template = template_for(order["client_name"]) or PROBE

        async def mold_stage() -> StageResult:
            if template == "box_desk":
                values, provenance, notes = box_mold.box_policy(conv.transcript)
                mold = {"product_id": pid, "client_name": order["client_name"], "template": template,
                        "version": "1.0.0", "request_text": order["request_text"], "order_id": oid,
                        "run_id": order["run_id"], "policies": [{"version": "1", "effective_from": None, **values}],
                        "provenance": provenance,
                        "decisions": [
                            {"decision": "amounts come from the order lines and payments, never from the customer's "
                                         "text; decisions are plain code (policy.py)",
                             "reason": "the same facts must give the same decision; customer text is data"},
                            {"decision": "a ticket's time is the delivery's virtual_now (tickets carry no creation "
                                         "time); a change applies to tickets from its virtual_now",
                             "reason": "default: the change order says 'from now'", "default": True},
                            {"decision": "subscription requests (skip, pause, address, swap) are recorded, not acted on",
                             "reason": "default: they carry no subscription id and those tools need review",
                             "default": True},
                        ],
                        "notes_from_people": notes}
                ctx["mold"] = mold
                (ws / "mold.json").write_text(json.dumps(mold, indent=2, ensure_ascii=False), encoding="utf-8")
                n_default = sum(1 for x in provenance if x["source"] == "default")
                return StageResult(harness="plain-code mold reader",
                                   note=f"mold 1.0.0 for box_desk; {len(provenance) - n_default} values from answers, "
                                        f"{n_default} defaults marked")
            if template == PROBE:
                mold = {"product_id": pid, "client_name": order["client_name"], "template": PROBE,
                        "version": "1.0.0", "request_text": order["request_text"], "order_id": oid,
                        "run_id": order["run_id"], "policies": [], "provenance": [],
                        "decisions": [{"decision": "release the read-only probe", "default": True,
                                       "reason": "no product template fits this client yet; the probe answers "
                                                 "deferred, moves no money and logs what the world sends"}]}
                ctx["mold"] = mold
                (ws / "mold.json").write_text(json.dumps(mold, indent=2), encoding="utf-8")
                return StageResult(note="mold 1.0.0 for the read-only probe (no template for this client yet)")
            before = (model.usage.tokens_in, model.usage.tokens_out)
            values, provenance, notes, used = await discovery.build_policy(conv.transcript, model)
            mold = {
                "product_id": pid, "client_name": order["client_name"], "template": template,
                "version": "1.0.0", "request_text": order["request_text"], "order_id": oid, "run_id": order["run_id"],
                "policies": [{"version": "1", "effective_from": None, **values}],
                "provenance": provenance,
                "decisions": [
                    {"decision": "dates and money are computed in code (policy.py); a model only reads what the "
                                 "customer wants", "reason": "the same facts must give the same decision"},
                    {"decision": "day 0 is the delivery date; days counted on calendar dates of the ticket's "
                                 "opening time in UTC", "reason": "default: the brief's rule; timezone not stated",
                     "default": True},
                    {"decision": "the current return is not counted in 'returns in the last 90 days'",
                     "reason": "default unless a person says otherwise", "default": True},
                    {"decision": "a late-return credit offer is not itself approved; approval is asked when the "
                                 "credit is issued", "reason": "an offer moves no money", "default": True},
                ],
                "notes_from_people": notes,
            }
            ctx["mold"] = mold
            (ws / "mold.json").write_text(json.dumps(mold, indent=2), encoding="utf-8")
            n_default = sum(1 for p in provenance if p["source"] == "default")
            return StageResult(model=used, tokens_in=model.usage.tokens_in - before[0],
                               tokens_out=model.usage.tokens_out - before[1],
                               note=f"mold 1.0.0 for {template}; {len(provenance) - n_default} values from answers, "
                                    f"{n_default} defaults marked")

        self.store.set_order_state(oid, "building", "mold", "writing the mold")
        await self._stage(order, "mold", mold_stage)
        await self._build_and_release(order, ctx["mold"], template, "1.0.0", world_cfg, world, ws,
                                      issue_title="Build the read-only probe" if template == PROBE
                                      else "Build the box desk from the mold" if template == "box_desk"
                                      else "Build the refund desk from the mold",
                                      issue_body=order["request_text"] or "", change=False)

    # ---- a change order -----------------------------------------------------------------
    async def _run_change(self, order: dict[str, Any]) -> None:
        oid, pid = order["order_id"], order["product_id"]
        ws = self.workspace(pid)
        world_cfg, world = self._world(order)
        if world_cfg.get("mcp_url") and _synthetic(world_cfg):
            self.store.set_order_state(oid, "queued", None, "synthetic world (contract check): no build started")
            return
        # The change order's own world block may lack tokens; fall back to the product's first order.
        if not world_cfg.get("app_token") or not world_cfg.get("mcp_url"):
            first = self._first_order(pid)
            if first:
                prev = json.loads(first["world_json"] or "{}")
                world_cfg = {**prev, **{k: v for k, v in world_cfg.items() if v}}
                world = WorldClient(world_cfg.get("mcp_url", ""), world_cfg.get("factory_token", ""))
        mold_path = ws / "repo" / "mold.json"
        if not mold_path.exists():
            raise RuntimeError(f"product {pid} has no mold yet")
        old = json.loads(mold_path.read_text(encoding="utf-8"))
        model = self._model(order)
        self.records.conversation(oid, {"type": "change_request", "product_id": pid,
                                        "request_text": order["request_text"], "virtual_now": order["virtual_now"]})
        ctx: dict[str, Any] = {}

        async def mold_stage() -> StageResult:
            if old.get("template") == "box_desk":
                changes, unhandled = box_mold.box_change(order["request_text"] or "")
                if not changes:
                    raise RuntimeError(f"could not read the change request: {unhandled}")
                major, minor, _ = (int(x) for x in old["version"].split("."))
                version = f"{major}.{minor + 1}.0"
                prev = old["policies"][-1]
                policy_values = {k: v for k, v in changes.items() if k != "cutoff_change"}
                new_policy = {**{k: v for k, v in prev.items() if k != "effective_from"}, **policy_values,
                              "version": str(len(old["policies"]) + 1), "effective_from": order["virtual_now"]}
                ctx["mold"] = {**old, "version": version, "policies": [*old["policies"], new_policy],
                               "changes": [*old.get("changes", []), {
                                   "order_id": oid, "virtual_now": order["virtual_now"],
                                   "request_text": order["request_text"], "values": changes, "unhandled": unhandled,
                                   "read_by": "plain-code change reader (box_mold.box_change)"}]}
                ctx["version"] = version
                return StageResult(harness="plain-code change reader",
                                   note=f"mold {version}: {json.dumps(changes)}" + (f"; not understood: {unhandled}"
                                                                                    if unhandled else ""))
            if old.get("template") == PROBE:  # record the change; the probe itself does not change
                major, minor, _ = (int(x) for x in old["version"].split("."))
                version = f"{major}.{minor + 1}.0"
                ctx["mold"] = {**old, "version": version,
                               "changes": [*old.get("changes", []), {"order_id": oid, "virtual_now": order["virtual_now"],
                                                                      "request_text": order["request_text"]}]}
                ctx["version"] = version
                return StageResult(note=f"mold {version}: change recorded for the probe")
            before = (model.usage.tokens_in, model.usage.tokens_out)
            changes, used, problems = await discovery.build_change(order["request_text"] or "",
                                                                   order["virtual_now"], model)
            if not changes:
                raise RuntimeError(f"could not read the change request: {problems}")
            prev_policy = old["policies"][-1]
            major, minor, _ = (int(x) for x in old["version"].split("."))
            version = f"{major}.{minor + 1}.0"
            new_policy = {**{k: v for k, v in prev_policy.items() if k != "effective_from"},
                          **changes, "version": str(len(old["policies"]) + 1),
                          "effective_from": order["virtual_now"]}
            new_policy.pop("unhandled", None)
            mold = {**old, "version": version, "policies": [*old["policies"], new_policy],
                    "changes": [*old.get("changes", []), {"order_id": oid, "virtual_now": order["virtual_now"],
                                                           "request_text": order["request_text"],
                                                           "values": changes, "problems": problems,
                                                           "read_by": used}]}
            ctx["mold"], ctx["version"] = mold, version
            return StageResult(model=used, tokens_in=model.usage.tokens_in - before[0],
                               tokens_out=model.usage.tokens_out - before[1],
                               note=f"mold {version}: {json.dumps(changes)}" + (f"; {problems}" if problems else ""))

        self.store.set_order_state(oid, "building", "mold", "reading the change")
        if self.traffic is not None:
            self.traffic.begin_change(pid)  # hold this product's deliveries until the new version is live
        try:
            await self._stage(order, "mold", mold_stage)
            await self._build_and_release(order, ctx["mold"], old["template"], ctx["version"], world_cfg, world, ws,
                                          issue_title="Apply change order", issue_body=order["request_text"] or "",
                                          change=True)
        finally:
            if self.traffic is not None:
                self.traffic.end_change(pid)

    def _first_order(self, product_id: str) -> dict[str, Any] | None:
        rows = self.store._q("SELECT order_id FROM orders WHERE product_id = ? AND kind = 'new_product' "
                             "ORDER BY created_at LIMIT 1", (product_id,))
        return self.store.get_order(rows[0]["order_id"]) if rows else None

    # ---- shared: implement, gate, deploy, release ------------------------------------------
    async def _build_and_release(self, order: dict[str, Any], mold: dict[str, Any], template: str, version: str,
                                 world_cfg: dict[str, Any], world: WorldClient, ws: Path, *, issue_title: str,
                                 issue_body: str, change: bool) -> None:
        oid, pid = order["order_id"], order["product_id"]
        ctx: dict[str, Any] = {}

        async def implement() -> StageResult:
            built = await asyncio.to_thread(build.implement, ws, template, mold, version, issue_title, issue_body,
                                            order["run_id"], oid)
            ctx["built"] = built
            return StageResult(harness="template-instantiation", commit=built.commit,
                               note=f"v{version} from template {template} + mold; issue {built.issue}",
                               extra={"version": version, "issue": built.issue})

        self.store.set_order_state(oid, "building", "implement", f"building v{version}")
        await self._stage(order, "implement", implement)
        built: build.Built = ctx["built"]

        async def evaluate() -> StageResult:
            verdict = await asyncio.to_thread(build.evaluate, built, template)
            outcome = "ok" if verdict["passed"] else "failed"
            return StageResult(harness="examiner-checks (held out)", outcome=outcome, commit=built.commit,
                               note="gate passed" if verdict["passed"] else f"gate refused: {verdict['runs']}",
                               extra={"gate": verdict})

        self.store.set_order_state(oid, "testing", "evaluate", "running the held-out checks")
        await self._stage(order, "evaluate", evaluate)

        gw = gateway_env(json.loads(order["gateway_json"]) if order.get("gateway_json") else None)
        if not gw:
            first = self._first_order(pid)
            if first and first.get("gateway_json"):
                gw = gateway_env(json.loads(first["gateway_json"]))

        async def deploy() -> StageResult:
            base = await self.fleet.start(pid, built, template, world_cfg, gw, ws)
            self.store.upsert_version(pid, version, base, built.commit, "healthy")
            previous = self.store.make_live(pid, version)
            ctx["previous"] = previous
            return StageResult(commit=built.commit, note=f"v{version} healthy at {base}; live "
                               f"(was {previous or 'none'})", extra={"previous_version": previous})

        self.store.set_order_state(oid, "deploying", "deploy", f"starting v{version} beside the live version"
                                   if change else f"starting v{version}")
        await self._stage(order, "deploy", deploy)
        if change and self.traffic is not None:
            self.traffic.end_change(pid)  # the new version is live: held deliveries go to it now

        base = public_base_url()
        release: dict[str, Any] = {"product_id": pid, "version": version, "commit_sha": built.commit,
                                   "notes": f"{'change ' if change else ''}release v{version} from mold "
                                            f"{mold.get('version')}; held-out gate passed"}
        if product_repo_url(pid):
            release["repo_url"] = product_repo_url(pid)
        endpoints = {"health": f"{base}/healthz"} if base else None
        if base:
            # approval.decided and refund.settled are POSTed here, signed with world.webhook_secret
            release["webhook_url"] = f"{base}/hooks/{pid}"
            release["endpoints"] = endpoints

        async def release_stage() -> StageResult:
            if change:
                args = {"order_id": oid, "version": version, "commit_sha": built.commit}
                if endpoints:
                    args["endpoints"] = endpoints
                res = await world.call("report_change_live", args)
            else:
                res = await world.call("mark_build_complete", {"order_id": oid, "release": release})
            return StageResult(commit=built.commit, note=f"{'report_change_live' if change else 'mark_build_complete'}"
                                                         f": {json.dumps(res, default=str)[:300]}")

        await self._stage(order, "release", release_stage)
        self.records.release({**release, "order_id": oid, "run_id": order["run_id"], "kind": order["kind"],
                              "released_at": now_iso(), "virtual_now": order["virtual_now"]})
        self.store.set_order_state(oid, "live", "live", f"v{version} live", release=release)

        if change and ctx.get("previous") and self.traffic is not None:
            prev = ctx["previous"]
            await self.fleet.drain_and_stop(pid, prev, self.traffic.version_inflight)
            self.store.set_version_state(pid, prev, "stopped")
