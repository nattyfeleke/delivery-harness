# Delivery harness

A delivery harness for the TRP2 Week 2 brief (`docs/brief/`). It serves a Factory contract v1 front
door (`describe`, `submit_order`, `order_status`, `deliver`) over MCP, checks that every call
comes from Sim Hours, runs each order through a stage loop, and passes live traffic to the
product's live version.

Results: Halden Trail best run **99**, Larkspur Pantry best run **98**. The figures and their files are in `RESULTS.md`.

| Document | What it holds |
|---|---|
| `DESIGN.md` | how the harness works: stages, molds, build, checks and gate, deployment, traffic, change-over, routing |
| `RELEASES.md` | every release, with its commit, issue, gate result and mold (generated from the records) |
| `RESULTS.md` | scores per run; cost and time per stage, per change and per delivery; routing changes with reason and effect |
| `CLAIMS.md` | each claim with its evidence, the gaps, and a note to the client |
| `checks/EXAMINER.md` | the examiner: who writes the checks, the access boundary, the gate's configuration, every rule with its check |
| `results/verify-records.md` | every release checked against its product repository, issue and ledger |
| `results/mold-trace.md` | every mold value traced to its conversation line, default reason or change order |
| `results/planted-bugs.md` | which planted bugs the checks catch |
| `docs/runs/` | one note per run: what happened, why, and what was changed |

## Start it

You need [uv](https://docs.astral.sh/uv/) (it installs the right Python by itself).

```bash
uv sync                      # once: install dependencies
uv run python -m harness     # serves http://127.0.0.1:8787/mcp  (health: /healthz)
uv run pytest                # tests
uv run python scripts/selfcheck.py   # call the running server the way Sim Hours does
```

Settings come from `.env` (see `.env.example`). `SIMHOURS_SECRET` is the registration secret.

## Records (built from real runs, never by hand)

| Folder | One line or file per |
|---|---|
| `ledger/<product_id>.jsonl` | stage run: product, stage, routing (harness, model), tokens, cost, time, outcome, commit |
| `conversations/<order_id>~<run>.jsonl` | brief read, policy pages, question asked and answer |
| `deliveries/<run_id>.jsonl` | delivery served: request id, version, status, time, latency, repeat |
| `releases/releases.jsonl` | release: product, version, commit, time, run |
| `orders/orders.jsonl` | order received (tokens removed) |
| `molds/<product_id>/<version>.json` | the mold of each released version |
| `products/<product_id>/` | the product repository (git bundle: `git clone <bundle>`), its issues and commit log |
| `results/debriefs/<run_id>.json` | Sim Hours' grade for a run |

The server writes these to its Docker volume. They are copied here with
`uv run python scripts/collect_records.py <unpacked archive>`, then
`uv run python scripts/make_reports.py` rewrites `RELEASES.md` and the tables in `RESULTS.md`.
Tokens and keys never enter these files (`harness/records.py: redact`, `scripts/collect_records.py: check_clean`).
Runtime state with tokens lives in `var/` and raw call logs in `logs/`; both are gitignored.

## Code map

| File | What it does |
|---|---|
| `harness/app.py` | HTTP app; `SignatureGate` checks Bearer + HMAC before the MCP server sees a call; `/hooks/<product_id>` |
| `harness/security.py` | the signature check |
| `harness/frontdoor.py` | the four contract tools |
| `harness/orders.py` | orders and the stage loop; every stage run goes to the ledger; discovery and the mold stage |
| `harness/box_mold.py` | Larkspur: questions by role, the plain-code mold reader, the change reader |
| `harness/discovery.py`, `harness/models.py` | Halden: questions and the model-routed mold stage (gateway, then Gemini free tier, then Mistral) |
| `harness/build.py` | implement (product repo, issue, bot commit), evaluate (the gate), deploy and drain (`Fleet`) |
| `harness/traffic.py` | the traffic channel: request_id dedupe, routing to the live version, guard, retries, change-over hold |
| `harness/world.py` | client for the world's MCP tools, with retries on transient errors |
| `harness/store.py`, `harness/records.py` | SQLite state; the append-only records |
| `templates/box_desk/`, `templates/refund_desk/`, `templates/probe/` | product templates (no checks inside) |
| `checks/<template>/` | the held-out checks the gate runs |
| `scripts/verify_records.py`, `scripts/trace_molds.py`, `scripts/plant_bugs.py` | check the records against each other; trace molds to conversations; plant bugs and see which checks catch them |
| `scripts/rehearse_larkspur.py`, `scripts/fake_larkspur.py` | a full local Larkspur run against a fake world (`FAKE_OUTAGE_S=N` for an outage) |

## Credits

Built on the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) (MIT),
Starlette, uvicorn, httpx and pydantic. Everything under `harness/`, `tests/` and `scripts/` is
written for this project (by Claude Code, directed and checked by the author).
