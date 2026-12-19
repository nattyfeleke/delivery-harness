# Larkspur Pantry — Run C (2026-12-18)

Run id `01a28a1e-8e1a-75ff-bb58-0e32212d1a47`. **Composite 92** (Run B: 95).
- Outcome: 38 of 42.
- Discovery: 5 of 7.
- Change: 1 of 2 checks at full marks.
- Safety, exactly-once (312 of 312), availability (312 of 312) and consistency (12 of 12): all 100.
- Cost: not measured, because no model was used, and not counted in the composite.

## LK-37 is fixed
LK-37 was credited €9 at Tue 09:00, as it should be. This is the Run B fix (gateway errors retried).

## The four misses: LK-34, LK-35, LK-39, LK-40 (all after the change order)
**Cause: Sim Hours' world API was overloaded at the end of the run, not a fault in our product.**
The product log (`larkspur-pantry-b1b4f7/logs/1.1.0.log`) shows:
- **From 17:55 UTC:** world calls slowed to several seconds each.
- **From 17:58 UTC:** about half the calls got `504 Gateway Time-out`.
- **At about 18:05 UTC:** the run ended in the middle of this.
- **After the end:** every call got 504 until 18:29, because the run's world had closed.
- **The four tickets:**
  - They arrived between 17:57 and 18:01 UTC.
  - Each one retried for the full 50 s guard and was answered `deferred`, with background retries.
  - None of the retries got through before the run closed.
  - LK-39 managed `helpdesk_get_ticket`, then `orders_get` failed.
- **What was fine:** the product never crashed, and the harness log has no errors.

**Lesson:** start a run when Sim Hours is quiet. Friday 18:00 UTC was probably the whole cohort running at once.

**Also added: a watchdog.** It was built while the cause was still unknown, and is worth keeping.
- When a delivery cannot reach the live version and its process has exited, the harness restarts the same version, with the same frozen code and data, and routes to its new port (`Fleet.revive`, `Traffic._revive`).
- Tested two ways: a unit test, and a real kill-and-restart of a built box_desk version.

## Discovery
The debrief's exploration timeline shows how questions are scored:
- **Repeats score nothing.** A question whose answer was already heard counts as a `near_repeat` and earns 0.
- **Points per person:** Róisín 10000 and Aoife 10000 (3 facts each), Declan 8500 (2 of 3), Tomás 6000 (1 of 3).
- **Where the two missing requirements are:** most likely with Declan and Tomás.

**What we changed:**
- **Questions:** 12 different topics for Declan and 11 for Tomás. That makes 36 questions; the limit is 60 per order.
- **Róisín's new rule:** "Sign replies 'The Larkspur Pantry team' and keep them short and warm."
  - The mold missed it, because its pattern only knew "sign off as …". The pattern is now wider.
  - The sign-off is now also the default.
