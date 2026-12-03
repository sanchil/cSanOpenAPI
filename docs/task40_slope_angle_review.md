# TASK 40 — Slope angles of three IMAs as go / no-go zones: review

Date: 2026-12-03. Status: **review only, nothing implemented.** Input: `docs/inputs/ctrader_10.png` (USDJPY M1, 2026-12-02/03, SMA 30/60/120).

## 1. The idea

- Take the slopes of three MAs (e.g. IMA 5/14/30) and treat each as a unit vector, i.e. an angle on a circle.
- Each angle oscillates around its own mean (fast widest, slow narrowest); FFT / Hilbert may later extract that rhythm.
- Record the three angles where good buys, sells and closes happen (pinned on a chart) → a learnable "sentiment" for ML, and, first, **go zones and no-go zones** of (fast, mid, slow) angles.

## 2. Review of the design

1. **Angle needs a scale.** A slope in pips/bar has no natural angle: on a chart it depends on the zoom. To make angles comparable across pairs, timeframes and sessions, normalise by ATR: `angle = atan(slope_pips_per_bar / ATR_pips)` (1 ATR per bar = 45°). The study below uses this. Since atan is monotonic, an angle zone is just a slope zone in ATR units; the circle adds compression of outliers, not new information. Volume as a fourth vector fits the same scheme later (e.g. RVOL as a length or angle).
2. **What the slopes really measure.**
   - SMA(n) slope per bar = (close_t − close_{t−n}) / n: an n-bar momentum.
   - SMMA(n) slope per bar = (close_t − SMMA_{t−1}) / n: price's distance from its MA.
   So three slopes are three momentum horizons, a well-known feature family. They are worth having as features, but they are not new information beyond what the entry signal already sees.
   - The chart uses SMA; the bot's `ima*` are SMMA. The two differ in lag, so zones must be measured on the bot's own lines.
3. **Pinning optimal trades on a chart has a selection trap.** Recording angles only where trades *should* have been taken shows what those points look like. It doesn't show how often the same angles occurred *without* a good trade. A zone is only useful if P(good outcome | angles in zone) beats the base rate after costs. So every bar must be recorded and labelled automatically (forward move, or hindsight swing points), not only hand-picked ones. Hand-picked points are also few (tens), biased by hindsight, and tied to one chart.
4. **The oscillation / FFT / Hilbert part.** The angles do oscillate (IMA5 is about ±18° at the 5th/95th percentile, IMA30 about ±8°). Hilbert phase could say where in a swing the fast line is. But FFT and Hilbert are non-causal at the live edge (they need future samples or produce end effects), and M1 cycles are not stationary. Park it until the dataset exists.

## 3. Study (USDJPY 2026-10-07..21, prototype only)

Angles of SMMA 5/14/30 over 5 bars, in ATR units; label = forward move (M1: 30 bars, M5: 12 bars) in pips; data split into two halves to test stability. Cost of a round turn ≈ 1.4 pips.

**A. All bars, 5×5 grid of fast × mid angle**

| | M1 | M5 |
|---|---|---|
| angle spread (5th–95th pct) | IMA5 ±18°, IMA14 ±12°, IMA30 ±8–9° | similar |
| correlation of cell means, 1st vs 2nd half | +0.26 | −0.47 |
| cells beating the 1.4 p cost in both halves, same sign | **0 of 19** | **0 of 13** |
| "all up, fast > mid > slow" forward move | −0.11 / +0.11 p | +0.23 / −0.82 p |
| "fast turned first" (fast > 0 > mid) | +0.83 / −0.10 p | +0.27 / +1.54 p |

No zone keeps its sign from one week to the next.

**B. At the bot's entries only (s8_candle, 1406 M1 entries; angles signed with the trade)**

- IMA14 is *always* with the trade at entry: `peak_trough_sig_v2` already takes its trend from the IMA14 slope. So the mid angle is already in the entry signal.
- Correlation of each angle at entry with the 30-bar move in the trade's direction: −0.08…+0.03, in both halves.
- Splits flip sign between halves: fast steep > 15° +1.75 / −3.50 p, slow steep > 8° +2.37 / −1.20 p, stacked fast > mid > slow +0.23 / −0.46 p.
- Note the contrast with V1-T63: the IMA5 > IMA14 **level** gate helped in a full replay, while the IMA5 **angle** at entry shows nothing on its own. Gates change which trades follow, not only which bars are taken, so both views are needed.

## 4. Verdict

- **As a fixed rule ("trade when the angles are in zone X"), there's no evidence in this data.** On M1/M5 the unconditional and the entry-conditional angle zones are noise; nothing clears the cost in both halves.
- **As features, the idea is sound and cheap.** Three ATR-normalised angles (and later RVOL) are a compact, scale-free description of the market state. They belong in the **ML exit/entry dataset** (parked), labelled on every bar, with position context (open pips, peak, bars held). There, a model can look for *interactions* (e.g. angle state × open profit → exit), which a 2-D grid can't show.
- **The labels should be automatic,** not chart pins: hindsight swing points (e.g. a ZigZag with an N-pip threshold) or forward MFE/MAE, on all bars. Chart pins are useful only as a sanity check.
- **Judge it on the 60-day data.** Two weeks of mostly ranging M1 can't show trend-time zones.

## 5. Proposed next steps (for the user to choose)

1. Log the three angles (ATR-normalised, IMA 5/14/30) per bar in `regime_<day>.csv` and the `--ml-capture` CSV. Logging only, no trading change.
2. Fetch the 60-day M1 data (needs your OK: same token as the live bot), and repeat this study per session (Asia / London / New York) and per timeframe.
3. Fold the angles into the parked ML dataset task, with automatic swing-point labels.
4. FFT / Hilbert phase: later, as a research add-on once the dataset exists.

Prototypes: `/tmp/claude-1000/-home-azure-spaces-cTrader-cSanOpenAPI/a9d30550-44e0-46dd-bf79-2a10f1db0b88/scratchpad/t40.py <minutes>` (grid study) and `t40b.py` (angles at s8_candle entries), same folder (scratch, may be cleared).

## 6. Follow-up (2026-12-03): steps 1 and 2 done

**Step 1, logging (V1-T64).** `capp/signals/stats.py: ma_slope_angles(ind)` gives, for IMA 5/14/30 at the closed bar, `ima<p>_slope` (pips/bar over 5 bars) and `ima<p>_angle` (atan(slope / ATR pips), degrees). `TradeLogAgent` adds them to every row of `logs/regime_<day>.csv` and, with `--ml-capture`, to the feature CSV. Logging only; no signal or strategy reads them. Live after the next restart. Because the columns change, the first restart writes to `regime_<day>_1.csv` for the rest of that day.

**Step 2, 60-day study.** Fetched `logs/bars/4_M1_2026-10-02_2026-12-03.csv` (62,773 M1 bars, read-only; the live bot was unaffected). Same study as §3 A, now per timeframe and per session (UTC: Asia 00–07, London 07–13, New York 13–21, late 21–24). The halves split around Nov 3–5. "with" = forward move in the zone's direction (pips); for "all flat" the plain forward move. Horizons: M1 30 bars, M5 12 bars (1 h), M15 8 bars (2 h). Cost ≈ 1.4 p.

| | M1 | M5 | M15 |
|---|---|---|---|
| grid stability, all sessions (corr of cell means, 1st vs 2nd half) | −0.21 | −0.41 | +0.01 |
| cells beating 1.4 p in both halves, all sessions | 0 / 22 | 0 / 19 | 3 / 13 |
| "all up, stacked" (with) | −0.07 / −0.31 | −0.66 / +0.73 | −1.41 / +1.72 |
| "all down, stacked" (with) | +0.02 / −0.47 | −0.57 / −1.55 | −3.33 / −1.95 |
| "fast up first" (fast > 0 > mid) (with) | +0.32 / +0.64 | +0.27 / +0.73 | +0.65 / −3.17 |

Findings:
- **No go zone.** Over 60 days, no angle zone gives a forward move above the trading cost in both halves on any timeframe. Grid stability is around zero or negative. The 2–5 "passing" cells per session are about what 100+ tests produce by chance.
- **Stacked alignment is late, not early.** "All up / all down, fast > mid > slow" has a slightly *negative* follow-through on M1 in both halves. A move whose three MAs are already aligned has mostly happened. This matches the replay result that the full stack gate hurt on M5/M15 (TASK 39 §6).
- **A possible no-go zone: chasing steep moves in some sessions.** After steep falls in **London**, price tended to rebound in both halves, on M5 and on M15:
  - "fast steep down": M5 −7.75 / −3.00 p, M15 −7.15 / −4.52 p
  - "all down stacked": M5 −2.89 / −2.50 p, M15 −6.02 / −2.06 p

  On M5 **Asia**, steep rises fell back (−1.90 / −2.01 p). Samples are small (15–300 bars per half, overlapping windows, so only tens of independent episodes) and one of many tests. Treat it as a hypothesis ("don't SELL into a steep London fall"), not a rule.
- **"Fast turned up first" is mildly positive on M1** (+0.32 / +0.64 p, also in London, NY and late), but below the cost. The mirror "fast turned down first" is not, so it may just be USDJPY's upward drift over the period.
- **Conclusion unchanged:** the angles are useful dataset features, possibly no-go filters for chasing, but not go zones.

Next, if wanted: re-run every earlier replay (s10_guard, s10_guard_fm, TASK 37–39 variants) on the 60-day file; and test "no SELL into a steep London fall" as an entry filter in replay. Prototype: `/tmp/claude-1000/-home-azure-spaces-cTrader-cSanOpenAPI/a9d30550-44e0-46dd-bf79-2a10f1db0b88/scratchpad/t40c.py <minutes> <bars.csv>`.

## 7. Follow-up (2026-12-03): 60-day re-run and the "no chase" filter

File `logs/bars/4_M1_2026-10-02_2026-12-03.csv`, trading Oct 6 – Dec 3. USDJPY rose from ~157 to ~161, mostly in November. Net of 0.3 p + 0.70 USD; mtm includes the open trade. "No chase N°" blocks a flat entry in the direction of a steep move: |IMA5 angle| > N° in the trade's direction. "LonSell" applies only to SELLs in London (07–13 UTC).

| TF | variant | trades | 1st half USD | 2nd half USD | open trade p | mtm USD | maxDD p | worst MAE p |
|---|---|---|---|---|---|---|---|---|
| M1 | s8_candle | 5707 | −2433 | −2749 | 0 | −5182 | −581 | −67 |
| M1 | **s10_guard** | 220 | +77 | +256 | −55.5 | **+297.26** | −248 | −250 |
| M1 | s10_guard_fm (live since 2026-12-03) | 122 | +203 | 0 | **−355.9** (SELL since Oct 30) | −22.99 | −433 | −433 |
| M1 | s10 + stack 5/14/30 | 94 | +71 | +104 | −73.6 | +127.07 | −248 | −250 |
| M1 | s10 + Exit 5 (14/30/60) | 2520 | −1048 | −1237 | −3.0 | −2287.94 | −338 | −100 |
| M1 | s10 + Exit 5 depth 15 | 1125 | −273 | −377 | −11.5 | −657.49 | −245 | −91 |
| M1 | s10 + no chase LonSell 15° | 227 | +96 | +260 | −55.5 | **+320.66** | −248 | −250 |
| M1 | s10 + no chase 15° | 156 | +106 | +137 | −103.3 | +176.91 | −248 | −250 |
| M1 | fm + no chase LonSell 15° | 144 | +138 | +130 | −55.5 | +231.52 | −225 | −228 |
| M5 | s10_guard | 87 | +204 | 0 | −364.6 | −27.42 | −448 | −442 |
| M5 | s10_guard_fm | 103 | +157 | 0 | −364.6 | −74.32 | −448 | −442 |
| M5 | s10 + Exit 5 depth 15 | 414 | +81 | −519 | −24.2 | −453.69 | −773 | −122 |
| M5 | fm + no chase 15° | 103 | +117 | +20 | −177.7 | +24.11 | −261 | −255 |
| M15 | s10_guard | 40 | +141 | 0 | −372.4 | −96.11 | −449 | −450 |
| M15 | s10 + Exit 5 (14/30/60) | 171 | −4 | −166 | −32.5 | −191.42 | −277 | −152 |
| M15 | fm + no chase 10° | 60 | +103 | +120 | −41.5 | +195.94 | −164 | −153 |

Findings:
- **The 60 days are dominated by a single stuck trade per variant.** Strategy_10 never closes at a loss. A SELL opened before the November rise was held for a month at −350…−370 pips (≈ −225 USD at 10k) in s10_guard_fm on M1, and in s10_guard on M5 and M15, with no closed trade in the second half. Which variant gets trapped depends on which bar it happened to enter on. So the totals mostly measure luck in avoiding that one entry, not the quality of a gate.
- **s10_guard_fm didn't hold up over 60 days.** On M1 it is −22.99 mtm against +297.26 for s10_guard, entirely because of the stuck Oct 30 SELL. Its closed trades were fine (+203 USD). The two-week gain (TASK 39 §7) was not robust.
- **Exit 5 loses on every timeframe over 60 days,** with and without the depth gate (M1 −658 … −2288 USD). It caps the worst trade at about −90…−150 p, but the cuts cost far more. Exits 4 and 5 can be considered rejected.
- **The full stack gate** (s10 + 5/14/30): on M1 +127 vs +297, fewer trades and the same worst trade. Not better.
- **"No chase" filters:**
  - LonSell 15° is a small, consistent plus on M1 (+320.66 vs +297.26: +19 USD in the 1st half, +4 in the 2nd; same worst trade). On M5 it is slightly negative (−37.79 vs −27.42).
  - The bigger "wins" (fm + no chase on M5/M15) are again the stuck trade being avoided by a different entry path. They don't show a real filter effect.
- **The real problem the data shows is the tail, not entries or the loss-cover shape.** With no loss close, a trend against an open position is held without limit. Over 60 days that happened on every timeframe for at least one variant.

Open decision for the user: whether Strategy_10 should get a far *disaster* stop (e.g. 100–150 pips or a multiple of ATR) that only acts in such runaway trends. It would conflict with the "no loss close" rule, but it bounds the tail. Not tested yet.

Prototype: `/tmp/claude-1000/-home-azure-spaces-cTrader-cSanOpenAPI/a9d30550-44e0-46dd-bf79-2a10f1db0b88/scratchpad/t41.py <minutes> <bars.csv>`.

## 8. Follow-up (2026-12-03): angle dynamics (60 days)

The user's idea: the angles' movement (growing / shrinking) may say more than their position. Measured as the 3-bar change of each ATR-normalised angle (dA5, dA14, dA30; "steepening" = |angle| growing), the fast−mid gap (a5 − a14) and its 3-bar change (dgap). "Strong" = above the 70th percentile of |change| in the 1st half (M1: dA5 8.1°, dA14 3.3°, dgap 5.2°). Two parts:
- **A, all bars:** the forward move in the zone's direction.
- **B, the 5646 / 1128 / 381 s8_candle entries** (M1 / M5 / M15): features signed with the trade; the exit-independent forward move and the actual trade's gross pips.

Results are given as 1st | 2nd half. Cost ≈ 1.4 p.

**M1 (the bot's timeframe): nothing usable.**
- All bars: every zone is within ±0.7 p; grid dA5 × dA14 stability corr −0.00, 0 cells beat the cost. "Fast up & steepening" is the only zone positive in both halves (+0.13 | +0.23 p), far below cost.
- Entries: correlation of every dynamic with the forward move is +0.005…+0.029 and with trade pips −0.007…+0.009, in both halves. No split differs by more than ~0.6 p.

**M5: weak, mostly unstable.**
- All bars: grid stability +0.39, but 0 cells beat the cost. Down-moves that flatten or whose gap closes tend to bounce ("mid down & flattening" −0.54 | −0.54 p; "gap < 0 closing" −1.41 | −0.47 p).
- Entries: correlations +0.05…+0.06 in the 1st half, −0.01…−0.07 in the 2nd: the sign flips.

**M15: a consistent "don't enter on acceleration" pattern, small samples (~190 entries per half).**
- Entries while the angles steepen with the trade did worse in both halves than entries while they flatten:
  - dA5 > 0: fwd −4.17 | −0.91 p, trade −1.89 | −2.20 p
  - dA5 < 0: fwd −1.32 | −0.48 p, trade −1.23 | −0.55 p
- Gap with the trade and opening: trade −1.95 | −2.80 p; gap closing: −0.98 | +3.63 p. corr(dgap at entry, fwd) −0.081 | −0.054.
- All bars: steepening falls reverse ("fast down & steepening" −2.63 | −1.85 p, "gap < 0 opening" −3.12 | −1.92 p).

**Findings**
- **Dynamics carry no standalone M1 edge,** the same as the static angles.
- **On M5 and M15 they point the same way as the static study (§6–7):** accelerating moves tend to revert within the next 1–2 hours. Entering *on* acceleration is worse than entering as the move matures. This is a "don't chase" signal, not a "go" signal, and it's below the cost on M1/M5.
- **For the dataset (step 3):** include the deltas (dA over 1/3/5 bars, gap and dgap) as features. Linear correlations are ~0, so any value would be in interactions with position context (open pips, peak, bars held), which only a model over the full dataset can test.

Prototype: `/tmp/claude-1000/-home-azure-spaces-cTrader-cSanOpenAPI/a9d30550-44e0-46dd-bf79-2a10f1db0b88/scratchpad/t42.py <minutes> <bars.csv>`.
