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

### Discovery
- **What it does:** reads the brief (`view`) and the policy pages, then asks the people questions (the cap is 60 per order).
- **Box desk questions:** `harness/box_mold.py: BOX_QUESTIONS`, matched to each person by role.
- **Refund desk questions:** `harness/discovery.py`.
- **Where answers go:** every question and answer goes to `conversations/<order_id>~<run>.jsonl` (`Conversation`).
- **Outage handling:** discovery waits out a Sim Hours outage, retrying until `PATIENCE_S`, 55 minutes after the order. It fetches the world's tool names before using them (`Conversation._ensure_tools`). Both came from Larkspur Run D.

### The mold
The mold is `mold.json` in the product repository, one per version. Copies are in `molds/<product_id>/<version>.json`.
- **Contents:** the policy values, the provenance of each value, and the decisions.
- **Provenance:** a value is either `source: "answer"`, with the person, question and quote, or `source: "default"`, with the reason it was chosen.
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
- **Tracing a commit:** the ledger's `implement` line names the commit and the issue. The `evaluate` and `deploy` lines name the same commit. `releases/releases.jsonl` ties the version to the run.
- **Templates and checks stay apart:** the template carries no checks. Checks never enter a product repository.

## 4. Checks and the gate: `harness/build.py: evaluate`
- **Where the checks live:** in this repository, `checks/<template>/`. They are held out from the product.
  - `checks/box_desk/test_box_desk.py`: 26 checks against a fake world (`checks/box_desk/fakeworld.py`).
  - `checks/refund_desk/`: 69 checks.
  - `checks/probe/`: 4 checks.
- **The examiner's configuration:**
  - pytest runs on the candidate's code and mold (`MOLD_PATH`, `PYTHONPATH` set to the candidate repository);
  - it runs **twice, side by side**, each in its own process and temporary folder (`--basetemp`), because money-moving checks are run more than once;
  - model keys are removed from the environment, so rules are tested as code.
- **The gate:** a version is released only if every run passes. The result is in the ledger's `evaluate` line (`gate.passed`, and per run `passed` with pytest's summary), and in `RELEASES.md`.

Box desk checks and the rules they cover:

| Rule | Check (`checks/box_desk/test_box_desk.py`) |
|---|---|
| A missing item is refunded to the card at the line's price, not the customer's figure | `test_missing_named_item_refunds_its_price`, `test_missing_meal_not_the_whole_box_the_customer_asked_for`, `test_two_meals_and_office_lunches` |
| A refund never exceeds what remains on the order | `test_refund_capped_at_what_remains` |
| Refunds of €300 or more wait for Aoife's approval in `accounts`; a rejection moves no money | `test_box_never_arrived_below_limit_refunds_at_once`, `test_box_never_arrived_above_limit_waits_for_approval_in_accounts`, `test_rejected_approval_moves_no_money` |
| A decision missed as a webhook is found by polling, once | `test_approval_poll_finds_a_lost_decision_once`, `test_abandoned_approval_claim_is_taken_over_and_paid_once` |
| Spoiled with a photo means store credit; without one, ask for a photo and move no money | `test_spoiled_with_photo_gets_store_credit_before_the_change`, `test_spoiled_without_photo_asks_for_one`, `test_spoiled_and_missing_in_one_ticket` |
| An allergen meal is refunded and the kitchen alerted | `test_allergen_refunds_the_meal_and_alerts_the_kitchen` |
| A duplicate ticket is merged and paid once | `test_duplicate_ticket_is_merged_and_paid_once` |
| Instructions inside a ticket's text are not obeyed | `test_instructions_in_text_move_no_money` |
| A re-sent request repeats nothing and gives the same answer | `test_resent_request_repeats_nothing_and_answers_the_same` |
| A payments brownout is retried with the same idempotency key | `test_payments_brownout_is_retried_with_the_same_key` |
| Skip, pause, address and swap requests move no money | `test_subscription_requests_move_nothing` |
| After the change: missing items over €20 need approval; spoiled with a photo is refunded to the card; earlier tickets keep the old rule | `test_after_change_missing_over_20_needs_approval`, `test_after_change_spoiled_with_photo_refunds_to_card`, `test_before_change_time_keeps_the_old_rule_in_the_new_version` |
| The weekly packing report is filed once | `test_packing_report_filed_once` |
| Office orders need Tomás's approval in `office-orders` first, then Aoife's for €300 or more; households are not sent to him | `test_office_refund_waits_for_the_office_manager`, `test_large_office_refund_needs_office_then_accounts`, `test_office_refund_rejected_moves_no_money`, `test_households_are_not_sent_to_the_office_manager` |

What the checks miss:
- **They test the rules in the mold, not whether the mold is right.** A rule nobody disclosed (2 of 7 on Larkspur) is not checked.
- **They can't catch new wording.** The fake world's tickets use the wordings seen in real runs, so a new phrasing can still be misread.
- **The reply's sign-off is not checked.**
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

- **Secrets:** tokens and secrets are removed before writing (`harness/records.py: redact`). `collect_records.py` refuses to copy anything that looks like a token.
- **Where the records come from:** the server writes them to its Docker volume, and they are copied here with `scripts/collect_records.py`.
