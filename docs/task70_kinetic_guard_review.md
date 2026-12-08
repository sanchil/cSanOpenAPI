# TASK 70: kinetic v2 in the guard profile instead of peak_trough, M5 / M15 / M30 / H1 / H4 (evaluation, no code change)

Date: 2026-12-08.

**Reading of the task.** In Strategy_1 (`guard`), `peak_trough_sig` (the candle vote) plays two parts: the entry while flat, and the CLOSE / SIDEWAYS / opposite exit once the peak has passed the 5 p guard. Here `kinetic_acceleration_sig_v2` (`T_SIG.base_slope_sig_v2`) takes both parts. The profit-retention exit (arm ≈ 2.78 p, keep 95 %) is unchanged, and there is still no loss close. The candle entry gate (both scores ≥ 0.6) does not apply to kinetic v2: its own open / flat gates are the filter.

Variants, each on `guard` and on `touch_logit` (best profile on M5–H1, TASK 67):
- **candle:** the profile as it runs (baseline).
- **kv60 / kv120:** kinetic v2 on IMA60 / IMA120 replaces peak_trough in entry and exit (the task as asked).
- **kv60_ent / kv120_ent:** kinetic v2 entry only, candle exits after +5 p (the TASK 51 set-up), to separate the entry from the exit.

The kinetic gates are the defaults (flat 0.02, stall 0.01, open 0.01, close −0.03 ATR / bar, flip guard off).

**Data and costs.**
- Data: `logs/bars/4_M1_2025-12-03_2026-12-04.csv` (one year), resampled to M5 / M15 / M30 / H1 / H4.
- Warm-up: M5 600 bars, M15–H1 520 bars, H4 300 bars, so H4 trades from 2026-02-12 and the others from Dec 2025 / early Jan 2026.
- Costs: 0.3 p + 0.70 USD per trade, 0.633 USD / pip. mtm includes the open trade at the last close.
- The replay loop is `tools/replay.py`'s. Script: scratchpad `t70.py`.
- Check: `guard:candle` on M5 gives +657, the same as the TASK 53 base.

## Results: mtm USD (trades; months with a positive closed net / active months; stuck = a trade open > 60 days at the end)

| variant | M5 | M15 | M30 | H1 | H4 |
|---|---|---|---|---|---|
| **guard: candle** | **+657** (281; 9/10) | +161 (116; 7/8; stuck 86 d) | −399 (19; 3/3; stuck 292 d) | +296 (99; 6/8; stuck 86 d) | −509 (0; stuck 292 d) |
| guard: kv60 | +456 (181; 9/9) | −110 (78; 7/8; stuck 86 d) | −84 (58; 3/3; stuck 292 d) | −249 (21; 1/1; stuck 311 d) | **+851** (53; 9/10) |
| guard: kv60_ent | +451 (183; 9/9) | −101 (81; 7/8; stuck 86 d) | −74 (60; 3/3; stuck 292 d) | −262 (23; 1/1; stuck 311 d) | +790 (55; 9/10) |
| guard: kv120 | −273 (75; 3/3; stuck 296 d) | −397 (18; 2/2; stuck 311 d) | −314 (16; 2/2; stuck 311 d) | −306 (13; 1/1; stuck 311 d) | +688 (45; 9/10) |
| guard: kv120_ent | −263 (75; 3/3; stuck 296 d) | −397 (18; 2/2; stuck 311 d) | −328 (17; 2/2; stuck 311 d) | −305 (13; 1/1; stuck 311 d) | +657 (47; 9/10) |
| **touch_logit: candle** | **+986** (369; 10/11) | −38 (129; 6/8; stuck 81 d) | **+804** (157; 8/10) | +296 (99; 6/8; stuck 86 d) | +406 (37; 5/6) |
| touch_logit: kv60 | −363 (105; 2/3; stuck 292 d) | −214 (69; 3/3; stuck 292 d) | −84 (58; 3/3; stuck 292 d) | −249 (21; 1/1; stuck 311 d) | +780 (54; 8/10) |
| touch_logit: kv60_ent | −366 (106; 2/3; stuck 292 d) | −194 (60; 3/3; stuck 292 d) | −74 (60; 3/3; stuck 292 d) | −262 (23; 1/1; stuck 311 d) | +741 (56; 8/10) |
| touch_logit: kv120 | −314 (80; 3/3; stuck 296 d) | **+493** (183; 9/10; stuck 86 d) | −314 (16; 2/2; stuck 311 d) | −306 (13; 1/1; stuck 311 d) | +548 (47; 9/11) |
| touch_logit: kv120_ent | −321 (81; 3/3; stuck 296 d) | +516 (186; 9/10; stuck 86 d) | −328 (17; 2/2; stuck 311 d) | −305 (13; 1/1; stuck 311 d) | +517 (49; 9/11) |

## Closed trades only: net USD / gross pips per trade / win rate

| variant | M5 | M15 | M30 | H1 | H4 |
|---|---|---|---|---|---|
| guard: candle | +925 / 6.6 p / 83 % | +637 / 10.1 p / 78 % | +108 / 10.4 p / 79 % | +766 / 13.6 p / 70 % | no closed trade |
| guard: kv60 | +723 / 7.7 p / 81 % | +367 / 8.8 p / 67 % | +423 / 12.9 p / 72 % | +266 / 21.4 p / 71 % | +851 / 26.8 p / 74 % |
| guard: kv120 | +246 / 6.6 p / 85 % | +137 / 13.5 p / 72 % | +214 / 22.6 p / 81 % | +210 / 26.9 p / 85 % | +688 / 25.6 p / 76 % |
| touch_logit: candle | +1038 / 5.8 p / 82 % | +364 / 5.9 p / 73 % | +1051 / 12.0 p / 76 % | +766 / 13.6 p / 70 % | +406 / 18.8 p / 70 % |
| touch_logit: kv60 | +144 / 3.6 p / 70 % | +292 / 8.1 p / 68 % | +423 / 12.9 p / 72 % | +266 / 21.4 p / 71 % | +780 / 24.2 p / 72 % |
| touch_logit: kv120 | +205 / 5.5 p / 82 % | +955 / 9.7 p / 77 % | +214 / 22.6 p / 81 % | +210 / 26.9 p / 85 % | +548 / 19.8 p / 72 % |

**H4 start-date check** (guard, warm 200 / 300 / 520 H4 bars):

| variant | warm 200 | warm 300 | warm 520 |
|---|---|---|---|
| candle | −245 (stuck 292 d) | −509 (stuck 292 d) | +488 |
| kv60 | **+821** | **+851** | **+745** |
| kv120 | −373 (stuck 296 d) | +688 | +668 |

## Findings

1. **The exit swap changes almost nothing.**
   - kvP and kvP_ent are within ±40 USD of each other everywhere.
   - Retention closes 95–100 % of trades. A kinetic or candle CLOSE after +5 p fires 0–8 times a year.
   - So in `guard` the signal acts as an entry. Using kinetic v2 "instead of peak_trough" amounts to a new entry, and the TASK 51 reading holds.
2. **One stuck SELL decides the year again.** USDJPY rose about 155 → 160. A SELL opened in late January or mid-February 2026 sits at −800 p for 290–311 days. Any variant that takes it, candle or kinetic, guard or touch_logit, ends near −250 to −400 USD with only 1–3 active months. The September SELL (−730 p, 86 days) costs about 470 USD of mtm on M15 / H1.
   - touch_logit does not save these trades. Kinetic enters after a move, so the touch pass (0.1 ATR within 20 candles) is usually reached at once: touch_logit equals guard for kinetic on M30 and H1, and for every variant on H1.
3. **Per timeframe:**
   - **M5:** candle beats kinetic. kv60 is the only kinetic variant with no stuck trade (+456, 9/9 months). With touch_logit, kv60 gets stuck and loses.
   - **M15:** mixed. touch_logit kv120 is the best M15 row (+493, 183 trades, 9/10 months), but guard kv120 is stuck all year on the same data. This is timing, not signal quality.
   - **M30:** kinetic beats guard candle (−84 vs −399), but both are stuck since February. touch_logit candle (+804) is the clear winner.
   - **H1:** candle best (+296). Kinetic trades only 13–23 times and holds the 311-day SELL.
   - **H4:** kinetic v2 on IMA60 is the best H4 entry: +745 to +851 with every start date tried. No trade lasts more than 46 days, 9 of 10 months are positive, and the worst drawdown is about −300 USD. Candle and kv120 depend on the start date (stuck or not). With only 38–55 trades in 8–10 months this is the most promising kinetic result so far, but it is not confirmed.
4. **Closed trades on H1 / H4 are larger with kinetic** (21–27 p per trade vs 13–19 p for candle): kinetic enters after a move has gathered speed. The retention exit still uses fixed pips (arm ≈ 2.78 p, guard 5 p, tuned for M1), so most H4 trades are closed by a 5 % give-back of a peak in the tens of pips.

## Verdict

- **Kinetic v2 instead of peak_trough in `guard`: no on M5, M15, M30 and H1.** The candle vote is as good or better there (`guard` on M5 / H1, `touch_logit` on M5 / M30). Only on H4 is kinetic v2 on IMA60 better, and that result is stable across start dates.
- Replacing the post-guard exit with kinetic is irrelevant, because the retention sensor makes nearly every exit.
- As in TASK 51, the yearly totals are decided by whether a variant takes the Feb 2026 SELL. Without a loss cover (a wide ATR disaster stop, `docs/algo.txt` §12 a2), entry comparisons on M15+ are partly luck.
- **If H4 is wanted, follow-ups (not done):**
  - a profile `guard_kv60` (pt source = kinetic v2 on IMA60, no candle gate) with timeframe-scaled retention arm / guard pips (V1-T76 direction);
  - a second-year or second-symbol check before any live use.
