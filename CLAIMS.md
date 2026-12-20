# Claims

Each claim names the files that back it. Gaps and limits are listed after the claims. Nothing here rests on a file outside this repository, except where it says so.

## Claims

| # | Claim | Evidence |
|---|---|---|
| 1 | Larkspur Pantry's best run (Run F, the marked run, matched by Run G `01a29016-…`) scored **98**: 42 of 42 cases correct, 2 of 2 change checks, 0 unsafe side effects, 312 of 312 exactly once and answered in time, 12 of 12 re-deliveries consistent, discovery 6 of 7 | `results/debriefs/01a28f8a-76ae-71e7-986b-54b09bb8e600.json`; `deliveries/01a28f8a-76ae-71e7-986b-54b09bb8e600.jsonl`; `results/debriefs/01a29016-ef79-7634-966d-226c54849356.json` |
| 2 | Halden Trail's best run scored **99** (41 of 41 cases, discovery 16 of 17) | `results/debriefs/01a27ea3-e611-71c1-bc91-8b3c16110e32.json` |
| 3 | Every question asked and every answer is recorded, per order and run | `conversations/*~<run>.jsonl` |
| 4 | Each mold value records where it came from: a person's answer (person, question, quote), a default with its reason, or the change order. All 16 molds trace to their logged conversations: every quoted answer is found in that person's answer in the log | `molds/<product_id>/<version>.json` (`provenance`, `changes`); `results/mold-trace.md`; `scripts/trace_molds.py`; `harness/box_mold.py` |
| 5 | The harness creates each product's repository and commits every version as `delivery-harness[bot]`, with the issue, run and order in the message, and an issue file per version | `harness/build.py: implement`; `products/<product_id>/commits.txt`, `issues/`, `<product_id>.bundle` |
| 6 | Every stage run is in the ledger, with its routing (harness, model), tokens, cost, time, outcome and commit | `ledger/*.jsonl`; `harness/orders.py: OrderRunner._stage` |
| 7 | No version was released without the held-out gate passing twice | `ledger/*.jsonl` (`stage: evaluate`, `gate`); `RELEASES.md`; `harness/build.py: evaluate`; `results/verify-records.md` (all 16 releases: 2 passing gate runs) |
| 8 | The builder never reads the checks, and no product holds them. The checks live in `checks/`, apart from the templates | `checks/EXAMINER.md`; `tests/test_builders_never_see_checks.py` (audit hooks watch every file `implement` opens; it fails when the build reads a check); `results/verify-records.md` (clones each product repository) |
| 9 | A repeated `request_id` is answered from the record and repeats no side effect | `harness/traffic.py`; `deliveries/*.jsonl` (`repeat: true`); debrief axes `exactly_once`, `consistency` |
| 10 | During a change-over, deliveries are held until the new version is live (at most 35 s), and the old version drains before it stops. A delivery arriving during the switch is served, by the new version if it is live within 35 s and by the old one otherwise, and is attributed to the version that served it | `harness/traffic.py: begin_change, _hold`; `harness/build.py: Fleet.drain_and_stop`; `harness/orders.py: _run_change`; `tests/test_changeover.py` (4 tests, including 30 deliveries across a switch, none dropped) |
| 11 | Larkspur's mold stage is routed to plain code: 0 tokens, median 0.015 s. Halden's is routed to a free-tier model: 4,056 tokens over 3 runs, median 1.886 s | `ledger/`; the routing table in `RESULTS.md` |
| 12 | Releases of Friday's product (Larkspur) are all dated 2026-12-18 09:17 UTC or later | `RELEASES.md`; `releases/releases.jsonl` |
| 13 | Run C's 4 lost cases and Run D's failure came from Sim Hours answering 504, not from a crash of the product or the harness | `results/outages/`; `docs/runs/2026-12-18-larkspur-run-C.md`, `-run-D.md` |
| 14 | No token or secret is in the records | `harness/records.py: redact`; `scripts/collect_records.py: check_clean` (refuses to write a match) |
| 15 | The checks pass: harness tests 35, box desk 35, refund desk 69, probe 4 | `tests/`, `checks/`; run `uv run pytest tests` and `PYTHONPATH="templates/<t>;." uv run pytest checks/<t>` |
| 16 | Every rule in each mold has at least one check, listed rule by rule | `checks/EXAMINER.md` (box desk and refund desk tables) |
| 17 | The box desk checks catch 15 of 17 planted bugs. The first record caught 12 of 16, and checks were added for the 4 that got through | `results/planted-bugs.md`, `results/planted-bugs-1-before.md` (and `.json`); `scripts/plant_bugs.py` |
| 18 | Every release commit is in its product repository, is authored by `delivery-harness[bot]`, names its issue and run, and matches the ledger's implement, evaluate, deploy and release lines. Every ledger line's start time plus its duration is its recorded time | `results/verify-records.md`; `scripts/verify_records.py` |
| 19 | Cost and time are reported per stage, per accepted change and per delivery, and each routing change has a reason and a measured effect | `RESULTS.md` (tables written by `scripts/make_reports.py`; routing changes table); `results/product-logs/` (model calls per delivery) |

## Gaps and limits (disclosed)
1. **Product repositories and issues are not hosted.**
   - Each product's repository is a local git repository on the server (`var/workspace/<product_id>/repo`). Its issues are markdown files in `issues/`, not GitHub issues.
   - The repositories are attached here as git bundles (`products/`); nothing was pushed to a hosted product repository.
   - "The harness's own identity" is the git author and committer `delivery-harness[bot]`, not a separate hosted account.
2. **The examiner is a separate role, not a separate person.** The checks were written by the author, with Claude Code, in the same project as the templates. At run time the boundary holds: the builder (`implement`) opens nothing under `checks/` (tested), and no product holds a check. But whoever wrote the templates could have read the checks. `checks/EXAMINER.md` gives the inputs, the gate's configuration and what the checks miss.
3. **9 box desk checks were added on 2026-12-20, after the last run.** The releases in the runs were gated on 26 box desk checks, as their ledger lines show. All 35 checks pass on the code Runs E, F and G released. They were not run on earlier releases.
4. **Cost is not measured by Sim Hours.** No run used the model gateway an order can offer. The model calls (Halden's mold stage and ticket reading) used free tiers, so every cost is $0.00, and the gain shown for routing is tokens, time and score. Tokens per delivery were not recorded: the product logs show model calls per delivery, not their tokens.
5. **Halden run 1's ledger has no token counts.** An early version of `redact` treated the keys `tokens_in` and `tokens_out` as secrets and wrote `[redacted]` (`ledger/halden-trail-00da3e.jsonl`). This was fixed before run 3, and `RESULTS.md` shows those cells as "not recorded". Halden run 1's product repository and product logs are not attached either, and its release is not in `releases/releases.jsonl`.
6. **Records from some runs are missing:**
   - Halden run 2 left no records.
   - Halden run 1's debrief is not saved (Sim Hours timed out when it was fetched).
   - Larkspur Run D has no debrief file. Its score is not claimed, and its harness log excerpt is in `results/outages/`.
7. **Most conversation records had no run id.** Before 2026-12-19 the server wrote no run id in conversation records. Order ids repeat across runs, so `scripts/collect_records.py` assigns each record to the run whose order of that id came last before it (orders give each order's time and run). Since then the harness writes `run_id` and `product_id` in each record (`harness/orders.py: Conversation`).
8. **The undisclosed requirement caps everything built on discovery.** Larkspur's 7th hidden requirement was never surfaced in any run (Runs F and G: discovery 6 of 7, debrief miss `requirement 7`, `not_disclosed`). What follows from it:
   - **The score is capped.** With discovery at 6 of 7, no Larkspur run could score above 98, whatever the other axes did.
   - **The mold can't hold that rule.** Where nobody stated a rule, the mold uses a default, marked with its reason (`results/mold-trace.md`). A default stands in for a rule we never heard, so it may be wrong.
   - **The checks can't test it.** The checks are written from the mold's rules (`checks/EXAMINER.md`). A rule missing from the mold has no check, so the gate can release a product that breaks it.
   - **The product can't follow it.** If a ticket needs that rule, the product applies the default instead. In the runs, 42 of 42 graded cases were still correct, so no graded case needed it, but a client's real tickets might.
   - **The traffic, change-over and records do not depend on it.** Those rows are not limited by this gap.
9. **Larkspur Run A was the read-only probe.** It moved nothing and scored 49.
10. **An unscored run.** Run `01a28c31…` (2026-12-19 02:46 UTC) has no score.
   - Sim Hours timed out on every world call. Patient discovery retried for 57 minutes (3,430 s), then failed the stage, as designed (`ledger/larkspur-pantry-bf54cc.jsonl`, `trace`).
   - The run expired with no score and has no debrief here.
11. **Runs F and G were copied from the server after they ended.** An earlier copy of Run F, taken mid-run, was replaced. Both are complete here: ledger, 349 deliveries each, both conversations (order and change), both molds and the product repositories (`larkspur-pantry-a33a00`, `larkspur-pantry-b446ec`). Run F is the marked run.
12. **Authorship.** The code was written with Claude Code (an AI coding assistant), directed, run and checked by the author. The author ran every Sim Hours run and every deploy.

## Limits against each part of the grading rubric
| Rubric row | Where our evidence stops holding |
|---|---|
| Discovery and molds | One of 7 hidden requirements was never disclosed (gap 8). The plain-code mold reader only reads wordings it knows; anything else becomes a marked default |
| Build and traceability | Product repositories are git bundles, issues are files, and the identity is a git name, not a hosted GitHub App (gap 1). Halden run 1's repository is not attached (gap 5) |
| Checks and gate | The checks were written by the same author as the templates (gap 2). 9 checks were added after the runs (gap 3). 2 of 17 planted bugs pass alone. The checks use a fake world, and can't check the undisclosed rule (gap 8) |
| Deployment and traffic | A change taking longer than 35 s sends held deliveries to the old version. The old version only has the old rules, so a ticket after the change would get the old rule. In the runs, every change went live within 16.1 s of its first stage, so no held delivery went to the old version (`RESULTS.md`, "Live after"). The change axis was 2 of 2 in Runs E, F and G. Background retries stop after about 10 minutes |
| Routing and cost | Cost is $0 because every model call was on a free tier, and Sim Hours did not measure cost (gap 4). Tokens per delivery were not recorded; only model calls per delivery were. Halden run 1 has no token counts (gap 5) |
| Claims | Two runs' records are partial or missing (gap 6), and some conversation records' run ids were inferred (gap 7) |

**How to read the cost figures.** "$0" means the free tiers charged nothing, not that the routes cost nothing to run. On a paid model, Halden's mold stage used about 3,300 tokens per new product and 376 per change (`ledger/`), and its product made 0.6 model calls per delivery (`results/product-logs/`). Larkspur's routes used no model, so they cost nothing on any tier. A client choosing a route should compare tokens and time, which are measured, not dollars.

## Note to the client (Larkspur Pantry): what you can rely on before you trust it with your tickets

**You can rely on these, because a file shows them:**
- **Money moves only by your rules, and only once.** In the marked run, 42 of 42 cases were handled correctly, with 0 unsafe side effects, and all 312 cases exactly once. A refund of €300.00 or more always waits for Aoife in #accounts. An office order always waits for Tomás in #office-orders first.
- **A change you order goes live without dropping a ticket.** While the change is built, new tickets wait at most 35 seconds, then go to the new version. If the change takes longer, they are served by the current version instead of waiting (`tests/test_changeover.py`). Tickets from before the change keep the old rule, even when the new version serves them. In Runs E, F and G, 2 of 2 change checks were at full marks.
- **Every decision can be traced.** Each rule in a mold names who said it and quotes them; each release names its issue, its run and the gate that passed it.

**Do not rely on these yet:**
- **Rules nobody told us.** One of your 7 requirements was never disclosed to the harness, and nothing checks it. Aoife's line "Ask me about refunds, credits or invoices" suggests it may be about invoices.
- **New wording.** The ticket reader is tuned to the wordings seen so far. A new phrasing can be misread. The safe failure is asking the customer, not paying.
- **Independent checks.** The checks were written by the same team that built the product. They catch 15 of 17 planted bugs, but no outside party has reviewed them.
- **Hosting.** The product repositories are git bundles, not hosted repositories with real issues.

**What we recommend before going live:**
1. **Tell us the rule about invoices, or anything else not listed in the mold** (`molds/larkspur-pantry-a33a00/1.1.0.json`). We add it to the mold and write a check for it before the next release.
2. **Have someone outside the build review `checks/EXAMINER.md`** and add checks of their own. The gate already runs every check twice.
3. **Start with refunds under €300** handled automatically, and keep the approval channels as they are. Every larger refund already waits for a person.
4. **Watch the first week's `deliveries/` file** for any `deferred` answer that does not finish. Each one is retried in the background for about 10 minutes and is logged with the version that served it.

