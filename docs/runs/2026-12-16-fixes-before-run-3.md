# Fixes before Halden run 3 (16 Dec 2026)

Found by comparing behaviour (not code) with another harness that scored 94, and checked against our
run-1 debrief. Each fix has a test and a rehearsal check.

| # | Gap | Fix | Where | Pinned by |
|---|---|---|---|---|
| 1 | Gift store credit went to the buyer (R8; our TK-126 wrong) | Credit goes to the ticket's customer (the recipient) on gift orders; the returns count uses the ticket's customer ("customer id, as on the ticket") | `service.py` `credit_to`, `_credit_to` | `test_gift_credit_goes_to_the_recipient_not_the_buyer`, rehearsal check |
| 2 | Rejected approval: note + hand-off but no reply (our TK-125 wrong) | Reply to the customer, then `with_person` | `service.py` `_decided` | `test_rejected_approval_replies_and_hands_to_a_person_without_paying` |
| 3 | Approvals relied on the webhook alone | The product polls `teamchat_get_approval` every 20 s for tickets still waiting; shares the webhook's event key, so one decision acts once. An approval whose handling fails mid-way is released so the poll can finish it | `service.py` `poll_approvals`, `server.py`, `state.py`, `worldapi.py` | `test_poll_*`, `test_approval_that_fails_midway_*`, rehearsal: T-C1 rejected with no webhook |
| 4 | A re-sent request first answered `deferred` got `deferred` again | The harness returns the finished result (background result, or served again; safe because the product keys every side effect) | `harness/traffic.py` `_finished` | `test_resent_deferred_request_gets_the_finished_result`, rehearsal check |
| 5 | Keyword reader: "pan back, keeping the pot" refunded the whole kit | A part named only as kept (or "without") is not the returned part; the model prompt says the same | `reader.py` `_kept` | `test_a_kept_kit_part_is_not_the_one_returned` |
| 6 | A repeat with the same webhook-id replayed the first JSON-RPC id | The replayed answer carries the repeat's own id | `harness/app.py` `_with_rpc_id` | `test_replayed_answer_carries_the_repeats_own_jsonrpc_id` |

Results: tests 29/29, held-out checks 68/68, two-run rehearsal all checks PASS (with Gemini and with no
model at all), Docker image rebuilt.

Not changed: a change order still goes live after a short build (10-40 s), so a ticket arriving in that
gap follows the old rules.
