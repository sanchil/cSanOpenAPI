# TASK 39 — Flat-zone entry gate for Exit 5: review

Date: 2026-12-03. Status: **review only, nothing implemented.**

## 1. The proposal

- Fast and mid IMA (SMMA) slopes both in their no-trade zones (Exit 5's Condition C: |fast| < 0.05, |mid| < 0.2 pips/bar) → CLOSE / NOTRADE.
- Never open a trade while that CLOSE is on: before an entry, the close condition must be NOSIG.
- Question: does this improve Exit 5 (TASK 38)?

Two readings were tested as entry gates:
- **gate C:** no entry while the slopes are in the flat zone (C true).
- **gate full:** no entry while the full Exit 5 CLOSE (A/B and C) would already fire for the intended side.

Both were added to Strategy_10 + Exit 5. "gate C only" adds the gate to today's Strategy_10 without Exit 5. Setup as in TASK 38: SMMA slopes over 5 bars, USDJPY 2026-10-07..21, net of 0.3 pip + 0.70 USD per trade, mtm includes the open trade.

## 2. Replay

| TF | variant (IMA 14/30/60 unless noted) | trades | mtm USD | maxDD p | worst MAE p |
|---|---|---|---|---|---|
| M1 | s10_guard (current) | 40 | **+35.17** | −112.3 | −110.2 |
| M1 | Exit 5 | 600 | −471.47 | −99.5 | −54.7 |
| M1 | Exit 5 + gate C | 519 | −399.83 | −88.6 | −54.7 |
| M1 | Exit 5 + gate full | 569 | −438.69 | −94.6 | −54.7 |
| M1 | gate C only | 12 | −22.20 | −133.4 | −129.5 |
| M1 | Exit 5 (depth 15) + gate C | 250 | −181.65 | −128.5 | −58.5 |
| M5 | s10_guard (current) | 40 | +75.37 | −86.0 | −82.9 |
| M5 | Exit 5 | 137 | −14.69 | −87.3 | −78.1 |
| M5 | Exit 5 + gate C | 122 | −14.06 | −94.1 | −78.1 |
| M5 | Exit 5 + gate full | 133 | −17.59 | −87.3 | −78.1 |
| M5 | gate C only | 41 | **+78.53** | −86.0 | −82.9 |
| M5 | Exit 5 (depth 15) + gate C | 110 | +62.83 | −82.0 | −78.1 |
| M15 | s10_guard (current) | 8 | −17.57 | −129.8 | −120.5 |
| M15 | Exit 5 + gate C | 44 | −19.54 | −99.3 | −83.6 |
| M15 | Exit 5 (depth 15) + gate C | 39 | −6.03 | −104.5 | −75.5 |

With IMA 5/14/30, gate C and gate full change at most 2–24 trades of 130–630, and the gate alone is identical to `s10_guard` on M5 and M15.

## 3. Findings

1. **The gate barely changes Exit 5.** On M5 and M15 it blocks 0–15 of 130 entries; on M1 it removes 13 % of trades and some loss, but Exit 5 + gate still loses about 400 USD. "Gate full" blocks even less.
2. **Why:** the entry signal (candle vote, both scores ≥ 0.6) already needs a few bars of directional bodies, so the fast SMMA is rarely flat at entry. Exit 5's losses don't come from entering flat markets. They come from **after** entry: the trade falls, the fall stalls below the slow IMA, Exit 5 cuts it near the bottom, and the entry signal re-enters once price moves again. By then the slopes are no longer flat, so the gate lets the re-entry through.
3. **The gate on its own is close to neutral:**
   - **M5:** +78.53 against +75.37, one more trade.
   - **M15:** identical.
   - **M1 with IMA 14/30/60:** blocks 28 of 40 entries, and the remaining 12 trades hold longer and lose (−22.20). It skips flat markets, but at the 0.05/0.2 zones it also skips good entries.
4. **"Flat → CLOSE" for open trades** (the first sentence of the task, without A/B) is the same idea as TASK 34's Exit 2 (sideways slope → CLOSE), which also lost in replay (`docs/task34_exit_review.md`). Flat closes on M1/M5 cut trades in exactly the zigzag phases where they later recover.
5. **The best combination found so far** is Exit 5 with a 15-pip depth gate plus gate C on M5 (+62.83, worst MAE −78). That is still below `s10_guard` (+75.37) and shows the same sensitivity to the depth value as in TASK 38.

## 4. Verdict

**No, the entry gate doesn't materially improve Exit 5.** The rule "never open while the close condition is on" is sound hygiene and almost free to have. But Exit 5's problem is *when* it fires (after a stalled fall) and the churn of re-entries, not entries into flat markets.

What would address the churn instead, if a loss cover is still wanted (all to be judged on the 60-day data):
1. **A depth gate** (TASK 38): the loss cover acts only when the trade is ≥ N pips under water.
2. **A re-entry cooldown after a loss-cover exit:** no new entry for K bars, or none in the same direction until the slow IMA slope turns.
3. **Gate C as an entry filter on its own** is an option on M5+ only, since it is neutral there. On M1 the 0.05/0.2 zones are too strict.

## 5. Decisions for the user

1. Keep gate C as a cheap opt-in entry filter (M5+), or drop it?
2. Try the re-entry cooldown next, as the more direct fix for Exit 5's churn?
3. Hold all loss-cover tuning until the 60-day data is fetched?

Prototype: `/tmp/claude-1000/-home-azure-spaces-cTrader-cSanOpenAPI/a9d30550-44e0-46dd-bf79-2a10f1db0b88/scratchpad/t39.py <minutes>` (scratch, may be cleared).

## 6. Follow-up (2026-12-03): stack and spacing entry gates

The question: do re-entries get cut again by Exit 5, and does a stack gate (BUY only if fast > mid > slow IMA, SELL mirrored), plus a spacing gate (entry close ≥ X pips beyond the slow IMA in the trade's direction), fix it?

**Re-cut diagnosis (IMA 14/30/60, Exit 5, no gate)**
- **M1:**
  - 52 % of Exit 5 cuts hit the trade opened right after an earlier Exit 5 cut (−344.5 of −1009.9 USD).
  - Re-entries come a median 2 bars later; 62 % of them go the opposite direction (a zigzag around the slow IMA).
  - Entries already on the wrong side of the slow IMA (15 %) are cut 66 % of the time, after a median 4 bars.
  - Most of the Exit 5 loss (−875 USD) is still on trades entered on the right side, which rise, fall back and are cut at the stall.
- **M5:** 30 % re-cuts, and re-entries net positive.

**Gates (mtm USD; "re-cut" = share of re-entries after an Exit 5 cut that are cut by Exit 5 again)**

| TF | variant | trades | mtm USD | maxDD p | worst MAE p | re-cut |
|---|---|---|---|---|---|---|
| M1 | s10_guard | 40 | +35.17 | −112.3 | −110.2 | — |
| M1 | IMA 14/30/60 Exit 5 | 600 | −471.47 | −99.5 | −54.7 | 52 % |
| M1 | + stack | 365 | −297.53 | −120.7 | −54.7 | 43 % |
| M1 | + stack + spacing 6 p | 268 | −265.14 | −122.5 | −54.7 | 31 % |
| M1 | + stack + spacing 3 p + depth 15 | 216 | −245.90 | −191.1 | −54.7 | 18 % |
| M1 | **IMA 5/14/30 stack only (no Exit 5)** | 46 | **+60.15** | −90.7 | −91.6 | — |
| M5 | s10_guard | 40 | **+75.37** | −86.0 | −82.9 | — |
| M5 | IMA 14/30/60 Exit 5 | 137 | −14.69 | −87.3 | −78.1 | 30 % |
| M5 | + stack | 91 | −90.48 | −118.3 | −56.8 | 8 % |
| M5 | IMA 5/14/30 stack only | 11 | −14.73 | −139.0 | −137.4 | — |
| M15 | s10_guard | 8 | −17.57 | −129.8 | −120.5 | — |
| M15 | IMA 14/30/60 Exit 5 + stack | 25 | −189.55 | −289.5 | −139.9 | 14 % |

**Findings**
- **The gates fix the specific symptom:** re-cuts fall from 52 % to 18–31 % on M1 and from 30 % to 8 % on M5. Trade counts drop by 40–65 %.
- **They don't fix Exit 5's result.** M1 improves from −471 to −246…−265 USD but stays far below `s10_guard`; M5 and M15 get *worse*. A full stack (fast > mid > slow) and a gap from the slow IMA mean a later entry, after much of the move. More of those trades then fall back to the slow IMA and get cut at the stall.
- **Spacing has diminishing returns:** 3 p changes little, 6 p cuts trades further but lowers the win rate on M5.
- **The stack gate without Exit 5 is mixed.** It helps `s10_guard` on M1 with IMA 5/14/30 (+60.15, maxDD −90.7, worst MAE −91.6, against +35.17 / −112.3 / −110.2). But it hurts on M5 (−14.73) and M15. One window, so not a result to act on.

**Verdict:** the stack and spacing gates reduce exits on fresh entries, but Exit 5 still costs more than it saves in this ranging window. The stack gate alone is worth re-testing as an M1 entry filter for Strategy_10 on the 60-day data.

Prototype: `/tmp/claude-1000/-home-azure-spaces-cTrader-cSanOpenAPI/a9d30550-44e0-46dd-bf79-2a10f1db0b88/scratchpad/t39c.py <minutes>`.

## 7. Follow-up (2026-12-03): fast > mid entry gate only

Gate: BUY only if fast IMA > mid IMA, SELL only if fast < mid; slow IMA not checked (the user's suggestion, since fast and mid are the exit's lines).

| TF | variant | trades | win % | mtm USD | maxDD p | worst MAE p |
|---|---|---|---|---|---|---|
| M1 | s10_guard | 40 | 90 | +35.17 | −112.3 | −110.2 |
| M1 | **IMA 5 > 14 gate only (no Exit 5)** | 59 | 93 | **+92.07** (closed +97.39) | −112.3 | −110.2 |
| M1 | IMA 5 > 14 > 30 stack only | 46 | 87 | +60.15 | −90.7 | −91.6 |
| M1 | IMA 14 > 30 gate only | 12 | 92 | −28.91 | −139.4 | −138.2 |
| M1 | Exit 5 (14/30/60) + gate | 446 | 60 | −306.95 | −93.8 | −54.7 |
| M1 | Exit 5 depth 15 + gate | 242 | 75 | −224.35 | −126.3 | −58.3 |
| M5 | s10_guard | 40 | 72 | **+75.37** | −86.0 | −82.9 |
| M5 | IMA 5 > 14 gate only | 53 | 64 | +29.74 | −79.7 | −82.9 |
| M5 | Exit 5 (14/30/60) depth 15 + gate | 101 | 68 | −23.04 | −79.6 | −62.1 |
| M15 | s10_guard | 8 | 38 | −17.57 | −129.8 | −120.5 |
| M15 | IMA 5 > 14 gate only | 6 | 50 | −16.74 | −129.8 | −120.5 |
| M15 | Exit 5 (14/30/60) + gate | 35 | 54 | −101.48 | −140.4 | −83.6 |

Findings:
- **With Exit 5 it still loses on every timeframe.** The fast > mid gate is weaker than the full stack, so it blocks fewer re-entries; M1 −307 USD (vs −471 without a gate), M5 and M15 worse than Exit 5 alone.
- **Without Exit 5, IMA 5 > 14 is the best M1 result so far:** +92.07 against +35.17, 93 % winners, more trades (59). The improvement is in closed trades too (+97 vs +60), not only the final open trade. It does not reduce the tail: the same −110 p worst trade and drawdown remain (the full 5 > 14 > 30 stack did trim them to −91 p).
- **It is TF- and period-sensitive:** M5 is worse (+29.74 vs +75.37), M15 about the same, and the slower IMA 14 > 30 pair hurts M1 (−28.91). One 2-week window, in-sample.

Verdict: drop Exit 5 for now. The IMA 5 > 14 entry gate on Strategy_10 is the one candidate from TASK 37–39 worth carrying forward, as an opt-in M1 profile, to be confirmed on the 60-day data before going live.

Prototype: `/tmp/claude-1000/-home-azure-spaces-cTrader-cSanOpenAPI/a9d30550-44e0-46dd-bf79-2a10f1db0b88/scratchpad/t39d.py <minutes>`.
