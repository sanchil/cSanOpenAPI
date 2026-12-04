# TASK 47: EXIT 7, IMA stack against the trade (review, not implemented)

**Date:** 2026-12-03.

**Base:** `s10_guard`.

**Data:** USDJPY, `logs/bars/4_M1_2026-10-02_2026-12-03.csv` (60 days).

**Replay assumptions:**
- decision on the closed bar, fill at the next open
- costs 0.3 p + 0.70 USD per trade
- mtm includes the open trade

**Rule:** close a BUY when fast < medium < slow (all three IMAs stacked down). Close a SELL when fast > medium > slow.

**Variants:**
- three IMA (SMMA) sets: 5/14/30, 30/60/120, 60/120/240
- each set plain, loss only (only while the trade is negative), and + gate (also no entry while the stack is against the entry side)

## Replay (mtm USD; trades)

| variant | M1 | M5 | M15 |
|---|---|---|---|
| `s10_guard` | **+297.26** (220) | **−27.42** (87) | **−124.02** (38) |
| 5/14/30 | −2381.67 (2482) | −917.41 (702) | −489.00 (241) |
| 5/14/30 loss only | −2365.42 | −898.91 | −491.79 |
| 5/14/30 + gate | −2273.58 | −873.68 | −468.63 |
| 30/60/120 | −2030.75 (1852) | −815.87 (545) | −347.47 (208) |
| 30/60/120 loss only | −1882.21 | −782.91 | −354.61 |
| 30/60/120 + gate | −1325.34 (1068) | −695.15 (320) | −221.27 (111) |
| 60/120/240 | −1742.64 (1587) | −571.60 (512) | −574.88 (185) |
| 60/120/240 loss only | −1516.42 | −527.03 | −591.16 |
| 60/120/240 + gate | −991.39 (765) | −417.09 (256) | −447.35 (103) |

## Findings

1. **Every variant loses far more than no exit, on every timeframe.**
2. **A full stack against the trade is common on these timeframes.**
   - On M1 it fires 111–1000 times in 60 days, even on 60/120/240.
   - On M1, IMA240 is only 4 hours, and the stack flips with ordinary pullbacks.
3. **"Loss only" changes little.** The stack is against the trade almost only when the trade is already losing.
4. **The gate (no entry against the stack) is the best version in every set, but still far below baseline.**
   - Best: 60/120/240 + gate on M1 (−991 USD) and 30/60/120 + gate on M15 (−221 USD).
   - The gate cuts re-entry churn, but each exit still realises a pullback loss that `s10_guard` would have recovered.
5. **Same pattern as EXIT 4 / 5, the MA-cross exit, the TASK 45 proposal and EXIT 6.** With these entries and no loss close, early-negative trades are mostly normal pullbacks.

## Verdict

**Don't implement EXIT 7.**

The only roughly neutral bottom net found so far is a very wide ATR stop:
- 40 × ATR on M1
- 20 × ATR on M5 / M15

See the TASK 44 review §6.

Prototype: `/tmp/claude-1000/-home-azure-spaces-cTrader-cSanOpenAPI/a9d30550-44e0-46dd-bf79-2a10f1db0b88/scratchpad/t47.py <minutes> <bars.csv>` (scratch).
