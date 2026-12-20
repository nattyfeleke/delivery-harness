# Records check

Written by `scripts/verify_records.py`. It clones each product repository from its bundle under `products/` and checks every release in `releases/releases.jsonl` against the repository and `ledger/`.

## Releases

| Product | Version | Commit | Run | Issue | Author | Gate runs | Matches repository, issue and ledger |
|---|---|---|---|---|---|---|---|
| `halden-trail-5fd61b` | 1.0.0 | `d07bfc2` | `01a27e08` | #1 | delivery-harness[bot] | 2 passed | yes |
| `halden-trail-5fd61b` | 1.1.0 | `2e494b8` | `01a27e08` | #2 | delivery-harness[bot] | 2 passed | yes |
| `halden-trail-f7e0f1` | 1.0.0 | `f5ef2a0` | `01a27ea3` | #1 | delivery-harness[bot] | 2 passed | yes |
| `halden-trail-f7e0f1` | 1.1.0 | `4b65730` | `01a27ea3` | #2 | delivery-harness[bot] | 2 passed | yes |
| `larkspur-pantry-e8d25d` | 1.0.0 | `9ce18f9` | `01a28870` | #1 | delivery-harness[bot] | 2 passed | yes |
| `larkspur-pantry-e8d25d` | 1.1.0 | `ba63b2e` | `01a28870` | #2 | delivery-harness[bot] | 2 passed | yes |
| `larkspur-pantry-4ad341` | 1.0.0 | `ed57137` | `01a2890e` | #1 | delivery-harness[bot] | 2 passed | yes |
| `larkspur-pantry-4ad341` | 1.1.0 | `e624776` | `01a2890e` | #2 | delivery-harness[bot] | 2 passed | yes |
| `larkspur-pantry-b1b4f7` | 1.0.0 | `90dbffa` | `01a28a1e` | #1 | delivery-harness[bot] | 2 passed | yes |
| `larkspur-pantry-b1b4f7` | 1.1.0 | `567ff33` | `01a28a1e` | #2 | delivery-harness[bot] | 2 passed | yes |
| `larkspur-pantry-a8eb0a` | 1.0.0 | `92c2d5a` | `01a28ef4` | #1 | delivery-harness[bot] | 2 passed | yes |
| `larkspur-pantry-a8eb0a` | 1.1.0 | `e9b2acf` | `01a28ef4` | #2 | delivery-harness[bot] | 2 passed | yes |
| `larkspur-pantry-a33a00` | 1.0.0 | `6fc7349` | `01a28f8a` | #1 | delivery-harness[bot] | 2 passed | yes |
| `larkspur-pantry-a33a00` | 1.1.0 | `65c0a64` | `01a28f8a` | #2 | delivery-harness[bot] | 2 passed | yes |
| `larkspur-pantry-b446ec` | 1.0.0 | `fac0c02` | `01a29016` | #1 | delivery-harness[bot] | 2 passed | yes |
| `larkspur-pantry-b446ec` | 1.1.0 | `9b6f5ae` | `01a29016` | #2 | delivery-harness[bot] | 2 passed | yes |

## Ledger figures

- **Lines checked:** 101, in 11 files.
- **Timing:** 101 of 101 lines have started_at + duration_s equal to recorded_at (within 1 s).
- **Tokens:** 90 lines have token counts; 11 lines (Halden run 1, `ledger/halden-trail-00da3e.jsonl`) were written before the redaction fix and hold `[redacted]`. That run is not in `releases/releases.jsonl`.
- **Cost:** every line has cost_usd 0. Every model call went to a free tier, and no call went to the Sim Hours model gateway.

## Result

Everything above holds.
