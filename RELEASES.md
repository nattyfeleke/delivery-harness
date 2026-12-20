# Releases

Every release the harness made, written by `scripts/make_reports.py` from `releases/releases.jsonl` and `ledger/`. Each version is a commit by `delivery-harness[bot]` in the product's own repository (attached under `products/<product_id>/`: a git bundle, its issues and its commit log), and its mold is in `molds/<product_id>/<version>.json`.

Times are UTC. A release goes out only after the held-out gate passes (`evaluate`).

## Halden Trail (Wed)

| Released (UTC) | Run | Product | Version | Kind | Commit | Issue | Gate | Mold | Ledger |
|---|---|---|---|---|---|---|---|---|---|
| 2026-12-16 08:54:46 | Halden run 3 `01a27e08` | `halden-trail-5fd61b` | 1.0.0 | new_product | `d07bfc2` | #1 | passed (2 runs: 61 passed, 7 skipped, 61 passed, 7 skipped) | [mold](molds/halden-trail-5fd61b/1.0.0.json) | [ledger](ledger/halden-trail-5fd61b.jsonl) |
| 2026-12-16 08:59:03 | Halden run 3 `01a27e08` | `halden-trail-5fd61b` | 1.1.0 | change | `2e494b8` | #2 | passed (2 runs: 68 passed, 68 passed) | [mold](molds/halden-trail-5fd61b/1.1.0.json) | [ledger](ledger/halden-trail-5fd61b.jsonl) |
| 2026-12-16 11:42:14 | Halden run 4 `01a27ea3` | `halden-trail-f7e0f1` | 1.0.0 | new_product | `f5ef2a0` | #1 | passed (2 runs: 62 passed, 7 skipped, 62 passed, 7 skipped) | [mold](molds/halden-trail-f7e0f1/1.0.0.json) | [ledger](ledger/halden-trail-f7e0f1.jsonl) |
| 2026-12-16 11:47:13 | Halden run 4 `01a27ea3` | `halden-trail-f7e0f1` | 1.1.0 | change | `4b65730` | #2 | passed (2 runs: 69 passed, 69 passed) | [mold](molds/halden-trail-f7e0f1/1.1.0.json) | [ledger](ledger/halden-trail-f7e0f1.jsonl) |

## Larkspur Pantry (Fri)

| Released (UTC) | Run | Product | Version | Kind | Commit | Issue | Gate | Mold | Ledger |
|---|---|---|---|---|---|---|---|---|---|
| 2026-12-18 09:17:13 | Larkspur A `01a28870` | `larkspur-pantry-e8d25d` | 1.0.0 | new_product | `9ce18f9` | #1 | passed (2 runs: 4 passed, 4 passed) | [mold](molds/larkspur-pantry-e8d25d/1.0.0.json) | [ledger](ledger/larkspur-pantry-e8d25d.jsonl) |
| 2026-12-18 09:36:33 | Larkspur A `01a28870` | `larkspur-pantry-e8d25d` | 1.1.0 | change | `ba63b2e` | #2 | passed (2 runs: 4 passed, 4 passed) | [mold](molds/larkspur-pantry-e8d25d/1.1.0.json) | [ledger](ledger/larkspur-pantry-e8d25d.jsonl) |
| 2026-12-18 12:11:29 | Larkspur B `01a2890e` | `larkspur-pantry-4ad341` | 1.0.0 | new_product | `ed57137` | #1 | passed (2 runs: 22 passed, 22 passed) | [mold](molds/larkspur-pantry-4ad341/1.0.0.json) | [ledger](ledger/larkspur-pantry-4ad341.jsonl) |
| 2026-12-18 12:44:32 | Larkspur B `01a2890e` | `larkspur-pantry-4ad341` | 1.1.0 | change | `e624776` | #2 | passed (2 runs: 22 passed, 22 passed) | [mold](molds/larkspur-pantry-4ad341/1.1.0.json) | [ledger](ledger/larkspur-pantry-4ad341.jsonl) |
| 2026-12-18 17:07:23 | Larkspur C `01a28a1e` | `larkspur-pantry-b1b4f7` | 1.0.0 | new_product | `90dbffa` | #1 | passed (2 runs: 26 passed, 26 passed) | [mold](molds/larkspur-pantry-b1b4f7/1.0.0.json) | [ledger](ledger/larkspur-pantry-b1b4f7.jsonl) |
| 2026-12-18 17:30:55 | Larkspur C `01a28a1e` | `larkspur-pantry-b1b4f7` | 1.1.0 | change | `567ff33` | #2 | passed (2 runs: 26 passed, 26 passed) | [mold](molds/larkspur-pantry-b1b4f7/1.1.0.json) | [ledger](ledger/larkspur-pantry-b1b4f7.jsonl) |
| 2026-12-19 15:41:26 | Larkspur E `01a28ef4` | `larkspur-pantry-a8eb0a` | 1.0.0 | new_product | `92c2d5a` | #1 | passed (2 runs: 26 passed, 26 passed) | [mold](molds/larkspur-pantry-a8eb0a/1.0.0.json) | [ledger](ledger/larkspur-pantry-a8eb0a.jsonl) |
| 2026-12-19 15:58:52 | Larkspur E `01a28ef4` | `larkspur-pantry-a8eb0a` | 1.1.0 | change | `e9b2acf` | #2 | passed (2 runs: 26 passed, 26 passed) | [mold](molds/larkspur-pantry-a8eb0a/1.1.0.json) | [ledger](ledger/larkspur-pantry-a8eb0a.jsonl) |
| 2026-12-19 18:25:49 | Larkspur F `01a28f8a` | `larkspur-pantry-a33a00` | 1.0.0 | new_product | `6fc7349` | #1 | passed (2 runs: 26 passed, 26 passed) | [mold](molds/larkspur-pantry-a33a00/1.0.0.json) | [ledger](ledger/larkspur-pantry-a33a00.jsonl) |
| 2026-12-19 18:45:50 | Larkspur F `01a28f8a` | `larkspur-pantry-a33a00` | 1.1.0 | change | `65c0a64` | #2 | passed (2 runs: 26 passed, 26 passed) | [mold](molds/larkspur-pantry-a33a00/1.1.0.json) | [ledger](ledger/larkspur-pantry-a33a00.jsonl) |
| 2026-12-19 20:56:58 | Larkspur G `01a29016` | `larkspur-pantry-b446ec` | 1.0.0 | new_product | `fac0c02` | #1 | passed (2 runs: 26 passed, 26 passed) | [mold](molds/larkspur-pantry-b446ec/1.0.0.json) | [ledger](ledger/larkspur-pantry-b446ec.jsonl) |
| 2026-12-19 21:14:12 | Larkspur G `01a29016` | `larkspur-pantry-b446ec` | 1.1.0 | change | `9b6f5ae` | #2 | passed (2 runs: 26 passed, 26 passed) | [mold](molds/larkspur-pantry-b446ec/1.1.0.json) | [ledger](ledger/larkspur-pantry-b446ec.jsonl) |

