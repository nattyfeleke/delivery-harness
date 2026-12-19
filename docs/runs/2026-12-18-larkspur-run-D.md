# Larkspur Pantry — Run D (2026-12-18, 21:10 UTC)

Run id `01a28afe-6b44-7656-944b-b30fabc47ae0`. **No score.** The run was "abandoned": it never reached acceptance.

## What happened
- **21:10:59 UTC:** Sim Hours submitted the order, and the harness accepted it. That was the only endpoint call in the whole run.
- **From 21:13 UTC:** every harness call to Sim Hours' world API (`/api/mcp`) got `504 Gateway Time-out`, each after about 2 minutes. That covered the tool list and `world_brief`, 27 times in a row.
- **21:31 UTC:** the world client gave up after 8 attempts (about 18 minutes), and the order failed in `discover`.
- **Sim Hours' side:** it never polled the order again. The run closed at 23:16 UTC, after its 2-hour token expired at 23:10.

The outage was on Sim Hours' side; the end of Run C showed the same 504s.
- **But our harness gave up too early.** It had 2 hours and used 18 minutes.
- **And it had a latent bug that would have failed it anyway:**
  - The tool list was fetched once, when the order arrived. When that call failed, every later call fell back to the guessed name `world_brief`.
  - The real name is `view`, so the world refused the call ("tool_not_allowed") even after it was back.

## Fixes
1. **Patient discovery.** The brief, the policy pages and each question are retried with growing pauses (15 s, doubling up to 2 min) until 55 minutes after the order arrived (`PATIENCE_S`, `harness/orders.py`).
   - The order's status says "waiting for Sim Hours" meanwhile.
   - A question already answered before a retry is not asked again.
   - The 60-question cap is never retried.
2. **Tool names.** `Conversation._ensure_tools` fetches the tool list before any call that needs a tool name. While the world is unreachable it raises, so the retry tries again, instead of guessing a name.
3. **Test.** `scripts/fake_larkspur.py` takes `FAKE_OUTAGE_S=N`, which answers 504 to every MCP call for the first N seconds. The full rehearsal is run with a 90-second outage at the start.
