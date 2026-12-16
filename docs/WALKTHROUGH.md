# Walkthrough: one delivery, the change order, and what Friday needs

For the interview. File references point at the code that does each step. After a real run,
replace the example ids with ones from `deliveries/<run_id>.jsonl` and `ledger/<product_id>.jsonl`.

## 1. How the product got built (before the shift)

1. Sim Hours calls `submit_order` (`harness/frontdoor.py`). `SignatureGate` (`harness/app.py`) first
   checks `Authorization: Bearer <secret>` and recomputes the HMAC-SHA256 of `"<t>.<raw body>"`,
   refusing a call older than 5 minutes. The order is stored once by `order_id` (`harness/store.py`)
   and answered at once; the stage loop runs in the background (`harness/orders.py`).
2. **discover**: `world_brief`, then the planned questions to each person by role
   (`harness/discovery.py`). Every question and answer goes to `conversations/<order_id>.jsonl`.
3. **mold**: policy values start from the template's defaults; a value is replaced only if a
   person stated it, and every value records its source (answer or default). Saved as `mold.json`.
4. **implement**: the refund desk template is copied into the product's own git repo with the
   mold and committed by the harness's identity; the message names the issue and the run (`harness/build.py`).
5. **evaluate (the gate)**: the held-out checks in `checks/refund_desk/` (E1–E10, the edges, the
   change examples, approvals, duplicates, 503s, hidden instructions) run twice against the
   candidate's code and mold. They are never copied into the product repo. Fail = no release.
6. **deploy**: the version starts as its own process on a free port; once `/healthz` is ready it
   becomes the live version.
7. **release**: `mark_build_complete` with the release record; written to `releases/releases.jsonl`.
   Every stage above is one line in `ledger/<product_id>.jsonl`.

## 2. One delivery end to end (E2, the $420 tent)

1. Sim Hours calls `deliver` with `kind=ticket.created`, a new `request_id`, `virtual_now` and the ticket id.
2. The Standard Webhooks signature (`webhook-id`, `webhook-timestamp`, `webhook-signature`) is checked
   against `SIMHOURS_SIGNING_SECRET`; a repeated `webhook-id` gets the first answer (`harness/app.py`).
3. `Traffic.deliver` (`harness/traffic.py`): the `request_id` is new, so it is recorded and passed
   to the product's **live version** over HTTP (`POST /deliver`). It notes which version it routed to.
4. In the product (`templates/refund_desk/refund_desk/service.py`):
   - `helpdesk_get_ticket` reads the ticket (retried on 503).
   - The order is found by its number (R9), via `payments_get_order`: $420, delivered Nov 28.
   - The model reads **only what the customer wants** (`reader.py`): the item, unused, wants a refund.
     The text is wrapped as data and the model has no tools.
   - `policy.decide` (plain code, `policy.py`): day 16, so R1; $420 less the $8 label (R5) = $412;
     above $250, so R10.
   - `teamchat_request_approval` on `refund-approvals` (no `#`, as the guide says) with key `T:approval`,
     plus an internal note.
     The decision is saved in the product's state.
5. The answer `deferred` goes back through the traffic channel, which stores it as the answer for that
   `request_id` and writes a line to `deliveries/<run_id>.jsonl` (version, status, latency).
6. About 20 virtual minutes later Tomás decides. Sim Hours POSTs an `approval.decided` webhook to the
   `webhook_url` the release named (`https://<tunnel>/hooks/<product_id>`), signed with the run's
   `world.webhook_secret` (`harness/app.py`, route `hooks`). The harness checks the signature, skips a
   `webhook-id` it has already seen, and passes the event through the traffic channel to the live
   version. The product carries out the saved decision: `payments_label`, then `payments_refund` of 41200
   cents with key `T:L1:all:refund`, a reply naming R1, R5 and R10 and signed "Halden Trail Support",
   then the status `solved`.
7. The same decision arrives again, possibly under a new `webhook-id`. The approval id is already
   claimed (`approval:<id>`) and the ticket is no longer awaiting approval, so nothing is done. Even if
   it got through, the effect key and the world's idempotency key would stop a second refund.
8. If Sim Hours re-sends the same `request_id`, the traffic channel returns the stored first answer
   without calling the product.

## 3. What happened on the change order

1. `submit_order` arrives with `kind=change` and the same `product_id`.
2. **mold**: the change text is read twice, by a plain-code parser and by a model, and the parser's
   reading wins on any disagreement (logged). This gives policy version 2: holiday window Nov 15–Dec 31
   with 45 days, a 10% late-credit bonus, and a $150 limit. It is effective from the change order's
   `virtual_now`, and appended to the mold so policy 1 is still there.
3. **implement** v1.1.0 (a new commit), then **evaluate**: the same held-out checks plus the change
   checks (an E1-like ticket now needs approval for $172; an E3-like one is offered $167.20).
4. **deploy**: v1.1.0 starts **beside** v1.0.0. When it is healthy, the live pointer switches in one
   database transaction. New deliveries go to v1.1.0. Deliveries already inside v1.0.0 finish there,
   because the traffic channel counts in-flight requests per version, and v1.0.0 is stopped only
   after it has drained.
5. `report_change_live` is sent with the version and commit.
6. Both versions share the product's state, so an approval for a pre-change ticket is carried out
   by v1.1.0 with the decision saved under policy 1. Tickets opened before the change keep the old
   policy, and tickets opened after it get the new one (`RefundDesk.policy_for`).

## 4. What the harness needs by Friday that it does not have now

- **A builder that writes code.** The implement stage instantiates a template that was written
  ahead of time for refund desks. Friday's client needs a different app, so this stage must drive a
  coding agent on a model, with the route logged per stage.
- **Open discovery.** The questions are planned from role keywords for a refund desk. Friday needs
  questions planned by a model from the brief, follow-up questions, and a general mold, not only
  policy numbers.
- **Checks written by an examiner.** The checks were written from the brief ahead of time. Friday's
  checks must be written from the client's rules by an examiner on a different model from the
  builder, kept out of the builder's reach, with mutation testing to show they catch planted bugs.
- **A hosted home per product.** Product repos and issues are local git for now; they need a GitHub
  App identity, real issues, and pushes.
- **The sandbox image.** A linux/amd64 container that serves on `$PORT`, uses the `SIMHOURS_MODEL_*`
  gateway within budget, and pushes to `SIMHOURS_GIT_REMOTE`.
- **Work that is not a customer message.** Friday's shift has `schedule.*` jobs, which the refund
  desk only acknowledges.
