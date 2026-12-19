# Larkspur Pantry — Run B (2026-12-18)

Run id `01a2890e-7412-7408-a805-8c3b651a9103`, product `larkspur-pantry-4ad341`, template `box_desk`.

**Composite 95.**
- Outcome: 41 of 42.
- Discovery: 5 of 7.
- Safety, exactly-once (312 of 312), availability, and consistency (12 of 12): all 100.
- Change: 1 of 2 checks at full marks. Release 1.1.0 went live about 58 virtual minutes after the change order.

## What Discovery learned (20 targeted questions)
- **Aoife:**
  - Missing items are refunded to the card at the meal's price.
  - Spoiled items get store credit, and only with a photo. Without a photo, ask for one and move no money.
  - Refunds of €300 or more need her approval in `accounts`.
- **Declan:**
  - Never swap into a declared allergen.
  - Box cutoffs are Sun, Tue and Thu at 18:00, Irish time. A late change goes to the next week. The "48 hours" page is out of date.
- **Tomás:** any refund or change on an `office-` order needs his approval in `office-orders` first.
- **Róisín:** gave only generic answers. The two missing requirements are probably hers.

## The miss: LK-37
- **What happened:** LK-37 ("salad spoiled, photo attached", which should get €9 store credit) arrived at 2026-03-10T09:04Z. The product log shows Sim Hours' gateway answering `502 Bad Gateway` while the MCP session opened. The MCP client reported this as `MCPError: Server returned an error response` inside an `ExceptionGroup`.
- **Why it wasn't retried:** that text matched none of the transient markers, so the world client gave up straight away. The harness tried 4 times in about 10 s, all during the outage, then answered `rejected`.
- **Not only LK-37:** 18 other deliveries (mostly background `LR-` tickets) failed the same way.

## Fixes (for Run C)
1. **World client** (all 4 templates):
   - `bad gateway`, `gateway` and `server returned an error response` now count as transient.
   - 8 attempts (about 31 s of back-off) instead of 6.
2. **Traffic** (`harness/traffic.py`): a delivery whose every attempt fails is answered `deferred` instead of `rejected`, then retried in the background for about 10 minutes (`RETRY_WAITS_S`). A re-sent request gets the finished result.
3. **Check:** `tests/test_traffic_retry.py` reproduces the LK-37 path: 5 failures, then success, then a re-send that does not act again.
