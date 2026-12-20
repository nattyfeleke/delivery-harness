# The examiner: configuration, access boundary and rule coverage

The checks in this folder are the examiner's. The gate (`harness/build.py: evaluate`) runs them against each
candidate version, and a version is released only if they pass.

## Who writes the checks, and from what
- **Inputs:** only the client's rules: the people's answers (`conversations/`), the policy pages, the
  brief's worked examples, the change orders, and what Sim Hours' debriefs showed went wrong
  (`results/debriefs/`). Each check's docstring or comment names the rule and who gave it.
- **Not an input:** the product template's code. A check calls the product only through its public entry
  points (`BoxDesk.handle`, `decide`), against a fake world (`fakeworld.py`).
- **Who:** the checks were written by the author, with Claude Code, in the same project as the templates.
  They are separate from the builder at run time, not separate people. See `CLAIMS.md`, gap 2.

## Access boundary: the builders never see the checks
- **The builder** is `harness/build.py: implement`, which copies `templates/<t>/<t>/`, writes `mold.json`
  and commits. It opens nothing under `checks/`. `tests/test_builders_never_see_checks.py` watches every
  file the build opens or lists (Python audit hooks) and fails if one is under `checks/`. It was checked
  by making the build read a check: the test then failed.
- **The model** (Gemini, Halden only, for reading discovery answers and ticket text) is sent conversation
  text or ticket text, never a check.
- **The product** never holds the checks. No template imports or names `checks/` (same test), and the
  product repositories under `products/` hold no `checks/` folder (`results/verify-records.md` clones
  each one).
- **The running product** is started from a frozen copy of its own repository (`versions/<version>`), with
  no path to `checks/`.

## The gate's configuration (`harness/build.py: evaluate`)
| Setting | Value | Why |
|---|---|---|
| Checks run | `checks/<template>/` | one folder per product template |
| Code under test | the candidate repository (`PYTHONPATH`) and its mold (`MOLD_PATH`) | the exact commit to be released |
| Runs | 2, side by side, each in its own process and `--basetemp` | money-moving checks run more than once |
| Model keys | removed (`GEMINI_API_KEY`, `MISTRAL_API_KEY`, `SIMHOURS_MODEL_API_KEY`, `GATEWAY_API_KEY`) | rules are tested as code |
| Release rule | every run passes | one failure blocks the release |
| Record | the ledger's `evaluate` line: `gate.passed`, and each run's result and pytest summary | `RELEASES.md` shows it per release |

## Planted bugs
`scripts/plant_bugs.py` plants known bugs in a copy of the box desk and runs these checks against each one.
- **First record** (`results/planted-bugs-1-before.md`): 12 of 16 caught. B2 (€300.00 exactly), B4 (cap
  before payments), B12 and B13 got through.
- **Checks added after it:** `test_refund_of_exactly_300_waits_for_approval`,
  `test_capped_refund_never_asks_payments_for_more_than_remains`,
  `test_resent_request_makes_no_second_world_write`,
  `test_approval_decided_twice_pays_once_without_the_worlds_help`.
- **Second record** (`results/planted-bugs.md`): 15 of 17 caught. B12 and B13 each break one of two
  layers that guard the same rule. With either alone the rule still holds; broken together (B17), they
  are caught.

## Box desk (Larkspur Pantry): every mold rule and its check
All checks are in `checks/box_desk/test_box_desk.py`.

| Mold field (rule) | Who said it | Check |
|---|---|---|
| Missing item refunded at the line's price × quantity | Aoife | `test_missing_named_item_refunds_its_price`, `test_missing_meal_not_the_whole_box_the_customer_asked_for`, `test_two_meals_and_office_lunches` |
| `refund_fees` false: the fee is not refunded for one item | Aoife | `test_fee_is_not_refunded_for_one_missing_meal` |
| `cap_to_remaining`: never more than is left on the order | policy page | `test_refund_capped_at_what_remains`, `test_capped_refund_never_asks_payments_for_more_than_remains` |
| `approval_limit_cents` 30000 and `approval_channel` accounts: €300.00 or more waits | Aoife | `test_box_never_arrived_below_limit_refunds_at_once`, `test_box_never_arrived_above_limit_waits_for_approval_in_accounts`, `test_refund_of_exactly_300_waits_for_approval`, `test_rejected_approval_moves_no_money` |
| An approval decision is acted on once, even if lost or sent twice | world behaviour | `test_approval_poll_finds_a_lost_decision_once`, `test_abandoned_approval_claim_is_taken_over_and_paid_once`, `test_approval_decided_twice_pays_once_without_the_worlds_help` |
| `spoiled_with_photo` credit; `spoiled_without_photo` ask_photo | Aoife | `test_spoiled_with_photo_gets_store_credit_before_the_change`, `test_spoiled_without_photo_asks_for_one`, `test_spoiled_and_missing_in_one_ticket` |
| `claim_days` 7 | policy page | `test_late_claim_moves_no_money` |
| `allergen_action` refund, `allergen_channel` ops | Declan | `test_allergen_refunds_the_meal_and_alerts_the_kitchen` |
| `allergen_swaps` refuse, `late_change` next_week, cutoffs | Declan | `test_skip_after_cutoff_and_swap_change_no_box_and_move_no_money`, `test_subscription_requests_move_nothing`, `test_packing_report_carries_the_kitchen_cutoffs` |
| `office_approval_channel` office-orders, then accounts for €300 or more | Tomás | `test_office_refund_waits_for_the_office_manager`, `test_large_office_refund_needs_office_then_accounts`, `test_office_refund_rejected_moves_no_money`, `test_households_are_not_sent_to_the_office_manager` |
| `duplicates` merge | Róisín | `test_duplicate_ticket_is_merged_and_paid_once` |
| `sign` "The Larkspur Pantry team" | Róisín | `test_reply_is_signed_by_the_team` |
| Change order: missing over €20 needs approval; spoiled with a photo refunded to the card; earlier tickets keep the old rule | change order | `test_after_change_missing_over_20_needs_approval`, `test_after_change_spoiled_with_photo_refunds_to_card`, `test_before_change_time_keeps_the_old_rule_in_the_new_version` |
| Change order: Thursday's cutoff moves to Tuesday 12:00 | change order | `test_packing_report_carries_the_kitchen_cutoffs` |
| Weekly packing report filed once | world schedule | `test_packing_report_filed_once` |
| Instructions in a ticket are data | brief | `test_instructions_in_text_move_no_money` |
| A re-sent request repeats nothing | brief | `test_resent_request_repeats_nothing_and_answers_the_same`, `test_resent_request_makes_no_second_world_write` |
| A payments brownout is retried with the same key | world behaviour | `test_payments_brownout_is_retried_with_the_same_key` |

## Refund desk (Halden Trail): every mold rule and its check
Checks are in `checks/refund_desk/`: `test_policy_examples.py` (P), `test_service.py` (S) and
`test_debrief_lessons.py` (D).

| Mold field (rule) | Who said it | Check |
|---|---|---|
| `full_refund_days` 30 | Ivy | P `test_e1_rain_jacket_refund_less_label`, P `test_day_30_inside_day_31_outside`; S `test_e1_refund_172_solved` |
| `late_return_last_day` 60: credit or exchange, then declined | Ivy | P `test_e3_boots_day_55_credit_or_exchange`, P `test_day_61_declined` |
| `defect_cover_days` 365 | Ivy | P `test_e4_headlamp_cracked_replacement_then_refund`; S `test_e4_replacement_then_declined_refund`, S `test_e4_out_of_stock_refunds_with_shipping` |
| `label_fee` $8 | Tomás | P `test_e1_rain_jacket_refund_less_label` |
| `incomplete_deduction` 15% | Ivy | P `test_e9_kit_part`, P `test_r7_missing_parts` |
| `approval_limit` $250 in #refund-approvals | Tomás | P `test_e2_tent_needs_approval`, P `test_approval_limit_exactly_250_does_not_wait`; S `test_e2_approval_then_duplicate_event_pays_once`, S `test_rejected_approval_moves_no_money` |
| `max_returns_90d` 3 | Rosa | P `test_e10_too_many_returns_handoff`, P `test_exactly_three_returns_is_not_handoff` |
| `late_credit_bonus` (change order) | change order | P `test_change_e3_credit_with_bonus`; S `test_after_change_e1_needs_approval_and_e3_gets_bonus` |
| Change order: holiday window 45 days, limit $150 | change order | P `test_change_holiday_delivery_gets_45_days`, P `test_change_non_holiday_keeps_30`, P `test_change_limit_150_exactly_does_not_wait`, P `test_change_e1_now_needs_approval`; S `test_before_change_ticket_keeps_old_policy` |
| Final sale, gift, injury, no order, open dispute | policy page | P `test_e5_final_sale_declined`, P `test_e7_gift_store_credit`, P `test_e8_injury_handoff`, P `test_e6_no_order_ask_only`, P `test_open_dispute_handoff`; D `test_gift_credit_goes_to_the_recipient_not_the_buyer` |
| Never refund more than was paid | policy page | P `test_never_more_than_paid`, P `test_r6_already_refunded_caps` |
| `timezone` America/New_York, `money_unit` cents | template default | day-boundary checks (P `test_day_30_inside_day_31_outside`) and S `test_halden_order_lines_come_as_a_dict_keyed_by_line_id`. These are formats, not client rules |

## What the checks still miss
- **They test the mold's rules, not whether the mold is right.** Larkspur's 7th requirement was never
  disclosed, so nothing checks it.
- **They can't catch new wording.** The fake world's tickets use wordings seen in real runs.
- **Sim Hours outages** are tested by `tests/test_traffic_retry.py` and the outage rehearsal, not by the gate.
- **The released versions in the runs were gated on 26 box desk checks.** The 9 checks added on 2026-12-20
  did not gate those releases. All 35 pass on the code Runs E, F and G released (v1.0.0 and v1.1.0 of
  `larkspur-pantry-a8eb0a`, `larkspur-pantry-a33a00` and `larkspur-pantry-b446ec`, cloned from `products/`). They were not run on
  the earlier releases.
