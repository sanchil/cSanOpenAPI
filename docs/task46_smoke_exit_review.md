# TASK 46: EXIT 6 "smoke test" (close if negative after 5 / 10 bars) — review, not implemented

Date: 2026-12-03. Base: `s10_guard`.

**Data and costs:** USDJPY, `logs/bars/4_M1_2026-10-02_2026-12-03.csv` (60 days).
- Decision on the closed bar, fill at the next open.
- Costs: 0.3 p + 0.70 USD per trade.
- mtm includes the open trade.

**Variants:**
- **once at bar N:** a single check on the N-th bar in the trade; a negative trade closes.
- **from bar N:** checked on every bar from N on; any negative bar closes.

## Replay (mtm USD, trades)

| variant | M1 | M5 | M15 |
|---|---|---|---|
| `s10_guard` | **+297.26** (220) | **−27.42** (87) | **−124.02** (38) |
| once at bar 5 | −252.27 (551) | −649.87 (606) | −593.00 (378) |
| once at bar 10 | −164.98 (535) | −571.53 (717) | −719.68 (314) |
| once at bar 20 | −377.73 (689) | −739.07 (608) | −294.16 (256) |
| from bar 5 | −4520.64 (5201) | −1133.01 (1162) | −726.05 (409) |
| from bar 10 | −3572.92 (4093) | −952.59 (938) | −694.12 (316) |

## What the smoke test would cut (`s10_guard` closed trades)

| TF | negative at bar 5 → later a win | negative at bar 10 → later a win | negative at bar 20 → later a win |
|---|---|---|---|
| M1 | 119 (54 %) → **96 %** | 99 (45 %) → **96 %** | 91 (42 %) → **98 %** |
| M5 | 37 (43 %) → 76 % | 25 (29 %) → 80 % | 21 (24 %) → 81 % |
| M15 | 17 (46 %) → 65 % | 11 (30 %) → 82 % | 7 (19 %) → 86 % |

## Findings

1. **About half of all trades are negative at bar 5 or 10, and most of them end as wins:** 96 % on M1, 76–86 % on M5 / M15.
   - A smoke test turns these into realised losses.
   - The candle vote then re-enters at once: 2.5–25 × more trades.
   - Costs (≈ 1.4 p per trade) swamp the result.
2. **The one-time check is less harmful than the running check but still loses on every timeframe.** The running check behaves like a 0 p stop after N bars.
3. **It doesn't remove the deep losers either.**
   - The worst trade on M1 once-at-5 is −118 p: a trade positive at bar 5 that later fell.
   - On M5 once-at-5 / once-at-20 the same Oct 30 SELL is still stuck, at −216 / −130 p.
4. **Same pattern as every other loss cover so far** (TASK 38 / 44 §6–7 / 45): with these entries and no loss close, early-negative trades are mostly normal pullbacks.

## Verdict

**Don't implement EXIT 6.** The only roughly neutral bottom net found so far is a very wide ATR stop (40 × ATR on M1, 20 × ATR on M5 / M15; TASK 44 review §6).

Prototype: `/tmp/claude-1000/-home-azure-spaces-cTrader-cSanOpenAPI/a9d30550-44e0-46dd-bf79-2a10f1db0b88/scratchpad/t46.py <minutes> <bars.csv>` (scratch).
