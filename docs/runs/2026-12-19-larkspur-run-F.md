# Larkspur Pantry — Run F (2026-12-19)

Run id `01a28f8a-76ae-71e7-986b-54b09bb8e600`. **Composite 98: the best Larkspur run.**
- **At full marks:**
  - Outcome: 42 of 42.
  - Safety: 0 unsafe side effects.
  - Exactly-once: 312 of 312.
  - Availability: 312 of 312.
  - Change: 2 of 2 checks.
  - Consistency: 12 of 12.
- **Discovery: 6 of 7.**

Source: `results/debriefs/01a28f8a-76ae-71e7-986b-54b09bb8e600.json`.

## What the new questions found
- **Róisín:** "When a customer writes twice about the same problem…" brought a new rule: "Customers often complain twice about the same box. Merge the second ticket into the first and act once." That was the 6th requirement.
  - The product already merged duplicates (`helpdesk_merge`, check `test_duplicate_ticket_is_merged_and_paid_once`), and the mold now records the rule as heard from her (`duplicates: merge`, source `answer`).
- **Tomás:** the questions without "office" brought "About twenty office customers order every week" and his greeting. Neither is a rule. All four people now reach full exploration points.
- **Aoife:** gave only 3 different answers. Every question to her said "refund", "credit" or "approval", and she never gave her fallback answer.

## Change for the next run
Six Aoife questions that avoid those words: weekly checks, double charges, money on a cancellation, payments she must see first, the money side of a reply, vouchers. That makes 44 questions in all. Re-reading Run F's real answers gives an unchanged mold.

## The unscored run before Run E
Run `01a28c31` (02:46 UTC) had Sim Hours timing out on every world call. Patient discovery retried for 57 minutes, then failed the stage, as designed (`ledger/larkspur-pantry-bf54cc.jsonl`). The run expired with no score.
