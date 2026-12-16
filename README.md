# Delivery harness

A delivery harness for the TRP2 Week 2 brief (`docs/brief/`). It serves a Factory contract v1 front
door (`describe`, `submit_order`, `order_status`, `deliver`) over MCP, checks that every call
comes from Sim Hours, runs each order through a stage loop, and passes live traffic to the
product's live version.

Status: front door, signature checking, idempotent orders and deliveries, version routing and
records are in place. The refund desk product, the build stages and the change-over are next.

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

| Folder | One line per |
|---|---|
| `ledger/<product_id>.jsonl` | stage run: product, stage, harness, model, tokens, cost, time, outcome, commit |
| `conversations/<order_id>.jsonl` | brief read, question asked and answer |
| `deliveries/<run_id>.jsonl` | delivery served: request id, version, status, time, latency, repeat |
| `releases/releases.jsonl` | release: product, version, commit, time, run |
| `orders/orders.jsonl` | order received (tokens removed) |

Tokens and keys never enter these files (`harness/records.py: redact`). Runtime state with tokens
lives in `var/` and raw call logs in `logs/`; both are gitignored.

## Code map

| File | What it does |
|---|---|
| `harness/app.py` | HTTP app; `SignatureGate` checks Bearer + HMAC before the MCP server sees a call |
| `harness/security.py` | the signature check |
| `harness/frontdoor.py` | the four contract tools |
| `harness/traffic.py` | the traffic channel: request_id dedupe, routing to the live version, deadline guard |
| `harness/orders.py` | orders and the stage loop; every stage run goes to the ledger |
| `harness/world.py` | client for the world's MCP tools, with retries on 503 |
| `harness/store.py` | SQLite state: orders, deliveries, versions |
| `harness/records.py` | the append-only records above |

## Credits

Built on the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) (MIT),
Starlette, uvicorn, httpx and pydantic. Everything under `harness/`, `tests/` and `scripts/` is
written for this project (by Claude Code, directed and checked by the author).
