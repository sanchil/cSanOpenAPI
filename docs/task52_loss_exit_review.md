# TASK 52 — EXIT 8: closeOnLossPercentageSIG (loss-deepening exit)

Date: 2026-12-04. Spec: `docs/design_v1.txt` V1-T69. Status: built in the signal
layer, **not wired** into any strategy or profile.

## The task

> Build a reverse of closeOnProfitPercentageSIG → closeOnLossPercentageSIG. Mark
> max loss. If loss decays HOLD. Else if max loss crosses a percentage threshold
> then CLOSE (new max loss / prev max loss > 10 %, 20 %, 30 %). Even if not a
> great metric, a way to measure and quantify loss may be useful with something
> else.

## What was built (`capp/signals/signals.py`)

- `SanSignals.close_on_loss_percentage_sig(curr_pips, ref_loss_pips, percentage=0.20, *, arm_pips=10)`
  (alias `closeOnLossPercentageSIG`). Stateless, pips.
  - loss = max(0, −curr_pips); ref = max(ref_loss_pips, arm_pips)
  - loss > (1 + pct) × ref → CLOSE, else NOSIG (hold)
- `LossTracker(mode)` keeps the per-position loss measures. Call `update(curr_pips)`
  once per closed bar and `reset()` when the position closes.
  - `loss`, `max_loss` (MAE), `ref_loss`, `recovery()` = 1 − loss / max_loss,
    `depth(arm)` = loss / max(ref, arm)
  - mode **swing**: the reference is the max loss marked when the loss last started
    to recover. A later lower low must beat it by pct. This follows the task most
    literally: a decaying loss holds, and a new max beyond the previous one closes.
  - mode **step**: the reference is the previous bar's max loss. It fires only on a
    sudden one-bar deepening, so a slow grind never fires.

Three things in the task needed choices of their own:
1. **The first loss has no "previous max loss",** so the ratio is undefined (0 → any
   value is +∞ %). The `arm_pips` floor solves this: the reference is never smaller
   than the floor. As a side effect, a trade that never recovers closes at
   (1 + pct) × arm, so the floor works as a stop there.
2. **"Max loss crosses a percentage" is relative,** so on small losses it is pure
   noise (1 p → 1.3 p is +30 %). The floor also stops that.
3. **The previous max can be measured per swing or per bar,** so both modes were built.

## Replay

Setup: entry is the candle vote (live), exit is `s10_guard` (live). EXIT 8 is
added as an extra CLOSE. The grid is arm 5 / 10 / 20 / 40 p × 10 / 20 / 30 % ×
swing / step. As a control, a plain stop at 1.2 × arm was run too. Costs: 0.3 p
spread + 0.70 USD per trade. USD figures are mark-to-market, including the open
trade.

Data: one year of M1 (`4_M1_2025-12-03_2026-12-04.csv`), plus M5 and M15 built
from it, and the 60-day M1 file.

### Totals (net USD)

| variant | M1 60 d | M1 year | M5 year | M15 year |
|---|---|---|---|---|
| **base s10_guard** | **+297** | **+893** | **+657** | **+160** |
| stop 6 / 12 / 24 / 48 p | −2315 / −1429 / −873 / −622 | −15889 / −10673 / −6285 / −3056 | −6640 / −5394 / −4211 / −2627 | −3248 / −2571 / −1765 / −1320 |
| swing arm10 20 % | −1301 | −8072 | −5236 | −2598 |
| step arm10 20 % | −258 | −1943 | −4529 | −2616 |
| swing arm40 20 % | +213 | −545 | −1165 | −1072 |
| step arm20 30 % | **+385** | +157 | −465 | −546 |
| step arm40 30 % | +297 (never fires) | +32 | +312 | −311 |

The best cell per timeframe:
- On M1 over 60 days, step arm20 30 % beats the base (+385 vs +297; 3 loss closes).
- Over the full M1 year the same setting makes +157 vs +893.
- On M5 over the year, step arm40 30 % makes +312 vs +657.

**No setting beats the base on more than one data set.**

### Why it loses

1. **Re-entry churn.** After a loss close the candle vote opens again, often on
   the next bar and on the same side. With small floors the trade count rises
   from about 470 to 11 000–17 000 a year on M1. Costs alone then sink it.
2. **Deep losses usually recover on this entry.** For the base trades, the share
   that still ended positive after falling at least X p:

   | max loss ≥ | M1 year | M5 year | M15 year |
   |---|---|---|---|
   | 10 p | 87 % (134) | 78 % (112) | 72 % (65) |
   | 20 p | 86 % (76) | 76 % (67) | 78 % (40) |
   | 40 p | 88 % (40) | 75 % (48) | 80 % (25) |
   | 80 p | 92 % (24) | 70 % (30) | 78 % (18) |
   | 160 p | 100 % (11) | 56 % (16) | 67 % (9) |

   Any loss rule cuts mostly trades that would have come back.
3. **A new deeper low is not a useful warning.** The swing mode fires on exactly
   the pullback-then-new-low pattern that also occurs in trades that recover. The
   step mode is quieter, but at wide settings it either fires a handful of times
   or not at all. Its good 60-day result depends on 3 trades.
4. **It doesn't remove the stuck trade, and sometimes makes it worse.** Several
   variants end with a −630 to −850 p open trade (worst p column). A close and
   re-entry moved the entry into a worse spot, which the base avoided.

## Verdict

- **EXIT 8 as a stand-alone exit:** don't use it. It loses on M5 and M15 over the
  year for every setting. On M1 it is worse than the base over the year.
- **As a measure:** keep `LossTracker`. `max_loss`, `recovery()` and `depth()` are
  cheap per-trade features. They could feed the dataset or ML table (MAE and
  recovery state), or be combined with a context signal: for example, close only
  when depth > 1 + pct and the slow trend has turned against the trade. That
  combination wasn't tested.
- **The stuck-trade problem is still open.** It is better handled by a time or
  regime condition than by loss depth, since loss depth says little about recovery
  on this entry. Any live loss close is a change to the execution policy (no
  SL/TP) and is the user's decision.

Scratch script: `t52.py` in the session scratchpad. The harness is the same as
in TASK 50 / 51.

## Follow-up: stand aside after a loss close (2026-12-04)

Question from the user: what if no trade opens right after a loss close?
The replay already keeps one action per candle. The close fills at the open of
bar k+1, and the earliest new entry fills at the open of bar k+2. With no pause,
26–66 % of loss closes were followed by an entry on that next candle. Most of
those re-entries were on the **opposite** side (same side only 7–35 %).

Test: after a loss close, block entries for 5 / 15 / 60 / 240 bars, or block
only the same side until the vote turns. Exits tested: stop 24 p, swing arm10
20 %, step arm20 30 %, swing arm40 20 %. One year, net mtm USD:

| setup | M1 | M5 | M15 |
|---|---|---|---|
| base s10_guard | **+893** (worst −64 p) | +657 (worst −422 p) | +160 (worst −751 p) |
| step20/30 % no pause | +157 | −465 | −546 |
| step20/30 % pause 240 bars | −43 | **+634** (worst −156 p) | **+139** (worst −98 p) |
| step20/30 % same side blocked | +218 | −560 | −469 |
| stop 24 p pause 240 bars | −3781 | −1680 | −267 |
| swing10/20 % pause 240 bars | −3382 | −1227 | −124 |

- **A long pause helps a lot on every exit,** by up to 2,500 USD, but it never
  beats the base.
- **Blocking only the same side barely helps,** since the costly re-entries are
  mostly on the opposite side.
- **One setting is close to break-even on M5 and M15:** step arm20 30 % with a
  240-bar pause. It keeps the profit (−2 % on M5, −13 % on M15) and caps the worst
  trade (−422 → −156 p on M5, −751 → −98 p on M15). On M1 a 240-bar pause is only
  4 hours, and that setting loses (−43 vs +893). The M1 base had no stuck trade
  this year.
- This is the first loss rule that works as insurance at no net cost, on M5 and
  M15 only. It rests on 48 (M5) and 52 (M15) loss closes in one year. Not wired.

## Follow-up: do wayward trades never reach profit? (2026-12-04)

User hypothesis: a trade goes wayward when it never moves into profit, because
once it does the profit exit (closeOnProfitPercentageSIG) watches it.

Test: base candle + s10_guard over one year. For each trade, take the peak
closed-bar profit (what the profit exit sees). The exit arms at ≈ 2.78 p.

| | armed trades | worst armed | never-armed trades |
|---|---|---|---|
| M1 | 467 | −57.6 p | 2 (one −63.8 p open, one positive) |
| M5 | 281 | −31.0 p | 1: −421.7 p, open 30 days, never a positive close |
| M15 | 120 | −30.1 p | 1: −750.8 p, open since Jan, peak +0.8 p on bar 24 |

**In hindsight the hypothesis holds,** with one correction: the condition is
"never armed", not "never positive". Every stuck trade is a trade that the profit
exit never took over. Once armed, the worst final result is −31 p on M5 / M15
and −58 p on M1.

**It can't be used as a rule while the trade is open:**
- Bars to arm: median 4, p90 124–195, p99 4000–4700 (M5 / M15).
- Of trades still not positive after N bars, 75–91 % end positive.
- Closing every not-yet-armed trade after N = 60 … 2880 bars loses more than
  holding, at every N (400–2100 p worse), and the stuck trades are often closed
  near their worst.

**What it gives:** a clean split. Armed trades need no loss exit. Any loss rule
(disaster stop, slow-trend exit, step exit + long stand-aside) should apply
only to trades that are not armed yet. That combination is the next test.
