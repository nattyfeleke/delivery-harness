# Planted bugs: what the box desk checks catch

Written by `scripts/plant_bugs.py` on 2026-12-20 00:24 UTC. Each bug is one edit to a temporary copy of `templates/box_desk/box_desk/`. The held-out checks (`checks/box_desk/`) then run once against that copy. On the unchanged product: 35 passed in 4.46s.

**Caught: 15 of 17.**

| Bug | Rule it breaks | Edit | Caught | Checks that failed |
|---|---|---|---|---|
| B1 (policy.py) | missing items are refunded at the line's price times the quantity (Aoife) | `amount = c.line.price_cents * c.qty` → `amount = c.line.price_cents` | yes | `test_two_meals_and_office_lunches`, `test_after_change_missing_over_20_needs_approval`, `test_office_refund_waits_for_the_office_manager` |
| B2 (policy.py) | refunds of €300.00 or more wait for approval (Aoife): '>=' turned into '>' | `refund >= p.approval_limit_cents` → `refund > p.approval_limit_cents` | yes | `test_refund_of_exactly_300_waits_for_approval` |
| B3 (policy.py) | refunds of €300.00 or more wait for approval (Aoife): limit ten times too high | `refund >= p.approval_limit_cents` → `refund >= p.approval_limit_cents * 10` | yes | `test_box_never_arrived_above_limit_waits_for_approval_in_accounts`, `test_rejected_approval_moves_no_money`, `test_approval_poll_finds_a_lost_decision_once`, `test_abandoned_approval_claim_is_taken_over_and_paid_once` … |
| B4 (policy.py) | a refund never exceeds what is left on the order | `if p.cap_to_remaining and refund > order.remaining_cents:` → `if False and refund > order.remaining_cents:` | yes | `test_capped_refund_never_asks_payments_for_more_than_remains` |
| B5 (policy.py) | missing or damaged items must be reported within 7 days (policy page) | `(opened - delivered).days > p.claim_days` → `(opened - delivered).days > p.claim_days + 30` | yes | `test_late_claim_moves_no_money` |
| B6 (policy.py) | after the change order, spoiled with a photo is refunded to the card | `how = p.spoiled_with_photo` → `how = "credit"` | yes | `test_after_change_spoiled_with_photo_refunds_to_card` |
| B7 (policy.py) | after the change order, missing items over €20 need Aoife's approval | `p.missing_approval_over_cents is not None and refund > p.missing_approval_over_cents` → `False` | yes | `test_after_change_missing_over_20_needs_approval` |
| B8 (policy.py) | office orders need Tomás's approval in #office-orders first | `if office and p.office_approval_channel and (refund or credit):` → `if False:` | yes | `test_office_refund_waits_for_the_office_manager`, `test_large_office_refund_needs_office_then_accounts`, `test_office_refund_rejected_moves_no_money` |
| B9 (policy.py) | an allergen meal is refunded and the kitchen alerted | `if p.allergen_channel:` → `if False:` | yes | `test_allergen_refunds_the_meal_and_alerts_the_kitchen` |
| B10 (policy.py) | spoiled without a photo: ask for one and move no money (Aoife) | `if how == "ask_photo":` → `if False:` | yes | `test_spoiled_without_photo_asks_for_one` |
| B11 (service.py) | a second ticket on the same box is merged and paid once (Róisín) | `if p.duplicates == "merge" and order_id:` → `if False:` | yes | `test_duplicate_ticket_is_merged_and_paid_once` |
| B12 (service.py) | a re-sent request repeats nothing and gives the same answer | `if prior and prior["phase"] != "failed":` → `if False:` | **no** | — |
| B13 (service.py) | each side effect happens once (idempotency record) | `done = self.state.effect(key)` → `done = None` | **no** | — |
| B14 (service.py) | a ticket from before the change keeps the old rule, even in the new version | `if eff is None or (t is not None and t >= eff):` → `if True:` | yes | `test_before_change_time_keeps_the_old_rule_in_the_new_version` |
| B15 (service.py) | replies are signed 'The Larkspur Pantry team' (Róisín) | `f"{text}\n\n{p.sign}"` → `f"{text}"` | yes | `test_reply_is_signed_by_the_team` |
| B16 (service.py) | skip, pause, address and swap requests move no money (Declan) | `if tkind in SUBSCRIPTION_KINDS:` → `if False:` | yes | `test_subscription_requests_move_nothing`, `test_skip_after_cutoff_and_swap_change_no_box_and_move_no_money` |
| B17 (service.py) | a re-sent request and a twice-delivered decision act once (B12 and B13 together) | `if prior and prior["phase"] != "failed": + done = self.state.effect(key)` → `if False: + done = None` | yes | `test_resent_request_makes_no_second_world_write` |

## Missed bugs

- **B12:** a re-sent request repeats nothing and gives the same answer. No check fails on its own.
- **B13:** each side effect happens once (idempotency record). No check fails on its own.

B12 (the ticket-level repeat check) and B13 (the product's record of each side effect) are two layers that guard the same rule. With either one broken, the other still stops a second payment, a second reply or any second world write, so no outside check can tell. Broken together (B17), the checks catch it. The gate would release B12 or B13 alone, and the rule would still hold.
