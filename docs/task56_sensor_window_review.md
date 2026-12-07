# TASK 56 — touch sensor size vs guard window across timeframes

Date: 2026-12-06. Intuition building; replay only, no app code change.
Script: `logs/scratch/t56.py` (git-ignored). Frame: docs/algo.txt §10 (SIGNAL + GUARD_WINDOW +
COOLING). Base = candle vote + s10_guard. Sensor = touch: a closed candle's high (BUY) / low
(SELL) at least T pips beyond the entry within the first N candles. No pardon → CLOSE at the next
open. No cooling. One year of USDJPY (M1 file resampled), net mtm USD (0.3 p + 0.70 USD per
trade).

## Assumptions

The task does not define "current guard window size" or "1 unit". Used here:
current size = 10 candles (TASK 53's original window), 1 unit = 2 candles.
The full grid (T = 1 / 1.5 / 3 / 5 p × N = 4 … 20 candles) was run on every timeframe, so the
three experiments can be read off for any other unit.

## The three experiments

| | M5 (1 p) | M15 (1.5 p) | M30 (3 p) | H1 (5 p) |
|---|---|---|---|---|
| base s10_guard | +657 | +160 | −383 | +218 |
| Exp 1: N = 10 / 10 / 10 / 10 | +634 | −98 | **+971** | +34 |
| Exp 2: N = 10 / 12 / 14 / 16 | +634 | −33 | **+803** | +92 |
| Exp 3: N = 10 / 8 / 6 / 4 | +634 | −107 | **+777** | −39 |

Only M30 beats its base in all three. M5 is about level. M15 and H1 are below base in all three.

## Full grid (net USD; base in the header)

M5 (base +657, worst trade −422 p)

| T \ N | 4 | 6 | 8 | 10 | 12 | 14 | 16 | 20 |
|---|---|---|---|---|---|---|---|---|
| 1 p | +787 | +799 | +658 | +634 | +858 | +641 | +709 | +688 |
| 1.5 p | +603 | +586 | +641 | +648 | +870 | +664 | +529 | +619 |
| 3 p | −137 | −184 | −70 | +99 | +37 | +149 | −188 | +64 |
| 5 p | −1350 | −1273 | −1051 | −898 | −1533 | −1727 | −1984 | −1050 |

M15 (base +160, worst trade −751 p)

| T \ N | 4 | 6 | 8 | 10 | 12 | 14 | 16 | 20 |
|---|---|---|---|---|---|---|---|---|
| 1 p | +585 | −100 | +511 | +197 | +241 | −130 | −126 | −118 |
| 1.5 p | +506 | +513 | −107 | −98 | −33 | −44 | −65 | −95 |
| 3 p | +175 | +345 | −191 | −235 | −304 | −153 | −141 | +70 |
| 5 p | −255 | −313 | −285 | −143 | −523 | −311 | −364 | +26 |

M30 (base −383 from 25 trades, one stuck trade −799 p)

| T \ N | 4 | 6 | 8 | 10 | 12 | 14 | 16 | 20 |
|---|---|---|---|---|---|---|---|---|
| 1 p / 1.5 p | = base (never fails) | | | | | | | |
| 3 p | +793 | +777 | +767 | +971 | +663 | +803 | +986 | +811 |
| 5 p | +344 | +490 | +381 | +799 | +355 | +710 | +760 | +728 |

H1 (base +218, worst trade −741 p)

| T \ N | 4 | 6 | 8 | 10 | 12 | 14 | 16 | 20 |
|---|---|---|---|---|---|---|---|---|
| 1 p | = base (never fails) | | | | | | | |
| 1.5 p / 3 p | ≈ base (0–5 fails a year) | | | | | | | |
| 5 p | −39 | −65 | +56 | +34 | +62 | +105 | +92 | +111 |

For comparison, TASK 53: H1 with 0.25 × ATR (median ≈ 5 p) and 8–20 h windows gave +690 to
+710, with the stuck trade caught.

## How sensor size and window size shape the outcome

1. **The sensor size must scale with the timeframe, and has a sweet spot.**
   - Too small: the sensor never fires, so nothing changes. 1–1.5 p on M30 / H1 always gets
     a wick that far.
   - Too large: it fails good trades, and re-entries multiply the trade count. 3–5 p on M5
     gives 800–3200 trades and −1000 to −2000 USD.
   - The working size is roughly 0.2–0.3 of the timeframe's ATR: about 1–1.5 p on M5, about 3 p
     on M30, about 5 p on H1. So the TASK 56 ladder (1 / 1.5 / 3 / 5 p) is in the right range.
     1.5 p on M15 is at the low end. It works there only with short windows.

2. **Once the size is right, the window matters less than expected.** On M5 (1–1.5 p) and M30
   (3 p) every window from 4 to 20 candles beats or matches the base, within a band of about
   ±150 USD.

3. **A longer window is more forgiving but makes each failure costlier.** Fewer trades fail, but
   those that do have gone further against you by the end of the window. The average failure
   close deepens with N on every timeframe:
   - M5 1 p: −7 → −22 p
   - M30 3 p: −17 → −61 p
   - H1 5 p: −40 → −64 p

4. **Size and window trade off.** A larger sensor needs a longer window, because price needs time
   to travel further. M5 3 p, M15 5 p and H1 5 p all improve as N grows. A small sensor works
   with short windows.

5. **Where results swing, one stuck trade decides it.** M15 and H1 each contain one
   −740 … −750 p trade. Whether a given (T, N) catches it flips the total by about 400–700 USD.
   - M15 1 p: +585 at N = 4, −100 at N = 6, +511 at N = 8.
   - H1 5 p fixed keeps the stuck trade at every N, because that trade did touch 5 p early on.
     The ATR-scaled version (TASK 53) caught it, because that trade started in a high-ATR spell,
     so its threshold was above 5 p.
   - So on H1 the per-trade volatility scaling mattered, not just the timeframe's typical size.

6. **Growing vs shrinking windows (Exp 2 vs 3):** no consistent winner. A window counted in
   candles already grows in time with the timeframe (10 candles = 50 min on M5, 10 h on H1), so
   adding or removing units changes little next to getting the sensor size right.

## Verdict

- Pick the sensor size per timeframe at about 0.2–0.3 ATR (or scale it by ATR per trade, which
  did better on H1). Then the window can be fairly free: about 4–20 candles, shorter for small
  sensors, longer for large ones.
- The strongest cells are M30 3 p (any window, +663 to +986 against −383) and M5 1–1.5 p
  (+529 to +870 against +657).
- M15 and H1 results hinge on a single stuck trade each. One year on one pair is not enough to
  fix their settings.
- The sensor idea stays parked (TASK 55). Nothing is wired. A failure close is a loss close,
  which is the user's decision.

## Follow-up: ATR-scaled sensor × window in candles (2026-12-06)

User request: try the ATR route for the sensor, then look for a matching rule for the window.
Sensor T = k × ATR (the timeframe's ATR at the first in-trade candle), k = 0.1 / 0.15 / 0.25 /
0.35 / 0.5. Window N = 2 / 4 / 6 / 8 / 12 / 16 / 20 candles. No cooling. One year. Script:
`logs/scratch/t57.py`. Typical ATR: M5 ≈ 5.6 p, M15 ≈ 10.4 p, M30 ≈ 14.4 p, H1 ≈ 19.6 p.

Net USD (worst trade in pips):

M5 (base +657, worst −422)

| k \ N | 2 | 4 | 6 | 8 | 12 | 16 | 20 |
|---|---|---|---|---|---|---|---|
| 0.1 | +608 (−90) | +644 (−90) | +768 (−82) | +756 (−82) | +782 (−82) | +837 (−82) | +870 (−107) |
| 0.15 | +590 (−90) | +605 (−90) | +618 (−90) | +585 (−90) | +669 (−122) | +725 (−90) | +689 (−107) |
| 0.25 | +931 (−211) | +326 (−82) | +348 (−82) | +192 (−590) | +537 (−590) | +1254 (−211) | +346 (−82) |
| 0.35 | +158 (−590) | 0 (−590) | −190 (−590) | −364 (−590) | +154 (−590) | +680 (−241) | +170 (−82) |
| 0.5 | −334 (−149) | −223 (−149) | −373 (−241) | −326 (−209) | +104 (−211) | +286 (−211) | −37 (−120) |

M15 (base +160, worst −751)

| k \ N | 2 | 4 | 6 | 8 | 12 | 16 | 20 |
|---|---|---|---|---|---|---|---|
| 0.1 | +565 (−84) | +590 (−84) | +679 (−84) | +509 (−84) | +242 (−341) | −28 (−634) | −47 (−634) |
| 0.15 | +451 (−84) | +553 (−84) | +623 (−84) | +500 (−84) | +547 (−84) | −27 (−634) | −52 (−634) |
| 0.25 | +141 (−144) | +372 (−88) | +306 (−88) | −239 (−634) | −97 (−634) | −93 (−634) | −167 (−634) |
| 0.35 | +184 (−144) | +9 (−107) | +157 (−107) | −254 (−634) | +80 (−119) | −212 (−634) | −260 (−634) |
| 0.5 | −695 (−119) | −668 (−144) | −391 (−119) | −424 (−634) | −503 (−119) | −291 (−634) | −292 (−634) |

M30 (base −383 from 25 trades, worst −799)

| k \ N | 2 | 4 | 6 | 8 | 12 | 16 | 20 |
|---|---|---|---|---|---|---|---|
| 0.1 | −297 (−799) | −190 (−799) | −247 (−799) | −231 (−799) | −242 (−799) | −235 (−799) | −240 (−799) |
| 0.15 | +638 (−389) | +623 (−389) | +598 (−389) | +664 (−389) | +708 (−389) | +663 (−389) | +394 (−389) |
| 0.25 | +463 (−120) | +365 (−120) | +803 (−151) | +700 (−155) | +591 (−179) | +967 (−120) | +829 (−161) |
| 0.35 | +398 (−101) | +311 (−72) | +413 (−151) | +461 (−155) | +184 (−179) | +732 (−120) | +651 (−161) |
| 0.5 | −96 (−101) | −21 (−72) | −21 (−269) | −66 (−269) | −258 (−179) | +311 (−120) | +308 (−161) |

H1 (base +218, worst −741)

| k \ N | 2 | 4 | 6 | 8 | 12 | 16 | 20 |
|---|---|---|---|---|---|---|---|
| 0.1 / 0.15 | ≈ base (0–7 fails a year) | | | | | | |
| 0.25 | +359 (−146) | +435 (−196) | +584 (−185) | +695 (−168) | −117 (−798) | +755 (−136) | +710 (−126) |
| 0.35 | −81 (−146) | +172 (−196) | −158 (−798) | +628 (−168) | −117 (−798) | +500 (−136) | +627 (−126) |
| 0.5 | −356 (−146) | −200 (−196) | −158 (−798) | +256 (−168) | −117 (−798) | +253 (−159) | +177 (−155) |

### Findings

1. **ATR scaling works on every timeframe, but one k does not fit all.** The best k rises
   with the timeframe:

   | timeframe | best k | in pips |
   |---|---|---|
   | M5 | 0.1 | ≈ 0.6 p |
   | M15 | 0.1–0.15 | ≈ 1–1.5 p |
   | M30 | 0.25 | ≈ 3.6 p |
   | H1 | 0.25 | ≈ 5 p |

   On M30 / H1 a k below about 0.2 never fires, because the entry candle itself almost
   always moves that far. On M5 / M15 a k of 0.25 or more already fails good trades.
2. **Robust cells** (every window in the range beats the base):

   | timeframe | k | windows | net USD | base | worst trade |
   |---|---|---|---|---|---|
   | M5 | 0.1 | N 6–20 | +756 to +870 | +657 | −82 to −107 p |
   | M15 | 0.1–0.15 | N 2–8 | +451 to +679 | +160 | −84 p |
   | M30 | 0.25 | N 6–20 | +591 to +967 | −383 | — |
   | H1 | 0.25 | N 6–20, except N 12 | +584 to +755 | +218 | — |

   The H1 N 12 cell is −117: a failure close and re-entry created a new −798 p trade.
3. **No clean rule for the best window.** M5 improves steadily with longer windows. M15 must
   stay short (N ≥ 12–16 lets its stuck trade escape). M30 / H1 are fairly flat over 6–20.
4. **Strictness does follow a rule.** The number of failure closes stays roughly constant
   along k ≈ s · √N, a random-walk law: price needs about 4× the time to travel 2× as far.
   - s ≈ 0.07 on M5 (35 fails / year at (0.1, 2), (0.15, 4), (0.25, 20)).
   - s ≈ 0.11 on M30.
   - So for the same strictness, the window grows with the **square** of the sensor size:
     N ≈ (k / s)². The good band of s was about 0.02–0.04 on M5 and 0.05–0.10 on M15–H1.
5. **Summary rule (tentative, one year, one pair):**
   - k ≈ 0.1 ATR on M5 / M15, 0.25 ATR on M30 / H1.
   - N ≈ 6–16 candles on M5 / M30 / H1, 2–8 on M15.
   - If k is changed, change N by (k_new / k_old)² to keep the same strictness.

## Relationship: timeframe → ATR, k, sensor pips, window N (2026-12-06)

Fitted from the one-year grids (TF in minutes). Measured values are from the replays; M1, H4 and
D1 sensor / window values are extrapolations, not tested.

    ATR_pips  ≈ 2.6 · √TF                    (measured: M1 2.8, M5 5.6, M15 10.4, M30 14.4, H1 19.6)
    k         ≈ 0.095 · TF^0.24              (≈ 0.1 on M1–M5, 0.25 on H1)
    T_pips    = k · ATR ≈ 0.25 · TF^0.74     (sensor grows faster than ATR)
    N         ≈ 10 candles (6–16)            (window time ≈ 10 · TF minutes; M15 tested best at 2–8)
    strictness s = k / √N ≈ 0.04–0.07;  to change k at the same strictness: N_new = N_old · (k_new / k_old)²

| TF | ATR p (measured) | best k (measured) | k (fit) | T p (fit) | N candles | window time | status |
|---|---|---|---|---|---|---|---|
| M1 | 2.8 | — (no ATR grid; fixed 1 p ≈ 0.36 ATR lost) | 0.095 | 0.25 | ~10 | ~10 min | extrapolated |
| M5 | 5.6 | 0.1–0.15 | 0.14 | 0.8 | 6–20 | 30–100 min | tested |
| M15 | 10.4 | 0.1–0.15 | 0.18 | 1.8 | 2–8 | 30 min–2 h | tested (1.8 p is at the strict edge) |
| M30 | 14.4 | 0.25 | 0.21 | 3.1 | 6–20 | 3–10 h | tested |
| H1 | 19.6 | 0.25 | 0.25 | 5.1 | 6–20 | 6–20 h | tested |
| H4 | ≈ 40 | — | 0.35 | ≈ 14 | ~10 | ~40 h | extrapolated |
| D1 | ≈ 99 | — | 0.54 | ≈ 54 | ~10 | ~10 days | extrapolated |

Notes:
- On M1 the fitted sensor (≈ 0.25 p) is below the 0.3 p spread, so it would almost never fire
  and behave like plain s10_guard, consistent with no M1 failure check beating the base.
- The sensor must also clear the entry candle's own typical move (k below ≈ 0.2 never fires on
  M30 / H1); that floor is why k rises with the timeframe.
- One year, one pair (USDJPY); M15 and H1 results hinge on one stuck trade each.

## H4 check (2026-12-06)

H4 from 2026-01-21 (after warm-up). Measured ATR ≈ 40 p (fit: 40). Base: 3 trades, −245 USD,
one stuck trade −802 p, so the numbers are a rough check only. Net USD:

| k (median p) | N 2–6 | N 10 | N 16 | N 20 |
|---|---|---|---|---|
| 0.15 (≈ 6) | −245 … −271 | +689 | +925 | +859 |
| 0.25 (≈ 10) | −245 … −271 | +562 | +831 | +790 |
| 0.35 (≈ 12) | −239 … −406 | +437 | +938 | +820 |
| 0.5 (≈ 17) | −429 … −578 | +168 | +561 | +473 |
| 0.75 (≈ 25) | −346 … +117 | −329 | +561 | +473 |

The fitted k (0.35) is among the best. H4 needs N = 16–20, longer than the fitted 10, because
shorter windows let the stuck trade escape. Only 45–100 trades a year per cell.

## M1 check (2026-12-07)

M1, one year. Measured ATR ≈ 2.8 p. Base s10_guard +893 USD (468 trades, worst −64 p, no stuck
trade this year). Net USD (worst trade p):

| k (median p) | N 2 | N 4 | N 6 | N 10 | N 16 | N 20 |
|---|---|---|---|---|---|---|
| 0.05 (≈ 0.1) | +732 (−64) | +726 (−121) | +785 (−103) | +729 (−90) | +682 (−95) | **+837** (−71) |
| 0.1 (≈ 0.3) | +186 (−450) | +466 (−215) | +684 (−124) | +737 (−95) | +663 (−95) | **+826** (−71) |
| 0.15 (≈ 0.5) | +57 (−450) | +107 (−450) | +162 (−450) | +147 (−450) | +210 (−450) | +218 (−450) |
| 0.25 (≈ 0.7) | −232 (−723) | −27 (−723) | +333 (−215) | +525 (−90) | +720 (−121) | +701 (−121) |
| 0.35 (≈ 1.0) | −294 (−599) | +219 (−64) | +360 (−64) | +542 (−348) | +504 (−64) | +496 (−64) |

- The fit (k ≈ 0.095, T ≈ 0.25 p, N ≈ 10) lands in the best region: k 0.1, N 10 gives +737.
  The best cells are k 0.05–0.1 with N 20 (+826 to +837).
- None beats the base. The M1 base has no stuck trade to save this year, so every failure close
  (17–24 a year at the best cells) is a small cost.
- Too large a sensor or too short a window creates stuck trades through re-entries (−450 to
  −723 p).
