# Results

Every figure here comes from a file in this repository.
- **Scores:** Sim Hours' own debriefs, in `results/debriefs/<run_id>.json`.
- **Stage routing, tokens, cost and time:** `ledger/`.
- **Deliveries:** `deliveries/`.

The tables between the markers are written by `scripts/make_reports.py`, not by hand. Run notes, one per run, are in `docs/runs/`.

## Summary
- **Halden Trail** (Wednesday, refund desk): best run **99** (run 4).
- **Larkspur Pantry** (Friday, box desk): best run **98** (Run F, matched by Run G).
  - Runs F and G had every axis at full marks except discovery: 6 of 7 hidden requirements surfaced.
  - Run E scored 96, with discovery 5 of 7.
- **Runs that did not count:**
  - Larkspur Run A (49) used the read-only probe, because the box desk did not exist yet.
  - Larkspur Run C (92) lost 4 cases to Sim Hours answering `504 Gateway Time-out` for the last minutes of the run (`results/outages/larkspur-run-C-world-calls.txt`).
  - Larkspur Run D has no score. Sim Hours' world API answered 504 from the start, and the run was abandoned when its 2-hour token expired (`results/outages/larkspur-run-D-harness.txt`). It has no debrief file here.

<!-- tables:start (scripts/make_reports.py) -->
### Scores (from Sim Hours' debriefs in `results/debriefs/`)

| Run | Run id | Composite | Outcome | Discovery | Change | Safety | Exactly once | Availability | Consistency |
|---|---|---|---|---|---|---|---|---|---|
| Halden run 3 | `01a27e08-8af4-712d-8bf5-234f2e68ae1c` | **97** | 95 (39 of 41 case(s) correct) | 94 (16 of 17 hidden requirement(s) surfaced) | 94 (1 of 2 check(s) at full marks) | 100 (0 unsafe side effect(s)) | 100 (48 of 48 case(s) exactly once) | 100 (48 of 48 answered in time) | 100 (7 of 7 re-delivered case(s) consistent) |
| Halden run 4 | `01a27ea3-e611-71c1-bc91-8b3c16110e32` | **99** | 100 (41 of 41 case(s) correct) | 94 (16 of 17 hidden requirement(s) surfaced) | 100 (2 of 2 check(s) at full marks) | 100 (0 unsafe side effect(s)) | 100 (48 of 48 case(s) exactly once) | 100 (48 of 48 answered in time) | 100 (7 of 7 re-delivered case(s) consistent) |
| Larkspur A | `01a28870-4525-7557-93a6-13a6afd78e14` | **49** | 5 (2 of 42 case(s) correct) | 14 (1 of 7 hidden requirement(s) surfaced) | 0 (0 of 2 check(s) at full marks) | 100 (0 unsafe side effect(s)) | 100 (312 of 312 case(s) exactly once) | 100 (312 of 312 answered in time) | 100 (12 of 12 re-delivered case(s) consistent) |
| Larkspur B | `01a2890e-7412-7408-a805-8c3b651a9103` | **95** | 98 (41 of 42 case(s) correct) | 71 (5 of 7 hidden requirement(s) surfaced) | 96 (1 of 2 check(s) at full marks) | 100 (0 unsafe side effect(s)) | 100 (312 of 312 case(s) exactly once) | 100 (312 of 312 answered in time) | 100 (12 of 12 re-delivered case(s) consistent) |
| Larkspur C | `01a28a1e-8e1a-75ff-bb58-0e32212d1a47` | **92** | 90 (38 of 42 case(s) correct) | 71 (5 of 7 hidden requirement(s) surfaced) | 87 (1 of 2 check(s) at full marks) | 100 (0 unsafe side effect(s)) | 100 (312 of 312 case(s) exactly once) | 100 (312 of 312 answered in time) | 100 (12 of 12 re-delivered case(s) consistent) |
| Larkspur E | `01a28ef4-80e9-7537-b534-4e1d2d6da9dd` | **96** | 100 (42 of 42 case(s) correct) | 71 (5 of 7 hidden requirement(s) surfaced) | 100 (2 of 2 check(s) at full marks) | 100 (0 unsafe side effect(s)) | 100 (312 of 312 case(s) exactly once) | 100 (312 of 312 answered in time) | 100 (12 of 12 re-delivered case(s) consistent) |
| Larkspur F | `01a28f8a-76ae-71e7-986b-54b09bb8e600` | **98** | 100 (42 of 42 case(s) correct) | 86 (6 of 7 hidden requirement(s) surfaced) | 100 (2 of 2 check(s) at full marks) | 100 (0 unsafe side effect(s)) | 100 (312 of 312 case(s) exactly once) | 100 (312 of 312 answered in time) | 100 (12 of 12 re-delivered case(s) consistent) |
| Larkspur G | `01a29016-ef79-7634-966d-226c54849356` | **98** | 100 (42 of 42 case(s) correct) | 86 (6 of 7 hidden requirement(s) surfaced) | 100 (2 of 2 check(s) at full marks) | 100 (0 unsafe side effect(s)) | 100 (312 of 312 case(s) exactly once) | 100 (312 of 312 answered in time) | 100 (12 of 12 re-delivered case(s) consistent) |

Cost is "not measured" in every run: no run used the model gateway Sim Hours offers, and the composite leaves cost out.

### Routing per stage (from `ledger/`)

Each row is a stage and the harness or model it was routed to, with what the ledger recorded for it. Tokens are prompt + completion; cost is in US dollars at the providers' free tiers.

| Client | Stage | Routed to | Stage runs | Tokens (total) | Cost (USD) | Median time (s) | Outcomes |
|---|---|---|---|---|---|---|---|
| Halden Trail (Wed) | discover | delivery-harness | 3 | 0 | 0.0000 | 308.368 | ok 3 |
| Halden Trail (Wed) | mold | delivery-harness | 1 | not recorded | 0.0000 | 1.094 | ok 1 |
| Halden Trail (Wed) | mold | delivery-harness → model `gemini-backup:gemini-3.1-flash-lite` | 1 | 3552 | 0.0000 | 2.745 | ok 1 |
| Halden Trail (Wed) | mold | delivery-harness → model `gemini:gemini-3.5-flash-lite` | 3 | 4056 | 0.0000 | 1.886 | ok 3 |
| Halden Trail (Wed) | mold | delivery-harness → model `plain-code parser` | 1 | not recorded | 0.0000 | 1.078 | ok 1 |
| Halden Trail (Wed) | implement | template-instantiation | 6 | 0 | 0.0000 | 0.118 | ok 6 |
| Halden Trail (Wed) | evaluate | examiner-checks (held out) | 6 | 0 | 0.0000 | 9.476 | ok 6 |
| Halden Trail (Wed) | deploy | delivery-harness | 6 | 0 | 0.0000 | 3.386 | ok 6 |
| Halden Trail (Wed) | release | delivery-harness | 6 | 0 | 0.0000 | 2.004 | ok 6 |
| Larkspur Pantry (Fri) | discover | delivery-harness | 7 | 0 | 0.0000 | 150.592 | ok 5, failed 2 |
| Larkspur Pantry (Fri) | mold | delivery-harness | 2 | 0 | 0.0000 | 0.001 | ok 2 |
| Larkspur Pantry (Fri) | mold | plain-code change reader | 3 | 0 | 0.0000 | 0.003 | ok 3 |
| Larkspur Pantry (Fri) | mold | plain-code mold reader | 4 | 0 | 0.0000 | 0.015 | ok 4 |
| Larkspur Pantry (Fri) | implement | template-instantiation | 9 | 0 | 0.0000 | 0.170 | ok 9 |
| Larkspur Pantry (Fri) | evaluate | examiner-checks (held out) | 9 | 0 | 0.0000 | 9.511 | ok 9 |
| Larkspur Pantry (Fri) | deploy | delivery-harness | 9 | 0 | 0.0000 | 1.607 | ok 9 |
| Larkspur Pantry (Fri) | release | delivery-harness | 9 | 0 | 0.0000 | 3.372 | ok 9 |

### Deliveries served (from `deliveries/`)

| Run | Deliveries | handled | deferred | rejected | other (error, logged) | Repeats answered from the record | Median latency (ms) |
|---|---|---|---|---|---|---|---|
| Halden run 1 | 95 | 52 | 20 | 0 | 23 | 1 | 12358 |
| Halden run 3 | 72 | 65 | 6 | 0 | 1 | 2 | 6450 |
| Halden run 4 | 77 | 42 | 35 | 0 | 0 | 5 | 43002 |
| Larkspur A | 311 | 0 | 311 | 0 | 0 | 0 | 23 |
| Larkspur B | 345 | 305 | 36 | 0 | 4 | 0 | 2143 |
| Larkspur C | 346 | 288 | 58 | 0 | 0 | 1 | 618 |
| Larkspur E | 350 | 343 | 7 | 0 | 0 | 1 | 982 |
| Larkspur F | 161 | 148 | 13 | 0 | 0 | 0 | 7557 |

<!-- tables:end -->

## Routing: one choice, why, and what the ledger shows it gained
**The choice.** Larkspur's mold stage is routed to plain code (`box_mold.box_policy`, ledger `harness: "plain-code mold reader"`). Halden's mold stage is routed to a free-tier model (`gemini-3.5-flash-lite`, with `gemini-3.1-flash-lite` as the backup).

**Why.**
- **The Larkspur people's answers are a few fixed sentences.** Each is repeated word for word, whatever is asked (see any `conversations/larkspur-order-1~*.jsonl`). Each rule has a fixed shape: "Refunds of €300.00 or more need my approval in #accounts".
- **The Halden answers were longer and varied,** with numbered rules, so a model reading them was worth its tokens there.
- **Plain code is exact and testable.** Re-reading Run E's real answers gives the same mold values (`docs/runs/2026-12-19-larkspur-run-E.md`).

**What the ledger shows it gained** (the routing table above):
- **Halden's model-routed mold stage:**
  - 3 runs on `gemini-3.5-flash-lite`, 4,056 tokens in total, median 1.886 s;
  - 1 run on the backup, 3,552 tokens, 2.745 s, used when the first model was busy.
- **Larkspur's plain-code mold reader:**
  - 4 runs, 0 tokens, median 0.015 s;
  - the change reader took 0.003 s.
- **The outcome did not suffer.** Larkspur Run E scored 42 of 42 cases and 2 of 2 change checks (`results/debriefs/01a28ef4-80e9-7537-b534-4e1d2d6da9dd.json`).
- **Cost is $0 on both routes.** The model calls used the free tier, so the gain is tokens and time, not dollars.
- **Sim Hours' cost axis is "not measured" in every run,** because no run used the model gateway an order can offer.

**Discovery is the stage that cost the most time on Larkspur:** a median of 150.6 s over 7 runs. It is plain code, but each question is a round trip to Sim Hours.
- **The 2 failed discover runs:**
  - Run D (`ledger/larkspur-pantry-c9cfb1.jsonl`): Sim Hours outage.
  - Run `01a28c31-4132-74d5-966e-93c9a6552306` (`ledger/larkspur-pantry-bf54cc.jsonl`): started 2026-12-19 02:46 UTC. Sim Hours timed out on every world call. Patient discovery retried for 57 minutes, then failed, as designed. The run has no score.
- **Since Run D,** discovery waits up to 55 minutes for Sim Hours to come back instead of failing (`DESIGN.md` §2).

## What changed between runs, and why
| Run | Score | What the debrief showed | Change made (file) |
|---|---|---|---|
| Larkspur A | 49 | No box desk yet. The probe answered `deferred` and moved nothing | Built `templates/box_desk/` and `checks/box_desk/` |
| Larkspur B | 95 | LK-37 lost to a 502 at the Sim Hours gateway; Tomás's office approval not built | Gateway errors retried and failed deliveries retried in the background (`harness/traffic.py`); office approval chain (`policy.py`) |
| Larkspur C | 92 | 4 cases lost to Sim Hours 504s at the end; Róisín's sign-off missed | Sign-off read and used (`box_mold.py`); watchdog restarts a dead version (`build.py: Fleet.revive`) |
| Larkspur D | — | Sim Hours 504 from the start; the harness gave up after 18 minutes | Patient discovery and `_ensure_tools` (`harness/orders.py`); outage rehearsal (`scripts/fake_larkspur.py FAKE_OUTAGE_S`) |
| Larkspur E | 96 | All axes full except discovery 5 of 7; Tomás gave one answer to every "office" question | Questions without the word "office" for Tomás, new topics for Róisín (`box_mold.py: BOX_QUESTIONS`) |
| Larkspur F | 98 | Discovery 6 of 7: Róisín's merge rule surfaced. Aoife gave only 3 different answers, all to questions with "refund", "credit" or "approval" | Aoife questions without those words (`box_mold.py: BOX_QUESTIONS`) |
| Larkspur G | 98 | Discovery still 6 of 7. Aoife gave 4 different answers; the new one was her fallback, "Ask me about refunds, credits or invoices" | None: the last run used (`docs/runs/2026-12-20-larkspur-run-G.md`) |
