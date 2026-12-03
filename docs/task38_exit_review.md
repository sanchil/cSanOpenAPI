# TASK 38 — Exit strategy 5 (SMMA position + flat-slope zones): review

Date: 2026-12-03. Status: **review only, nothing implemented** (TASK 38: "Review this exit strategy first before implementation").
Entry and the rest of Strategy_10 are unchanged: candle-vote entry (gate 0.6), 95 % profit retention, 5-pip guard. Exit 5 is tested **on top of** that, as the loss cover the task describes ("retain the potency of the current signal while gently introducing loss covers").

## 1. The rule as written

Three SMMAs (`IndData.ima*`): (5, 15, 30), (15, 30, 60) or (30, 60, 120).

```
CLOSE if (A or B) and C
  A: BUY  and close < slow IMA
  B: SELL and close > slow IMA
  C: fast IMA slope in a near-flat zone   (e.g. |slope| < 0.05 pips/bar)
     and mid IMA slope in a wider zone    (e.g. |slope| < 0.2 pips/bar)
```

Compared with Exit 4 (TASK 37), C now measures **magnitude**, not only direction. That fixes the main gap found there. It uses the bot's own SMMA lines, so no new indicators are needed.

## 2. Review of the design

1. **There is no IMA15.** `IndData` has ima5, 14, 30, 60, 120, 240 and 500. The prototype uses IMA14 for "IMA15"; the difference is negligible. Adding ima15 to `snapshot.compute_indicators` is a one-line change if wanted.
2. **The slope window isn't specified.** The prototype uses 5 bars, in pips/bar (as the existing `sloping` exit does). The zones depend on that choice: a 0.05 pips/bar band over 5 bars is a 0.25-pip move.
3. **As the task itself says, C misses free falls.** During a fall the fast and mid slopes are steep, so C is false. C only becomes true once the fall **has stalled**, below the slow IMA. So the exit fires near the bottom of the move, at the largest loss. In a ranging market that is exactly the point where holding would have recovered; in a trending market it is a pause before the next leg, where cutting helps. The replay window is ranging, so it can only show the cost.
4. **The real cost is churn, not the exit itself.** Every loss-cover exit frees the entry signal, which re-enters within a few bars. Trade count rises 3–15×, and each extra trade pays about 1.4 pips in costs plus a fresh chance of a small retention exit.
5. **"Gentle" needs a depth gate.** As written, Exit 5 can cut a trade that is −2 pips. A loss cover that is meant to act rarely needs "only when the loss ≥ N pips" (tested below). It probably also needs a re-entry cooldown after a loss-cover exit (not tested).
6. **Zones are in pips/bar.** They should probably scale with the timeframe (a flat M15 slope is larger in pips than a flat M1 slope), or be measured in ATR per bar.

## 3. Replay (prototype, scratchpad only)

USDJPY 2026-10-07..21 (range-bound, in-sample).
- **Costs:** net of 0.3 pip + 0.70 USD per trade. mtm includes the open trade.
- **Slopes:** SMMA, over 5 bars.
- **Variants:** zones are written fast/mid in pips/bar. "only" = Exit 5 as the sole exit (no retention, guard or signal exits). "depthN" = Exit 5 acts only when the trade is ≥ N pips under water.

**A. As written (on top of Strategy_10)**

| TF | variant | trades | mtm USD | maxDD p | worst MAE p | Exit 5 avg USD |
|---|---|---|---|---|---|---|
| M1 | **s10_guard (current)** | 40 | **+35.17** | −112.3 | −110.2 | — |
| M1 | IMA 5/14/30, 0.05/0.2 | 629 | −453.98 | −124.8 | −38.5 | −3.92 |
| M1 | IMA 14/30/60, 0.05/0.2 | 600 | −471.47 | −99.5 | −54.7 | −3.96 |
| M5 | **s10_guard (current)** | 40 | **+75.37** | −86.0 | −82.9 | — |
| M5 | IMA 14/30/60, 0.05/0.2 | 137 | −14.69 | −87.3 | −78.1 | −8.38 |
| M5 | IMA 5/14/30, 0.05/0.2 | 132 | −59.93 | −117.8 | −82.9 | −9.87 |
| M15 | s10_guard (current) | 8 | −17.57 | −129.8 | −120.5 | — |
| M15 | IMA 14/30/60, 0.05/0.2 | 45 | −23.72 | −99.3 | −83.6 | −15.66 |

The wider zones (0.1/0.3) and IMA 30/60/120 were worse in every case.

**B. Exit 5 as the only exit**

- M5 IMA 5/14/30: +65.04, worst trade −36.5 p.
- The same variant gives −241.72 on M1 and −94.22 on M15, so it isn't robust.

**C. With a depth gate (on top of Strategy_10)**

| TF | variant | trades | mtm USD | maxDD p | worst MAE p | uw h |
|---|---|---|---|---|---|---|
| M5 | IMA 14/30/60, depth 15 | 110 | **+90.80** | −82.0 | −78.1 | 70 |
| M5 | IMA 14/30/60, depth 30 | 73 | −46.67 | −104.7 | −82.9 | 170 |
| M5 | IMA 14/30/60, depth 50 | 57 | +7.25 | −111.7 | −82.9 | 124 |
| M1 | IMA 14/30/60, depth 30 | 192 | −132.00 | −129.2 | −58.3 | 175 |
| M1 | IMA 5/14/30, depth 50 | 113 | −157.60 | −174.3 | −88.1 | 351 |

Findings:
- **As written, Exit 5 loses everywhere.** It doesn't even cap the tail on M5 or M15 (worst MAE stays at −78…−84 p): the falls are steep, so C is false while they happen, as the task predicted.
- **On M1 it does cap the tail** (−38…−55 p against −110 p), but costs ≈ 490 USD of mark-to-market.
- **A depth gate is the right idea but not yet robust.** M5 IMA 14/30/60 at 15 pips beats s10 (+90.80, shorter time under water), but 30 pips loses and 50 pips is flat. That spread is noise in a 2-week window, not a tuned result.
- **In this ranging window any loss cut is paid twice:** the trade would have recovered, and the freed entry re-trades. Only a window with a sustained trend against open trades can show what a loss cover saves.

## 4. Recommendation

1. **Don't ship Exit 5 as written.** It cuts near the bottom of stalled falls and multiplies trades.
2. **If a loss cover is built, start from the best-shaped variant:**
   - **Rule:** Exit 5 with IMA 14/30/60, zones 0.05/0.2 pips/bar over 5 bars, **plus a depth gate** (loss ≥ N pips).
   - **Placement:** an opt-in Strategy_10 option (e.g. `s10_loss_cover=("ima", 14, 30, 60, 0.05, 0.2, depth)`); the live default is unchanged.
   - **Timeframes:** M5+ only, matching "no loss cover on M1, cover on higher timeframes".
   - **Optional:** a re-entry cooldown after a loss-cover exit, to stop the churn.
3. **Tune and judge it only on the 60-day data** with a trending stretch, by mark-to-market, drawdown, worst MAE and time under water. Picking the depth from this window would be over-fitting.

## 5. Decisions for the user

1. Build it (opt-in, M5+) now, or first fetch the 60-day data?
2. Depth gate: yes or no, and in pips or ATR units?
3. Slope window (5 bars?) and zones in pips/bar or ATR/bar?
4. Add a re-entry cooldown after a loss-cover exit?

Prototypes: `/tmp/claude-1000/-home-azure-spaces-cTrader-cSanOpenAPI/a9d30550-44e0-46dd-bf79-2a10f1db0b88/scratchpad/t38.py` and `t38d.py` (depth gate) in the same folder (scratch, may be cleared).
