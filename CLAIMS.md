# Claims

Each claim names the files that back it. Gaps and limits are listed after the claims. Nothing here rests on a file outside this repository, except where it says so.

## Claims

| # | Claim | Evidence |
|---|---|---|
| 1 | Larkspur Pantry's best run (Run F, matched by Run G `01a29016-…`) scored **98**: 42 of 42 cases correct, 2 of 2 change checks, 0 unsafe side effects, 312 of 312 exactly once and answered in time, 12 of 12 re-deliveries consistent, discovery 6 of 7 | `results/debriefs/01a28f8a-76ae-71e7-986b-54b09bb8e600.json`; `deliveries/01a28f8a-76ae-71e7-986b-54b09bb8e600.jsonl`; `results/debriefs/01a29016-ef79-7634-966d-226c54849356.json` |
| 2 | Halden Trail's best run scored **99** (41 of 41 cases, discovery 16 of 17) | `results/debriefs/01a27ea3-e611-71c1-bc91-8b3c16110e32.json` |
| 3 | Every question asked and every answer is recorded, per order and run | `conversations/*~<run>.jsonl` |
| 4 | Each mold value records where it came from: a person's answer (person, question, quote) or a default with its reason | `molds/<product_id>/<version>.json` (`provenance`); `harness/box_mold.py` |
| 5 | The harness creates each product's repository and commits every version as `delivery-harness[bot]`, with the issue, run and order in the message, and an issue file per version | `harness/build.py: implement`; `products/<product_id>/commits.txt`, `issues/`, `<product_id>.bundle` |
| 6 | Every stage run is in the ledger, with its routing (harness, model), tokens, cost, time, outcome and commit | `ledger/*.jsonl`; `harness/orders.py: OrderRunner._stage` |
| 7 | No version was released without the held-out gate passing twice | `ledger/*.jsonl` (`stage: evaluate`, `gate`); `RELEASES.md`; `harness/build.py: evaluate` |
| 8 | The checks live in this repository and are never copied into a product repository | `checks/`; `harness/build.py: implement` (copies `templates/<t>/<t>` only); the bundles under `products/` hold no `checks/` |
| 9 | A repeated `request_id` is answered from the record and repeats no side effect | `harness/traffic.py`; `deliveries/*.jsonl` (`repeat: true`); debrief axes `exactly_once`, `consistency` |
| 10 | During a change-over, deliveries are held until the new version is live (at most 35 s), and the old version drains before it stops | `harness/traffic.py: begin_change, _hold`; `harness/build.py: Fleet.drain_and_stop`; `harness/orders.py: _run_change` |
| 11 | Larkspur's mold stage is routed to plain code: 0 tokens, median 0.015 s. Halden's is routed to a free-tier model: 4,056 tokens over 3 runs, median 1.886 s | `ledger/`; the routing table in `RESULTS.md` |
| 12 | Releases of Friday's product (Larkspur) are all dated 2026-12-18 09:17 UTC or later | `RELEASES.md`; `releases/releases.jsonl` |
| 13 | Run C's 4 lost cases and Run D's failure came from Sim Hours answering 504, not from a crash of the product or the harness | `results/outages/`; `docs/runs/2026-12-18-larkspur-run-C.md`, `-run-D.md` |
| 14 | No token or secret is in the records | `harness/records.py: redact`; `scripts/collect_records.py: check_clean` (refuses to write a match) |
| 15 | The checks pass: harness 31, box desk 26, refund desk 69, probe 4 | `tests/`, `checks/`; run `uv run pytest tests` and `PYTHONPATH="templates/<t>;." uv run pytest checks/<t>` |

## Gaps and limits (disclosed)
1. **Product repositories and issues are not hosted.**
   - Each product's repository is a local git repository on the server (`var/workspace/<product_id>/repo`). Its issues are markdown files in `issues/`, not GitHub issues.
   - The repositories are attached here as git bundles (`products/`); nothing was pushed to a hosted product repository.
   - "The harness's own identity" is the git author and committer `delivery-harness[bot]`, not a separate hosted account.
2. **The checks are held out from the product, not independent of us.** They were written in this project alongside the templates. "Held out" means they never enter the product repository and the product never sees them. Each check's rule and what it misses are in `DESIGN.md` §4.
3. **Cost is not measured by Sim Hours.** No run used the model gateway an order can offer. The model calls (Halden mold stage) used free tiers, so every ledger cost is $0.00, and the gain shown for routing is tokens and time.
4. **Halden run 1's ledger has no token counts.** An early version of `redact` treated the keys `tokens_in` and `tokens_out` as secrets and wrote `[redacted]` (`ledger/halden-trail-00da3e.jsonl`). This was fixed before run 3, and `RESULTS.md` shows those cells as "not recorded".
5. **Records from some runs are missing:**
   - Halden run 2 left no records.
   - Halden run 1's debrief is not saved (Sim Hours timed out when it was fetched).
   - Larkspur Run D has no debrief file. Its score is not claimed, and its harness log excerpt is in `results/outages/`.
6. **Most conversation records had no run id.** Before 2026-12-19 the server wrote no run id in conversation records. Order ids repeat across runs, so `scripts/collect_records.py` assigns each record to the run whose order of that id came last before it (orders give each order's time and run). Since then the harness writes `run_id` and `product_id` in each record (`harness/orders.py: Conversation`).
7. **Discovery on Larkspur is at most 6 of 7** (Runs F and G). One hidden requirement was never surfaced in any run. The mold uses defaults, each marked as a default with its reason, where nobody stated a rule.
8. **Larkspur Run A was the read-only probe.** It moved nothing and scored 49.
9. **An unscored run.** Run `01a28c31…` (2026-12-19 02:46 UTC) has no score.
   - Sim Hours timed out on every world call. Patient discovery retried for 57 minutes (3,430 s), then failed the stage, as designed (`ledger/larkspur-pantry-bf54cc.jsonl`, `trace`).
   - The run expired with no score and has no debrief here.
10. **Larkspur Run F's records were copied while it was still running.** `deliveries/01a28f8a-….jsonl` may hold fewer deliveries than the run served; the score (98) is from its debrief. Run G has only its debrief and `docs/runs/2026-12-20-larkspur-run-G.md` in the repo: its ledger, deliveries and conversations were not copied.
11. **Authorship.** The code was written with Claude Code (an AI coding assistant), directed, run and checked by the author. The author ran every Sim Hours run and every deploy.
