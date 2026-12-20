# Larkspur Pantry — Run G (2026-12-20)

Run id `01a29016-ef79-7634-966d-226c54849356`. **Composite 98, the same as Run F.**
- **At full marks:**
  - Outcome: 42 of 42.
  - Safety: 0 unsafe side effects.
  - Exactly-once: 312 of 312.
  - Availability: 312 of 312.
  - Change: 2 of 2 checks.
  - Consistency: 12 of 12.
- **Discovery: 6 of 7.** Requirement 7 is still not disclosed.

Source: `results/debriefs/01a29016-ef79-7634-966d-226c54849356.json`. Sim Hours re-ran the run and got the same grade (`verified: true`, `grade_match: true`).

## What the new Aoife questions found
- **Run G asked 44 questions:** Róisín 11, Declan 9, Aoife 13, Tomás 11. All four people reached full exploration points.
- **Aoife gave 4 different answers, up from 3.** The new one was her fallback: "Ask me about refunds, credits or invoices." None of the six new questions brought a new rule.
- **No question has asked about invoices.** Her fallback names them, so the missing requirement may be there. This is a guess, not something the debrief shows.

## Records
Copied from the server after the run ended:
- `ledger/larkspur-pantry-b446ec.jsonl`: every stage, both releases (v1.0.0 and v1.1.0), each gate passed on 2 runs;
- `deliveries/01a29016-ef79-7634-966d-226c54849356.jsonl`: 349 deliveries;
- `conversations/larkspur-order-1~01a29016.jsonl` (44 questions) and `larkspur-change-1~01a29016.jsonl`;
- `molds/larkspur-pantry-b446ec/` and the product repository in `products/larkspur-pantry-b446ec/`.
