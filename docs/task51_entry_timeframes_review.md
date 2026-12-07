# TASK 51: slope entries vs the candle vote on M1 / M15 / M30 / H1 over one year (evaluation, no code change)

Date: 2026-12-04.

**Reading of the task.** Each signal is used as an entry only, with its own exit switched off. Every variant exits like the candle strategy (Strategy_10 `s10_guard`: profit retention, peak_trough after the 5 p guard, no loss close). So only the entry differs from the live candle version.

**Data and costs.** `logs/bars/4_M1_2025-12-03_2026-12-04.csv` (one year), resampled to M15 / M30 / H1. Costs 0.3 p + 0.70 USD per trade, mtm including the open trade. Script: scratchpad `t51.py`.

**Entries:**
- **Kinetic v2:** `kinetic_acceleration_sig_v2` BUY / SELL (ATR-scaled tail vs history).
- **Kinetic thermostat f/s ≥ 1.1:** f = 5-bar slope, s = 21-bar slope of the IMA. Same sign, |s| > 0.015 p/bar, f/s ≥ 1.1.
- **Slope retention f/s ≥ 1.1:** same sign, |f| > 0.07 p/bar (retention's entry gate), f/s ≥ 1.1.
- The two ratio entries are stateless and differ only in their floor, so they often give the same trades.

## Results (mtm USD; trades; months with positive closed net; oldest trade in days)

| entry | M1 | M15 | M30 | H1 |
|---|---|---|---|---|
| **candle vote (live)** | **+893** (468; 11/11; 84 d) | **+160** (120; 7/8; 86 d) | −383 (25; 3/3; 292 d) | **+218** (93; 7/9; 86 d) |
| kinetic v2 IMA60 | −116 (142; 2/2; 311 d) | −43 (73; 6/7) | +27 (53; 3/3; 292 d) | −334 (10; 311 d) |
| thermostat f/s ≥ 1.1 IMA60 | −75 (161; 3/3; 295 d) | −57 (72; 6/7) | +42 (61; 3/3; 292 d) | −364 (6; 311 d) |
| retention f/s ≥ 1.1 IMA60 | −74 (162; 3/3; 295 d) | −57 (72; 6/7) | **+686** (130; 7/9; 68 d) | −365 (5; 311 d) |
| kinetic v2 IMA120 | +153 (207; 6/6; 134 d) | −346 (27; 311 d) | −284 (23; 311 d) | −302 (18; 311 d) |
| thermostat f/s ≥ 1.1 IMA120 | −148 (130; 296 d) | −193 (53; 311 d) | +111 (86; 6/6; 129 d) | −240 (30; 311 d) |
| retention f/s ≥ 1.1 IMA120 | −393 (71; 296 d) | −193 (53; 311 d) | +107 (86; 6/6; 129 d) | −231 (34; 311 d) |

**Pips per closed trade.** These are similar for every entry on a given timeframe:
- M1: 4–6 p
- M15: 10–12 p
- M30: 7–18 p
- H1: 13–49 p (H1 slope entries have 5–34 trades only)

## Findings

1. **The candle vote is the best entry on M1 (the live timeframe), M15 and H1.** It is the only entry that keeps trading all year on those timeframes.
2. **The slope entries lose because each gets stuck.** One trade opens in January or February and stays open at −730 to −850 p for 295–311 days. With no loss close, that one trade freezes the variant for the rest of the year; with only 2–3 active months, most rows have nothing after it. Their closed trades are as good as the candle vote's.
3. **M30 is the exception, and it is the same effect in reverse.**
   - The candle vote is the variant stuck since February (−799 p, 292 days).
   - Retention f/s ≥ 1.1 on IMA60 avoids that trade and makes +686.
   - Its oldest trade lasted 68 days. That is timing, not a better signal: on the other three timeframes the same entry loses.
4. **Thermostat f/s ≥ 1.1 and retention f/s ≥ 1.1 are practically one signal** (identical on M15 and M30). The ratio test dominates and the floors rarely bind. A ratio of 1.1 also changes little against kinetic v2, which already requires the tail to beat the history.
5. **The `s10_guard` profit thresholds are fixed pips** (arm ~2.8 p, guard 5 p). They are tuned for M1 and are relatively tight on M30 / H1. On H1 a slope entry trades only 5–34 times a year.

## Verdict

- No slope entry beats the candle vote across timeframes. Keep the candle vote on M1.
- All the year-long comparisons are decided by which variant holds the stuck trade. Until a loss cover exists (a wide ATR disaster stop, TASK 44 §6), entry comparisons on M15+ say more about luck than about the signals.
