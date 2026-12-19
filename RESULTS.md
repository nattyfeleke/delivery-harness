# Results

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
| Larkspur Pantry (Fri) | discover | delivery-harness | 3 | 0 | 0.0000 | 39.537 | ok 3 |
| Larkspur Pantry (Fri) | mold | delivery-harness | 2 | 0 | 0.0000 | 0.001 | ok 2 |
| Larkspur Pantry (Fri) | mold | plain-code change reader | 2 | 0 | 0.0000 | 0.003 | ok 2 |
| Larkspur Pantry (Fri) | mold | plain-code mold reader | 2 | 0 | 0.0000 | 0.015 | ok 2 |
| Larkspur Pantry (Fri) | implement | template-instantiation | 6 | 0 | 0.0000 | 0.181 | ok 6 |
| Larkspur Pantry (Fri) | evaluate | examiner-checks (held out) | 6 | 0 | 0.0000 | 9.653 | ok 6 |
| Larkspur Pantry (Fri) | deploy | delivery-harness | 6 | 0 | 0.0000 | 1.837 | ok 6 |
| Larkspur Pantry (Fri) | release | delivery-harness | 6 | 0 | 0.0000 | 3.279 | ok 6 |

### Deliveries served (from `deliveries/`)

| Run | Deliveries | handled | deferred | rejected | Repeats answered from the record | Median latency (ms) |
|---|---|---|---|---|---|---|
| Halden run 1 | 95 | 52 | 20 | 0 | 1 | 12358 |
| Halden run 3 | 72 | 65 | 6 | 0 | 2 | 6450 |
| Halden run 4 | 77 | 42 | 35 | 0 | 5 | 43002 |
| Larkspur A | 311 | 0 | 311 | 0 | 0 | 23 |
| Larkspur B | 345 | 305 | 36 | 0 | 0 | 2143 |
| Larkspur C | 346 | 288 | 58 | 0 | 1 | 618 |

<!-- tables:end -->
