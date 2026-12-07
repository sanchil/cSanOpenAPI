# Slope-decay signals as ENTRIES (with the `s10_guard` exit), 2026-12-03

**Question:** TASKs 42–44 judged the slope signals stand-alone, so entry and exit were mixed. How good are their entries alone?

**Setup:**
- Every variant uses the `s10_guard` exit: retention, no loss close, peak_trough after +5 p.
- Only the flat-book entry differs.
- Data: USDJPY, 60 days, `logs/bars/4_M1_2026-10-02_2026-12-03.csv`.
- Costs: 0.3 p + 0.70 USD per trade; mtm includes the open trade.
- fwd30 = mean pips 30 bars after the entry fill, signed with the side.

| entry | M1 trades | M1 mtm USD | M1 fwd30 | M5 trades | M5 mtm USD | M5 worst p | M5 fwd30 |
|---|---|---|---|---|---|---|---|
| candle vote (`s10_guard`) | 220 | **+297.26** | −0.30 | 87 | −27.42 | −364.6 | −0.17 |
| thermostat 120/240 (V1-T66) | 40 | −199.99 | −2.59 | 47 | +56.79 | −75.3 | +11.76 |
| kinetic thermostat IMA30 (V1-T67) | 89 | +92.15 | +1.41 | 67 | −125.52 | −429.5 | −8.20 |
| kinetic thermostat IMA240 | 91 | −23.70 | +0.36 | 57 | +68.78 | −75.3 | +10.29 |
| slope retention IMA120 (V1-T68) | 44 | −191.84 | −1.34 | 59 | +66.05 | −75.3 | +9.70 |
| kinetic v2 (`base_slope_sig_v2`) | 69 | +57.72 | +2.12 | 53 | **+94.12** | −41.5 | +10.90 |
| kinetic v1 slope30 | 78 | +78.90 | +0.35 | 48 | −74.81 | −215.5 | −9.52 |
| kinetic MQ4 slope30 | 83 | +85.46 | +1.19 | 66 | −133.56 | −429.5 | −9.64 |

**M15:** every variant ends inside the same stuck trade (open −441 p), so it can't separate the entries. Totals are −219 to −231 USD, against −124 for the candle vote.

The `decay_bars` setting changes only exits, so decay-5 variants have the same entries as their base signal.

## Findings

1. **M1: the candle vote is the best entry.**
   - The kinetic family is positive (+58 to +92 USD) with about 70–90 trades.
   - The IMA120 / 240 thermostat and retention entries lose: they enter late in slow trends and get stuck (open −451 p).
2. **M5: several slope entries beat the candle vote.**
   - The winners are kinetic v2, kinetic IMA240, retention IMA120 and the thermostat: +57 to +94 USD vs −27 for the candle vote.
   - 30 bars after entry they are +10 to +12 p in the trade's direction; the candle vote is ≈ 0.
   - Part of the gain is avoiding the Oct 30 SELL (worst −75 p vs −365 p).
   - By 120 bars the edge fades to ≈ 0, so the retention exit matters.
3. **The fast-slope kinetics (IMA30, MQ4 slope30, v1 slope30) are fine on M1 and bad on M5.**
4. **Pattern:** slow-slope entries need a slower timeframe; on M1 the fast candle vote wins. This fits the user's view that M5+ is trend-dominated.

## Caveats

- One 60-day window and 40–90 trades per variant.
- One stuck trade can flip a total.
- Eight entries were tried, so the best M5 one is partly selection.

## Next

To confirm, test kinetic v2 (or retention IMA120) entry + `s10_guard` exit on M5 over longer history (a year of M1 resampled), then in a dry run. If it holds, it becomes an M5 profile.

Prototype: `/tmp/claude-1000/-home-azure-spaces-cTrader-cSanOpenAPI/a9d30550-44e0-46dd-bf79-2a10f1db0b88/scratchpad/entries.py <minutes> <bars.csv>` (scratch).

## Why kinetic v2, slope retention and the kinetic thermostat differ (2026-12-04)

### Same premise, different entry rules

| | kinetic v2 | slope retention | kinetic thermostat |
|---|---|---|---|
| MA | IMA120 | IMA120 | IMA30 (or IMA240) |
| measures | acceleration: 5-bar tail vs the history before it (bars 6–21) | speed: 5-bar slope level | acceleration: 5-bar vs 21-bar slope ratio |
| entry | \|tail\| ≥ 0.02 ATR/bar and tail beats history by ≥ 0.01 ATR/bar | \|slope\| > 0.07 pips/bar | same sign and r = (f − s)/s ≥ −0.05 |
| units | ATR-normalised | fixed pips/bar | ratio (scale-free); flat gate 0.015 pips/bar |
| may enter a slowing trend? | no (needs acceleration) | yes (any speed above the gate) | yes (down to 95 % of the average) |
| signal state | stateless; BUY only while accelerating | latched: BUY every bar until its own decay CLOSE | latched: BUY every bar until its CLOSE |

### What the replay says

After the `s10_guard` exit, closed trades earn about the same per trade for every entry:

| entry | M1 p / closed trade | M5 p / closed trade |
|---|---|---|
| candle vote | 3.80 | 5.11 |
| kinetic v2 | 3.81 | 5.02 |
| kinetic thermostat | 3.48–4.82 | 4.66–4.88 |
| slope retention | 4.82 | 4.47 |

Gross figures; ≈ 1.4 p per trade cost comes off.

The totals are decided by two things:
1. how many trades the entry produces, and
2. whether the last trade is stuck in a large open loss.

| | stuck at the end |
|---|---|
| M1 retention / thermostat | −451 p |
| M5 kinetic thermostat IMA30 | −430 p |
| M5 candle vote | −365 p |
| kinetic v2 | −74 p (M1) / −42 p (M5) |

### Mechanisms

1. **The latched signals re-enter anywhere in a trend.** Retention and the kinetic thermostat say BUY on every bar until their own exit. After every `s10_guard` profit exit the strategy re-enters at once, including late in an old trend just before it turns. Kinetic v2 says BUY only while the tail is accelerating, so its entries cluster where the move is starting or resuming.
2. **Units across timeframes.** Retention's 0.07 pips/bar gate is a fixed number:
   - M1: ≈ 0.04 ATR/bar, so the gate is strict.
   - M5: ≈ 0.015 ATR/bar, so almost any trend passes.

   Kinetic v2's gates scale with ATR, so they mean the same on both.
3. **MA speed sets the timeframe fit.** The IMA30 kinetic thermostat is fine on M1 and enters noise on M5. The IMA120 / 240 signals fit M5.
4. **The ratio r = (f − s)/s is unstable** when s is near the flat gate. That is the kinetic thermostat's (and MQ4's) weakness, which v2 removes.

### Verdict

- The premise is the same, and so is the closed-trade quality.
- Kinetic v2's lead comes from avoiding late re-entries (point 1), so it got stuck less.
- That is a plausible structural reason, but in this sample it rests on one or two trades.
- A fair ranking needs longer history, or a comparison with the wide ATR stop fitted so that one stuck trade can't decide it.

## Kinetic v2 flip guard (2026-12-04)

**What was built:** `SanSignals(kin_v2_flip_ratio, kin_v2_flip_mas, kin_v2_flip_bars)`, off by default, so behaviour is unchanged. A flipped entry is a BUY / SELL whose 5-bar tail runs against the 16-bar history (f · old < 0). Such an entry is blocked unless all of:
- **ratio:** |f| ≥ ratio · |old|
- **confirm:** the fast / medium IMA slopes point to the new side
- **persistence:** the flip has held for N bars in a row

**Replay:** v2 IMA120 entry + `s10_guard` exit, mtm USD.

| variant | M1 | M5 | M15 |
|---|---|---|---|
| no guard | +57.72 (69 trades, 3 flipped entries) | +94.12 (53, 1 flipped) | −231.03 (12, 1 flipped) |
| ratio 0.25 / 0.5 / 1, persist 2 / 3, confirm IMA14, IMA5+14, IMA5+14 + persist 2 | identical to no guard | identical | identical |
| block every flipped entry | +57.86 | +85.13 | −181.82 |

**Why nothing changes:**
- On IMA120 a 5-bar tail turns against its history only after a sustained move.
- So the few flipped entries are real reversals that pass every guard.
- On M5 the one flipped entry made +14.1 p.
- A shallow pullback doesn't bend IMA120's tail; the TASK 13 pullback risk applies to fast `kin_v2_period` (5–30).

**Verdict:**
- Keep the guard available, defaults off.
- If kinetic v2 is ever run on a fast MA, re-test with `kin_v2_flip_mas=(5, 14)` + `kin_v2_flip_bars=2`.

### Flip guard on faster MAs (IMA30 / IMA60 / IMA120, 2026-12-04)

Kinetic v2 entry on each MA, `s10_guard` exit, mtm USD (the number of flipped entries is in brackets; `kin_v2_period` default 120).

| TF | MA | no guard | block flips | ratio 0.5 | persist 2 | confirm IMA5+14 | flip p/trade | other p/trade |
|---|---|---|---|---|---|---|---|---|
| M1 | IMA30 | +73.39 (3) | +75.67 | = | = | = | +4.30 | +2.82 |
| M1 | IMA60 | **+132.48** (4) | +137.17 | = | +131.09 | = | +2.58 | +3.14 |
| M1 | IMA120 | +57.72 (3) | +57.86 | = | = | = | +1.43 | +2.77 |
| M5 | IMA30 | +92.11 (35) | +17.39 | +44.80 | +93.70 | = | **+5.80** | +1.32 |
| M5 | IMA60 | −137.24 (11) | −160.18 | = | = | = | +4.67 | −2.88 |
| M5 | IMA120 | **+94.12** (1) | +85.13 | = | = | = | +14.10 | +3.97 |
| M15 | IMA30 | −234.34 (5) | +130.96 | ≈ | = | = | +1.88 | −29.64 |
| M15 | IMA60 | −227.17 (3) | +109.45 | = | = | = | +2.87 | −34.92 |
| M15 | IMA120 | −231.03 (1) | −181.82 | = | = | = | +1.30 | −29.00 |

"=" means identical to no guard.

**Findings:**
- **Flipped entries are not the problem; they are the best entries.** On every timeframe and MA their average gross p/trade is at or above the other entries. On M5 IMA30, 35 flips average +5.8 p against +1.3 p for the rest.
  - Blocking them, or cutting them with the ratio check, loses money (M5 IMA30: +92 → +17 / +45).
  - On these MAs a turned 5-bar tail marks a turn of the move, not a shallow pullback.
- **The IMA5+14 confirmation never blocks a flip.** By the time IMA30 / 60 / 120's tail has turned, IMA5 and IMA14 have turned already.
- **The M15 "block flips" gain is path luck.** Skipping a flip changes which trade is open when the single −441 p move arrives; the flipped trades themselves were positive.
- **Persistence 2:** about neutral (M5 IMA30 +1.6 USD, M1 IMA60 −1.4).
- **MA period matters more than any guard:**
  - M1 is best on IMA60 (+132, 121 trades), which is the user's preferred "medium" perspective.
  - M5 is best on IMA120 (+94) or IMA30 (+92).
  - IMA60 on M5 loses through one stuck trade (−430 p open).

**Verdict:**
- Keep the guard off.
- Worth a longer-history test: kinetic v2 on IMA60 for M1 (+132 USD against IMA120's +58; still below the candle vote's +297 on these 60 days).

## One-year check (2025-12-03 .. 2026-12-04, 2026-12-04)

Entry with the `s10_guard` exit, mtm USD; months = months with positive closed-trade net. Script: scratchpad `year.py`; data `logs/bars/4_M1_2025-12-03_2026-12-04.csv`.

| entry | M1 | M1 months | M5 | M5 months | worst / open trade |
|---|---|---|---|---|---|
| candle vote (live) | **+893.33** (468 trades) | 11 / 13 | **+657.02** (281) | 9 / 10 | M1 −64 p; M5 −422 p open |
| kinetic v2 IMA20 | −394.69 (53) | 2 / 2 | +12.49 (148) | 3 / 3 | −850 / −800 p open since Jan–Feb |
| kinetic v2 IMA30 | −26.07 (219) | 3 / 3 | −454.59 (43) | 2 / 2 | −817 / −850 p open |
| kinetic v2 IMA60 | −115.61 (142) | 2 / 2 | +451.28 (183) | 9 / 9 | M1 −850 p open since Jan; M5 −421 p open |
| kinetic v2 IMA120 | +153.30 (207) | 6 / 6 | −262.91 (75) | 3 / 3 | −334 / −819 p open |

**Findings:**
- **The 60-day M1 lead of kinetic v2 on IMA60 (+132) does not hold over a year.**
  - Its trade from January has been open ever since, at −850 p.
  - With no loss close, a single trade can freeze a variant for most of the year (a 0 in every month after it).
- **The candle vote is the only entry that keeps trading and stays positive on both timeframes.** It too held one M1 trade for ~84 days (121k bars) without ending badly.
- **Kinetic v2 is not a better entry than the candle vote on a year.** Its occasional wins on 60 days were stuck-trade timing.
