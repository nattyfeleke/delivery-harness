# Design

The harness takes an order from Sim Hours and turns it into a running product. It asks the client's people what they need, writes a mold, builds the product from a template, checks it with held-out checks, deploys it, and passes the acceptance shift's traffic to the live version. It runs as one Python process (`python -m harness`) on a VPS, behind nginx: `https://harness.natnaelfeleke.dev/mcp`.

## 1. Front door: Factory contract v1
- **Signature check:** `harness/app.py` holds `SignatureGate`. It checks the Bearer token and the Standard Webhooks HMAC on every call before the MCP server sees it (`harness/security.py`).
- **The four tools** (`harness/frontdoor.py`):
  - `describe`;
  - `submit_order`: it is idempotent on `order_id` and starts the stage loop in the background;
  - `order_status`;
  - `deliver`.
- **World webhooks:** `approval.decided` and `refund.settled` arrive at `/hooks/<product_id>`. They are verified with the run's webhook secret, and are idempotent on `webhook-id`. They then go to the product through the traffic channel.

## 2. The stage loop: `harness/orders.py`
- **A new product:** `discover → mold → implement → evaluate → deploy → release`.
- **A change order:** `mold → implement → evaluate → deploy → release`.
- **Recording:** each stage run is one line in `ledger/<product_id>.jsonl`. The line holds the stage, its routing (`harness`, `model`), tokens, cost, start time, duration, outcome and commit (`OrderRunner._stage`).
- **Templates:** each order gets one, chosen by client name in `TEMPLATE_FOR`:
  - `refund_desk` for Halden Trail (Wednesday);
  - `box_desk` for Larkspur Pantry (Friday);
  - `probe` for any client with no template yet. It is read-only: it looks things up, moves no money, and answers `deferred`.

### What decides the next stage, and where the ledger shows it
- **The order of stages is fixed** in `_run_new` and `_run_change`. Each stage goes through `OrderRunner._stage`, which writes its ledger line and then **raises if the stage failed**. The next stage runs only if the one before succeeded. A failed stage is the last line for that order.
- **The routing choice is made once per order,** by `template_for(client_name)`. It decides what each later stage does:

| Template chosen | mold stage | implement | evaluate (checks) | Ledger shows |
|---|---|---|---|---|
| `box_desk` (Larkspur from Run B) | `box_mold.box_policy`, plain code | copies `templates/box_desk` | `checks/box_desk` | mold `harness: "plain-code mold reader"`, `model: null`, 0 tokens |
| `refund_desk` (Halden) | a model reads the answers (Gemini free tier; keyword fallback) | copies `templates/refund_desk` | `checks/refund_desk` | mold `model: "gemini:gemini-3.5-flash-lite"`, with tokens |
| `probe` (no template yet) | a fixed mold: release the probe | copies `templates/probe` | `checks/probe` | mold `harness: "delivery-harness"`; implement note "from template probe" |

- **Two runs, from their ledger lines:**
  - **Larkspur Run A (`01a28870`, `ledger/larkspur-pantry-e8d25d.jsonl`):** Larkspur had no template yet, so `template_for` gave none and the order took the probe. The ledger runs discover → mold (fixed probe mold) → implement ("v1.0.0 from template probe + mold; issue #1", commit `9ce18f9`) → evaluate (4 probe checks, twice) → deploy → release.
  - **Larkspur Run F (`01a28f8a`, `ledger/larkspur-pantry-a33a00.jsonl`):** `template_for("Larkspur Pantry")` gave `box_desk`. The ledger runs discover (38 questions) → mold ("plain-code mold reader", 0 tokens) → implement (commit `6fc7349`, issue #1) → evaluate (26 box desk checks, twice) → deploy → release. The change order then ran mold ("plain-code change reader") → implement (`65c0a64`, issue #2) → evaluate → deploy → release.
- **Where it stops holding:**
  - The choice is by client name. A new client gets the probe until a template is written for it.
  - A failed stage stops the order: there is no automatic retry of a later stage. Discovery is the exception: it waits out a Sim Hours outage for up to 55 minutes before it fails.

### Discovery
- **What it does:** reads the brief (`view`) and the policy pages, then asks the people questions (the cap is 60 per order).
- **Box desk questions:** `harness/box_mold.py: BOX_QUESTIONS`, matched to each person by role.
- **Refund desk questions:** `harness/discovery.py`.
- **Where answers go:** every question and answer goes to `conversations/<order_id>~<run>.jsonl` (`Conversation`).
- **Outage handling:** discovery waits out a Sim Hours outage, retrying until `PATIENCE_S`, 55 minutes after the order. It fetches the world's tool names before using them (`Conversation._ensure_tools`). Both came from Larkspur Run D.

### The mold
The mold is `mold.json` in the product repository, one per version. Copies are in `molds/<product_id>/<version>.json`.
- **Contents:** the policy values, the provenance of each value, and the decisions.
- **Provenance:** a value is either `source: "answer"`, with the person, question and quote, or `source: "default"`, with the reason it was chosen. A change order's values are kept under `changes`, with its text. `scripts/trace_molds.py` finds every quote in the conversation log and writes `results/mold-trace.md`.
- **Where it stops holding:** a rule nobody states can't be quoted, so it becomes a default. Larkspur's 7th requirement was never disclosed, and no mold names it.
- **Box desk:** `box_mold.box_policy` reads the answers with plain code (regular expressions over short, fixed sentences), and `box_mold.box_change` reads the change order. A change adds a new policy with `effective_from` set to the change order's virtual time. Tickets dated before it keep the old rules, even when version 1.1.0 serves them.
- **Refund desk:** the mold stage uses a model (§6), with a keyword reader as the fallback.

## 3. Build and traceability: `harness/build.py: implement`
- **One repository per product** (`var/workspace/<product_id>/repo`), created by the harness. The bundles are attached under `products/`.
- **Each version:**
  - copies the template;
  - writes `mold.json`;
  - opens an issue as `issues/NNN.md`, which names the run and the order;
  - commits as **`delivery-harness[bot]`** (`BOT_NAME`, `BOT_EMAIL`), with a message that names the issue, the run and the order;
  - tags the commit `v<version>`.
- **Tracing a commit**, for example Run F's change release `65c0a64`:
  - `RELEASES.md`: Larkspur F, `larkspur-pantry-a33a00`, 1.1.0, commit `65c0a64`, issue #2;
  - `products/larkspur-pantry-a33a00/commits.txt`: author `delivery-harness[bot]`, message "Apply change order (v1.1.0)", `Issue: #2`, `Run: 01a28f8a-…`, `Order: larkspur-change-1`;
  - `products/larkspur-pantry-a33a00/issues/002.md`: the change order's text, with the same run and order;
  - `ledger/larkspur-pantry-a33a00.jsonl`: the implement, evaluate (gate passed, 2 runs of 26), deploy and release lines, all naming commit `65c0a64` and run `01a28f8a-…`;
  - `scripts/verify_records.py` checks this chain for all 16 releases and writes `results/verify-records.md`.
- **Templates and checks stay apart:** the template carries no checks. Checks never enter a product repository.

## 4. Checks and the gate: `harness/build.py: evaluate`
The full examiner's file is `checks/EXAMINER.md`: who writes the checks and from what, the access boundary, the gate's configuration, every mold rule with its check, and the planted-bug record.

- **Where the checks live:** `checks/<template>/`, apart from `templates/`. They are never copied into a product repository.
  - `checks/box_desk/test_box_desk.py`: 35 checks against a fake world (`checks/box_desk/fakeworld.py`). The runs were gated on the first 26; 9 were added on 2026-12-20.
  - `checks/refund_desk/`: 69 checks.
  - `checks/probe/`: 4 checks.
- **The builders can't see them:**
  - the builder, `implement`, opens nothing under `checks/`. `tests/test_builders_never_see_checks.py` watches every file it opens or lists with Python audit hooks, and fails if one is under `checks/`;
  - no template imports or names the checks (same test);
  - the model sees only conversation or ticket text;
  - each product repository is checked to hold no checks (`results/verify-records.md`).
- **The examiner's configuration:**
  - pytest runs on the candidate's code and mold (`MOLD_PATH`, `PYTHONPATH` set to the candidate repository);
  - it runs **twice, side by side**, each in its own process and temporary folder (`--basetemp`), because money-moving checks are run more than once;
  - model keys are removed from the environment, so rules are tested as code.
- **The gate:** a version is released only if every run passes. The result is in the ledger's `evaluate` line (`gate.passed`, and per run `passed` with pytest's summary), and in `RELEASES.md`.
- **Planted bugs:** `scripts/plant_bugs.py` plants 17 known bugs in a copy of the box desk. The checks catch 15 (`results/planted-bugs.md`). The 2 that pass each break one of two layers guarding the same rule, so the rule still holds; broken together they are caught. The first record (`results/planted-bugs-1-before.md`) caught 12 of 16, and 4 checks were written for the bugs it missed.

**What the checks miss:**
- **They test the rules in the mold, not whether the mold is right.** A rule nobody disclosed (1 of 7 on Larkspur) is not checked.
- **They can't catch new wording.** The fake world's tickets use the wordings seen in real runs, so a new phrasing can still be misread.
- **A Sim Hours outage is tested elsewhere:** in `tests/test_traffic_retry.py` and in the rehearsal with `FAKE_OUTAGE_S`, not by the gate.

## 5. Deployment, traffic and the change-over
- **Deploy** (`build.py: Fleet.start`):
  - starts the version as its own process, from a frozen copy (`versions/<version>`), on a free port;
  - waits until `/healthz` answers;
  - switches the product's live version in SQLite (`harness/store.py`).
- **The old version:**
  - it drains (`Fleet.drain_and_stop` waits until its in-flight count is 0, then 5 s more) and is stopped;
  - if a live version's process ever exits, `Fleet.revive` restarts it with the same code and data.
- **The traffic channel** (`harness/traffic.py`):
  - **Dedupe:** a `request_id` seen before gets its first answer from SQLite, and nothing runs again. A repeat that arrives while the first is still being worked on waits for that same work.
  - **Attribution:** each delivery is attributed to the version that served it (`served_by_version`). It is logged in `deliveries/<run_id>.jsonl`.
  - **Guard:** work still running after 50 s is answered `deferred` and finishes in the background. A delivery whose every attempt fails (e.g. Sim Hours answering 502 or 504) is also answered `deferred` and retried in the background for about 10 minutes. A re-sent `deferred` request gets the finished result.
- **The change-over:**
  - While a change order is being built, `Traffic.begin_change` holds that product's new deliveries for up to 35 s (`HOLD_S`).
  - When the new version is live (`end_change`), held deliveries go to it. So a request that arrives just after the change follows the new rule.
  - A delivery that was already running on the old version finishes there, because the old version is drained before it stops.
  - In the product, rules are chosen by the ticket's virtual time (`effective_from`), so the version that serves a ticket does not decide which rule it gets.
  - **Tested** in `tests/test_changeover.py`: a delivery arriving during the build waits and is served by the new version; one already running on the old version finishes there; 30 deliveries across a switch are all served and each is attributed to the version that served it.
  - **Where it stops holding:** the hold is at most 35 s (`HOLD_S`), and a change still building after 180 s (`CHANGE_MAX_S`) stops holding traffic. A held delivery then goes to the old version, which only has the old rules. The deliver deadline is 60 s, so 35 s leaves time to serve it. In the runs, every change went live within 16.1 s, so no held delivery reached the old version (`RESULTS.md`, "Live after").
- **The product** (`templates/box_desk/box_desk/service.py`) keeps its own idempotency:
  - a lock per order;
  - a record of each ticket's decision;
  - an idempotency key on every side effect: `<ticket>:refund`, `<ticket>:approval`, `<ticket>:reply:main`, `packing:<week>`;
  - claims on approval events, so a decision delivered twice is acted on once.

## 6. Routing and cost
Each stage is routed to plain code or to a model, and the ledger records the choice (`harness`, `model`, tokens, cost).

| Stage | Halden (refund desk) | Larkspur (box desk) |
|---|---|---|
| discover | plain code (questions by role) | plain code (questions by role) |
| mold | **model**: the Sim Hours gateway if the order offers one, otherwise Gemini `gemini-3.5-flash-lite` (free tier), then `gemini-3.1-flash-lite`, then Mistral free; keyword reader as the fallback (`harness/models.py`) | **plain code**: `box_mold.box_policy`, `box_change` |
| implement | template instantiation | template instantiation |
| evaluate | held-out checks, no model | held-out checks, no model |
| deploy, release | plain code | plain code |

Why Larkspur's mold is plain code:
- **The answers are fixed sentences.** A person repeats the same sentence whatever is asked (see `conversations/`), and each rule has a clear shape: "€300.00 or more", "#accounts", "only with a photo".
- **A regular expression reads them exactly,** with zero tokens and in milliseconds. It is also testable: the mold was re-derived from Run E's real answers with unchanged values.
- **What the ledger shows it gained** is in `RESULTS.md`.

## 7. Records
| Folder | One line per | Written by |
|---|---|---|
| `ledger/<product_id>.jsonl` | stage run | `Records.stage` |
| `conversations/<order_id>~<run>.jsonl` | brief, policy pages, question and answer | `Conversation` |
| `deliveries/<run_id>.jsonl` | delivery served | `Traffic._log` |
| `releases/releases.jsonl` | release | `OrderRunner` |
| `orders/orders.jsonl` | order received, tokens removed | `frontdoor` |
| `molds/`, `products/` | mold per version; product repository bundle, issues, commits | `scripts/collect_records.py` |
| `results/debriefs/` | Sim Hours' grade for a run | `scripts/save_debrief.py` |
| `results/verify-records.md` | release checked against its repository, issue and ledger | `scripts/verify_records.py` |
| `results/mold-trace.md` | mold value traced to its conversation line, default reason or change order | `scripts/trace_molds.py` |
| `results/planted-bugs.md` | planted bug, and whether the checks caught it | `scripts/plant_bugs.py` |
| `results/product-logs/<product_id>/` | product log per version (Halden runs 3 and 4: model calls) | copied from the server |

- **Secrets:** tokens and secrets are removed before writing (`harness/records.py: redact`). `collect_records.py` refuses to copy anything that looks like a token.
- **Where the records come from:** the server writes them to its Docker volume, and they are copied here with `scripts/collect_records.py`.
