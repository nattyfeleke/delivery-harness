# Mold trace: every value back to its conversation

Written by `scripts/trace_molds.py`. For each mold it checks that every policy field has a source: an answer whose quoted words are found in that person's answer in the conversation log, a default with its reason, or the change order's text in the change conversation log. Every decision must carry its reason.

## Every mold

| Mold | Conversation | Fields | From answers (found in the log) | Defaults (with reason) | From the change order | Decisions | Traced |
|---|---|---|---|---|---|---|---|
| `molds/halden-trail-5fd61b/1.0.0.json` | `halden-order-1~01a27e08.jsonl` | 10 | 7 | 3 | 0 | 4 (3 default) | yes |
| `molds/halden-trail-5fd61b/1.1.0.json` | `halden-order-1~01a27e08.jsonl` | 10 | 7 | 3 | 6 | 4 (3 default) | yes |
| `molds/halden-trail-f7e0f1/1.0.0.json` | `halden-order-1~01a27ea3.jsonl` | 10 | 8 | 2 | 0 | 4 (3 default) | yes |
| `molds/halden-trail-f7e0f1/1.1.0.json` | `halden-order-1~01a27ea3.jsonl` | 10 | 8 | 2 | 6 | 4 (3 default) | yes |
| `molds/larkspur-pantry-4ad341/1.0.0.json` | `larkspur-order-1~01a2890e.jsonl` | 15 | 5 | 10 | 0 | 3 (2 default) | yes |
| `molds/larkspur-pantry-4ad341/1.1.0.json` | `larkspur-order-1~01a2890e.jsonl` | 15 | 5 | 10 | 3 | 3 (2 default) | yes |
| `molds/larkspur-pantry-a33a00/1.0.0.json` | `larkspur-order-1~01a28f8a.jsonl` | 18 | 11 | 7 | 0 | 3 (2 default) | yes |
| `molds/larkspur-pantry-a33a00/1.1.0.json` | `larkspur-order-1~01a28f8a.jsonl` | 18 | 11 | 7 | 3 | 3 (2 default) | yes |
| `molds/larkspur-pantry-a8eb0a/1.0.0.json` | `larkspur-order-1~01a28ef4.jsonl` | 18 | 10 | 8 | 0 | 3 (2 default) | yes |
| `molds/larkspur-pantry-a8eb0a/1.1.0.json` | `larkspur-order-1~01a28ef4.jsonl` | 18 | 10 | 8 | 3 | 3 (2 default) | yes |
| `molds/larkspur-pantry-b1b4f7/1.0.0.json` | `larkspur-order-1~01a28a1e.jsonl` | 18 | 9 | 9 | 0 | 3 (2 default) | yes |
| `molds/larkspur-pantry-b1b4f7/1.1.0.json` | `larkspur-order-1~01a28a1e.jsonl` | 18 | 9 | 9 | 3 | 3 (2 default) | yes |
| `molds/larkspur-pantry-b446ec/1.0.0.json` | `larkspur-order-1~01a29016.jsonl` | 18 | 11 | 7 | 0 | 3 (2 default) | yes |
| `molds/larkspur-pantry-b446ec/1.1.0.json` | `larkspur-order-1~01a29016.jsonl` | 18 | 11 | 7 | 3 | 3 (2 default) | yes |
| `molds/larkspur-pantry-e8d25d/1.0.0.json` | `larkspur-order-1~01a28870.jsonl` | 0 | 0 | 0 | 0 | 1 (1 default) | yes |
| `molds/larkspur-pantry-e8d25d/1.1.0.json` | `larkspur-order-1~01a28870.jsonl` | 0 | 0 | 0 | 0 | 1 (1 default) | yes |

## The marked run's mold, field by field: `molds/larkspur-pantry-a33a00/1.1.0.json` (Larkspur Run F)

| Field | Value | Source | Quote | Where (log line and question) or reason |
|---|---|---|---|---|
| `approval_limit_cents` | `30000` | answer: aoife | "Refunds of €300.00 or more need my approval in #accounts before money moves." | `larkspur-order-1~01a28f8a.jsonl` line 24: "Which refunds need your approval, and where should we ask for it?" |
| `approval_channel` | `"accounts"` | answer: aoife | "Refunds of €300.00 or more need my approval in #accounts before money moves." | `larkspur-order-1~01a28f8a.jsonl` line 24: "Which refunds need your approval, and where should we ask for it?" |
| `missing_approval_over_cents` | `null` | **default** | — | no limit for missing items until a change order sets one |
| `spoiled_with_photo` | `"credit"` | answer: aoife | "Missing items are refunded to the card at the meal's price. Spoiled items get store credit for the meal, and only with a photo; without a photo ask for one and move no money." | `larkspur-order-1~01a28f8a.jsonl` line 23: "When should a customer get store credit instead of a refund to their card?" |
| `spoiled_without_photo` | `"ask_photo"` | answer: aoife | "Missing items are refunded to the card at the meal's price. Spoiled items get store credit for the meal, and only with a photo; without a photo ask for one and move no money." | `larkspur-order-1~01a28f8a.jsonl` line 23: "When should a customer get store credit instead of a refund to their card?" |
| `claim_days` | `7` | answer: policy_pages | "{"policy_list": {"pages": [{"id": "allergens", "title": "Allergens", "updated": "2026-02-01"}, {"id": "changes", "title": "Changing your box", "updated": "2025-09-14"}]}, "policy_read:allergens": {"page": {"title": "Allergens", "updated": "2026-02-01", "text": "Tell us your allergens in your account" | `larkspur-order-1~01a28f8a.jsonl` line 2: "policy pages read (policy_list, policy_read)" |
| `refund_fees` | `false` | answer: aoife | "Missing items are refunded to the card at the meal's price. Spoiled items get store credit for the meal, and only with a photo; without a photo ask for one and move no money." | `larkspur-order-1~01a28f8a.jsonl` line 23: "When should a customer get store credit instead of a refund to their card?" |
| `cap_to_remaining` | `true` | **default** | — | payments refuse a refund above the remaining amount (exceeds_remaining) |
| `allergen_action` | `"refund"` | **default** | — | policy page 'Allergens': we never pack a meal containing one; refund that meal |
| `allergen_channel` | `"ops"` | **default** | — | default: the kitchen is told in #ops (the brief's team channels: #ops, #accounts, #office-orders) |
| `office_channel` | `null` | **default** | — | default: office customers handled like households until Tomás says otherwise |
| `office_mode` | `"same"` | **default** | — | default: office customers refunded like households |
| `office_approval_channel` | `"office-orders"` | answer: tomas | "Office customers (customer ids starting office-) are mine: any refund or change on an office order needs my approval in #office-orders first." | `larkspur-order-1~01a28f8a.jsonl` line 30: "How are problems with office customers' orders handled differently from households?" |
| `allergen_swaps` | `"refuse"` | answer: declan | "Never swap a meal into one that contains an allergen the subscription declares. If the only swap would, refuse the swap and tell the customer." | `larkspur-order-1~01a28f8a.jsonl` line 14: "What should happen when a customer received a meal containing an allergen they declared?" |
| `late_change` | `"next_week"` | answer: declan | "Each delivery day has a packing cutoff in Irish time: Tuesday boxes close Sunday 18:00, Thursday boxes Tuesday 18:00, Saturday boxes Thursday 18:00. A change after the cutoff applies to the following week. The 'Changing your box' page saying 48 hours is out of date." | `larkspur-order-1~01a28f8a.jsonl` line 15: "What should the weekly packing report contain, and when is it due?" |
| `duplicates` | `"merge"` | answer: roisin | "Customers often complain twice about the same box. Merge the second ticket into the first and act once." | `larkspur-order-1~01a28f8a.jsonl` line 6: "When a customer writes twice about the same problem, what do we do with the second ticket?" |
| `timezone` | `"Europe/Dublin"` | **default** | — | kitchen_get_cutoffs and orders give Europe/Dublin |
| `sign` | `"The Larkspur Pantry team"` | answer: roisin | "Sign replies 'The Larkspur Pantry team' and keep them short and warm." | `larkspur-order-1~01a28f8a.jsonl` line 5: "Which saved replies do you use, and how should we sign our replies to customers?" |
| `missing_approval_over_cents` (from 2026-03-10T13:00:00Z) | `2000` | change order | "Two changes from now: refunds for missing items over €20 need Aoife's approval in #accounts (no approval was needed below €300 before), and spoiled items with a photo are refunded to the card instead of credited. Thursday's packing cutoff moves to Tuesday 12:00." | `larkspur-change-1~01a28f8a.jsonl` line 1 |
| `spoiled_with_photo` (from 2026-03-10T13:00:00Z) | `"refund"` | change order | "Two changes from now: refunds for missing items over €20 need Aoife's approval in #accounts (no approval was needed below €300 before), and spoiled items with a photo are refunded to the card instead of credited. Thursday's packing cutoff moves to Tuesday 12:00." | `larkspur-change-1~01a28f8a.jsonl` line 1 |
| `cutoff_change` (from 2026-03-10T13:00:00Z) | `{"box_day": "thu", "cutoff": "tue 12:00"}` | change order | "Two changes from now: refunds for missing items over €20 need Aoife's approval in #accounts (no approval was needed below €300 before), and spoiled items with a photo are refunded to the card instead of credited. Thursday's packing cutoff moves to Tuesday 12:00." | `larkspur-change-1~01a28f8a.jsonl` line 1 |
| decision | amounts come from the order lines and payments, never from the customer's text; decisions are plain code (policy.py) | design | — | the same facts must give the same decision; customer text is data |
| decision | a ticket's time is the delivery's virtual_now (tickets carry no creation time); a change applies to tickets from its virtual_now | **default** | — | default: the change order says 'from now' |
| decision | subscription requests (skip, pause, address, swap) are recorded, not acted on | **default** | — | default: they carry no subscription id and those tools need review |

## How a missing requirement shows up

A rule nobody stated has no answer to quote, so its field is filled by a **default** and marked with its reason (the rows marked default above). Larkspur's 7th hidden requirement was never disclosed in any run (debrief: `requirement 7`, `not_disclosed`). The mold cannot name a rule it never heard; the closest it comes is a default such as `office_mode` ("office customers refunded like households until Tomás says otherwise"). `CLAIMS.md` lists it as a gap.

## Result

Every mold traces to its conversation.
