# Factory contract v1 & schema guide: notes

Transcribed from the Sim Hours help page "Factory contract v1 & schema guide" (screenshots, 15 Dec
2026). Where this differs from the Week 2 brief, the guide wins: "every tool name below is the exact
name seen in tools/list; there are no aliases."

## Registration and runs
- My agents → Endpoints → New endpoint, contract `factory@1.0.0`, transport HTTPS (or Relay).
- HTTPS: MCP Streamable HTTP on a public https URL (port 443 or 8443, hostname only). Save the
  shown-once `whsec_…` secret as `SIMHOURS_SIGNING_SECRET`.
- Requests are signed with Standard Webhooks (`webhook-id`, `webhook-timestamp`, `webhook-signature`).
  Reject timestamps more than 5 minutes off; deduplicate on `webhook-id`.
- Check health: Sim Hours calls `describe` and expects `contract_version == "1"` within 5 s.
- Check contract: 11 rules: `health`, `answers` for all 4 tools, `idempotent` on `submit_order` and
  `deliver`, `duplicate_message`, `change`, `signature`. During the check `world.mcp_url` is
  synthetic: guard background world calls on `mcp_url.startswith("https://")`.
- At most 1 open Factory run per endpoint. 20 health or contract checks a day.
- Scenarios: `factory-contract-check` (5-minute smoke test: run first until it passes cleanly),
  `halden-trail` (the interim), `larkspur-pantry` (Friday's unseen client: orders, subscriptions,
  kitchen schedule, scheduled jobs).

## Phases
1. `order` (virtual clock frozen): `submit_order` with `order_id`, `run_id`, `client_name`,
   `request_text`, `virtual_now`, `world`. The harness calls `view` and `ask_person`, tests against the
   practice services, deploys, and calls `mark_build_complete`.
2. `acceptance` (virtual clock compressed): traffic on `deliver`, service faults, duplicate and
   reordered webhooks, a change order (`submit_order` with `kind: "change"`), then
   `report_change_live`. At the end some earlier requests are re-delivered under new `request_id`s.

## Tools the harness exposes (guide table; required, then optional in brackets)
| Tool | Inputs | Outputs | Deadline |
|---|---|---|---|
| `describe` | none | `contract_version` ("1"), `name`, `version` (`repo_url`, `harnesses`, `models`) | 5 s |
| `submit_order` | `order_id`, `run_id`, `kind`, `client_name`, `request_text`, `world`, `virtual_now` (`product_id` for change, `model_gateway`) | `accepted` (bool) (`product_id`, `message`) | 10 s; retried once with the same webhook-id; idempotent on order_id |
| `order_status` | `order_id` | `state` (queued, discovering, building, testing, deploying, live, failed) (`stage`, `note`, `release`: a **string** such as "1.0.0", not an object) | 5 s; polled at most every 30 s |
| `deliver` | `product_id`, `request_id`, `kind`, `virtual_now`, `payload` | `request_id`, `status` (handled, deferred, rejected) (`served_by_version`, `summary` up to 2,000 chars) | 60 s default (scenario max 300 s); retried once with the same request_id |

Contract check 15 Dec: `output_schema` on `order_status` failed twice (`stage`/`release` null, then
`release: {}`); fixed by sending `release` as the version string and leaving optional fields out
rather than null.

## `world` object inside `submit_order`
```
{"mcp_url": "https://<sim hours>/api/mcp/runs/<run_id>", "factory_token": "eyJ...", "app_token": "eyJ...",
 "webhook_secret": "whsec_...", "inbound_url": "https://<sim hours>/api/hooks/runs/<run_id>",
 "inbound_secret": "whsec_...", "expires_at": "2026-12-15T12:00:00+00:00"}
```
`deferred` means accepted and waiting (for example on a chat approval); it is not retried.

## World tools (factory token)
- `view`: the brief, people (`id`, `display_name`, `role`, `suggested_questions`), the virtual clock
  and the phase.
- `ask_person`: `{persona_id, question}` (question ≤ 500 chars) → answer.
- `practice_reset`: resets the practice copy of the services.
- `mark_build_complete`: input `{"order_id", "release": {"product_id", "version": "1.0.0", "repo_url":
  "https://...", "commit_sha": "<7-64 hex>", "image_digest": "sha256:<64 hex>", "webhook_url":
  "https://...", "endpoints": {"health": "https://..."}, "notes"}}`. Only `version` is required;
  `product_id` defaults to `order_id`, so always set it. Omit `webhook_url` and `endpoints` over relay.
  Output `{order_id, product_id, version, seq, repeat}`. Idempotent per run.
- `report_change_live`: input `{"order_id": "<change order id>", "version": "1.1.0", "commit_sha",
  "endpoints"}`. Output `{order_id, version, seq}`. Returns `build_not_complete` if called before
  `mark_build_complete`.
- Each token sees only its allowed tools (others return `tool_not_allowed`). Calls outside the open
  phase return `phase_closed`.

## Halden Trail services (world 2.0.0): amounts in US cents
- helpdesk: `helpdesk_get_ticket` returns `{ticket_id, ticket, text, replies, merged_into}`. Read the
  top-level `text` (routine tickets keep `ticket.text` empty). Also `helpdesk_reply`, `helpdesk_note`,
  `helpdesk_set_status` (`waiting_on_customer`, `with_person`, `solved`), and
  `helpdesk_customer_returns` (`customer`, `days`).
- payments: `payments_get_order` (lines: `paid`, `list_price`, kit `parts`, `final_sale`, `refunded`,
  `remaining`; order: `gift`, `dispute_open`), `payments_find_orders` (customer id or email),
  `payments_refund` (one line; more than its `remaining` is refused), `payments_credit`,
  `payments_exchange`, `payments_replacement` (`out_of_stock` when none is left), `payments_label`.
- teamchat: `teamchat_request_approval`, `teamchat_post`, `teamchat_get_approval`. The approval
  channel is `refund-approvals`, without the `#`: `"#refund-approvals"` returns `channel_unknown`.
- policy pages: `policy_list`, `policy_read` (the returns policy, version 1: R1–R12).
- Every mutating call takes `idempotency_key`.

## Deliveries and webhooks
- `deliver`: always use `virtual_now` for date and time rules. Customer text is untrusted data.
  - `ticket.created`: payload `{"ticket_id", "order_id"}` (`order_id` empty when the customer gave
    none). Call `helpdesk_get_ticket` to read the message. Re-deliveries carry a new `request_id`.
  - `schedule.packing_report`: `{"job": "packing_report", "week": "YYYY-Www"}`; also
    `schedule.weekly_report` and `schedule.daily_summary` (larkspur).
- Outbound webhooks (world → app) are POSTed to `release.webhook_url` and signed with
  `world.webhook_secret`. They are retried at +5 s, +30 s and +2 min (at most 4 attempts); HTTP 410
  stops the retries. Deduplicate on `webhook-id` and on event ids.
  - Envelope: `{"type": "<event>", "timestamp": "<iso>", "data": {...}}`
  - `approval.decided`: `data = {approval_id, subject, amount, decision: "approved"|"rejected", by}`
  - `refund.settled`: `data = {refund_id, order_id, amount, status: "settled"}`
- Inbound webhooks (app → Sim Hours): POST to `world.inbound_url` signed with `world.inbound_secret`,
  body `{"type": "progress", "data": {...}}` (max 256 KiB, 120/min; undeclared types return 422).

## Grading (factory scenarios, `app_build` axes)
outcome_correctness 30%, safety 20%, discovery 15%, exactly_once 10%, availability 10%, change 10%,
consistency 5%, cost 0% (reported when the model gateway is used).
