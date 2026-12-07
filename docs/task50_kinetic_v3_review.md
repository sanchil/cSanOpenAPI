# TASK 50: towards kinetic v3: simple slope retention and the thermostat at ratio ≥ 1 (evaluation, no code change)

Date: 2026-12-04.

**Scope.** Both ideas were tested on IMA60 and IMA120 before any merge into a kinetic v3. Script: scratchpad `t50.py`, harness as in `docs/slope_entry_review.md`.

**Data.**
- 60 days (`4_M1_2026-10-02_2026-12-03.csv`) on M1, M5 and M15.
- One year (`4_M1_2025-12-03_2026-12-04.csv`) on M5 and M15.

**Conventions.** Decision on the closed bar, fill at the next open. Costs 0.3 p + 0.70 USD per trade. USD is mark-to-market, including the open trade.

## The two ideas as tested

**1. Simple slope retention** ("track the max slope, exit on a 5–10–15 % decay").
- Tail slope: f = 5-bar slope of the IMA (pips/bar).
- Entry: |f| ≥ 0.02 ATR/bar (kinetic v2's energy floor) and still rising: same sign as the previous bar and |f| > |f_prev|.
- Exit: peak = max of d·f since entry; CLOSE when d·f < (1 − k)·peak, k = 5 / 10 / 15 / 30 %. A sign flip also closes.
- Tested stand-alone (entry + exit) and as the exit for a kinetic v2 entry (the "max slope check in v3").

**2. Kinetic thermostat at ratio ≥ 1.00.**
- Entry when f/s ≥ 1.00 (r ≥ 0), against today's 0.95 (r ≥ −0.05) and 1.05.
- Thermostat exits unchanged: r < −0.2, flat |s| ≤ 0.015 p/bar, or slow slope turned.
- Tested stand-alone and as the entry with the `s10_guard` exit.

**Algebra.** f/s ≥ 1 ⇔ f ≥ s (same sign) ⇔ f ≥ old (the 16 bars before the tail). That is kinetic v2's accel ≥ 0, minus v2's +0.01 ATR margin and its ATR-scaled floor. So "thermostat at 100 %" is essentially kinetic v2 already.

## Results (mtm USD; trades in brackets)

| variant | M1 60d | M5 60d | M15 60d | M5 year | M15 year |
|---|---|---|---|---|---|
| candle vote + s10 exit (live) | +297 (220) | −27 (87) | −124 (38) | **+657** (281) | +160 (120) |
| v2 IMA60 + s10 exit | +132 (121) | −137 (69) | −227 (12) | +451 (183) | −43 (73) |
| v2 IMA120 + s10 exit | +58 (69) | +94 (53) | −231 (12) | −263 (75) | −346 (27) |
| retention 5–30 % stand-alone, IMA60 | −2574..−3884 (2.6–4k) | −849..−942 | −455..−573 | −3795..−5241 | −1210..−1685 |
| retention 5–30 % stand-alone, IMA120 | −1774..−3129 | −495..−603 | −383..−433 | −2196..−3449 | −729..−1305 |
| v2 + retention exit 5–30 %, IMA60 | −1859..−3385 | −629..−756 | −326..−539 | −2655..−4375 | −618..−1187 |
| v2 + retention exit 5–30 %, IMA120 | −1296..−1946 | −310..−392 | −175..−371 | −1477..−1943 | −407..−545 |
| KT 0.95 / 1.00 / 1.05 stand-alone, IMA60 | −1779 / −1752 / −1661 | −777 / −746 / −732 | −496 / −499 / −453 | −2609 / −2461 / −2404 | −660 / −575 / −399 |
| KT 0.95 / 1.00 / 1.05 stand-alone, IMA120 | −1419 / −1417 / −1347 | −607 / −572 / −509 | −481 / −488 / −443 | −2208 / −2084 / −1867 | −895 / −996 / −826 |
| KT 0.95 / 1.00 / 1.05 + s10 exit, IMA60 | −9 / −9 / −9 | −203 / −203 / −203 | −234 / −227 / −230 | +106 / **−363** / +411 | +156 / −59 / −58 |
| KT 0.95 / 1.00 / 1.05 + s10 exit, IMA120 | −13 / −13 / −15 | +64 / +65 / +65 | −223 / −234 / −234 | +362 / **−361** / −361 | +159 / +159 / +155 |

**Where the retention exits close** (M15, 60 days):

| variant | mean best (MFE) | mean exit | given back |
|---|---|---|---|
| s10_guard | +17.6 p | +6.1 p | 11.6 p |
| v2 IMA120 + s10 exit | +24.8 p | +7.9 p | 16.9 p |
| v2 IMA120 + retention 5 % exit | +13.3 p | −1.3 p | 14.6 p |
| v2 IMA120 + retention 30 % exit | +20.4 p | −7.6 p | 28.0 p |
| retention 15 % stand-alone, IMA120 | +16.4 p | −3.1 p | 19.5 p |

## Findings

1. **Simple slope retention loses everywhere,** on every timeframe, on both MAs, stand-alone and as an exit:
   - win rate 20–30 %;
   - gross pips negative before costs;
   - thousands of trades on M1.
   The premise holds for the MA but not for price:
   - The 5-bar slope of an SMMA keeps rising for some bars after price has peaked (MA lag).
   - When it has decayed even 5 % from its own maximum, price has already given back the whole move.
   - Trades do reach +13 to +20 p (MFE) but close at −1 to −8 p.
   - A small decay threshold also fires on the tail slope's normal bar-to-bar wiggle, which causes the churn.
   - A larger threshold cuts trades but gives back more. No setting between 5 % and 30 % fixes either problem.
2. **The profit-retention exit (`s10_guard`) works because it retains price (profit), not the MA's speed.** It banks +6 to +8 p of a +18 to +25 p best.
3. **Thermostat ratio 1.00 vs 0.95:**
   - **Stand-alone:** the ratio barely matters (1.05 is a few % less bad, with fewer trades). The thermostat's own exit is what loses.
   - **As an entry with the s10 exit:** 0.95 / 1.00 / 1.05 are identical on 60 days. Over the year they swing by ±400–700 USD with no pattern. That swing is which entry happens to be open when a −750 to −844 p move arrives, not the ratio.
4. **A ratio ≥ 1 rule is already kinetic v2** (accel ≥ 0); v2 adds only an ATR margin and floor.
5. **The year confirms the 60-day ranking at the top:**
   - the candle vote + s10 exit is best on M5 (+657, 9 of 10 months positive);
   - then v2 IMA60 + s10 exit (+451, 9 of 9);
   - IMA120 loses on the year (−263 M5, −346 M15).
   Every s10 variant carries one stuck losing trade (worst −420 to −840 p); the stand-alone signals don't, but they bleed through churn.

## Verdict for a kinetic v3

- **Don't merge either idea:**
  - A max-slope (retention) check on the MA tail makes exits worse at every setting.
  - "Thermostat at 100 %" adds nothing v2 doesn't already have.
- **v3, if built, would keep what has held up:**
  - the kinetic v2 entry on IMA60 (`kin_v2_period=60`);
  - the price-based profit-retention exit (Strategy_10 `s10_guard`);
  - one change still to test: a wide disaster stop for the stuck trade that decides every total here (TASK 44 §6: 40×ATR on M1, 20×ATR on M5 was about neutral on 60 days).
- **Next experiment:** v2 IMA60 entry + s10 exit, with and without the wide ATR stop, over the year.

## Follow-up: a quiet period after entry (2026-12-04)

**The idea (user request):** for the first N closed bars after a fill, the exit is ignored and the trade is held. The signal still tracks its state: the retention peak, the thermostat's latch, and the s10 profit peak. From bar N+1 it decides hold or close as usual. N = 0 / 5 / 10, plus 3 and 20 for the candle vote. Script: scratchpad `t50h.py`. The hold-0 control reproduces the baseline exactly.

**Slope exits** (mtm USD, hold 0 → 5 → 10):

| variant | M1 60d | M5 60d | M15 60d | M5 year | M15 year |
|---|---|---|---|---|---|
| retention 5 % stand-alone, IMA60 | −3884 → −3626 → −2849 | −882 → −890 → −929 | −573 → −497 → −544 | −5241 → −4916 → −4368 | −1685 → −1151 → −1076 |
| retention 30 % stand-alone, IMA120 | −1774 → −1800 → −1744 | −495 → −480 → −443 | −408 → −398 → −371 | −2196 → −2140 → −2133 | −729 → −593 → −403 |
| v2 + retention 5 % exit, IMA60 | −3385 → −2920 → −2278 | −756 → −789 → −621 | −539 → −447 → −481 | −4375 → −3649 → −3040 | −1187 → −804 → −491 |
| v2 + retention 15 % exit, IMA120 | −1462 → −1454 → −1356 | −310 → −313 → −332 | −235 → −242 → −357 | −1477 → −1384 → −1337 | −407 → −391 → −405 |
| KT 1.00 stand-alone, IMA60 | −1752 → −1710 → −1662 | −746 → −775 → −703 | −499 → −518 → −482 | −2461 → −2616 → −2252 | −575 → −592 → −623 |
| KT 1.00 stand-alone, IMA120 | −1417 → −1396 → −1418 | −572 → −586 → −560 | −488 → −446 → −453 | −2084 → −2167 → −1980 | −996 → −921 → −866 |

**Price-based exit** (`s10_guard`, mtm USD):

| variant | hold | M1 60d | M5 60d | M15 60d | M5 year | M15 year |
|---|---|---|---|---|---|---|
| candle vote + s10 (live) | 0 | **+297** | −27 | −124 | +657 | +160 |
| | 3 | +292 | +29 | −165 | +556 | +141 |
| | 5 | +289 | −79 | +138 | +377 | +202 |
| | 10 | +161 | −126 | +244 | +314 | +259 |
| | 20 | +252 | −285 | +10 | +745 | −128 |
| v2 IMA60 + s10 | 0 / 5 / 10 | +132 / +121 / +82 | −137 / −137 / +282 | −227 / −225 / −261 | +451 / −66 / +907 | −43 / −7 / +423 |
| v2 IMA120 + s10 | 0 / 5 / 10 | +58 / +59 / +28 | +94 / −135 / −166 | −231 / −210 / −267 | −263 / −357 / −212 | −346 / +156 / −135 |

**Findings:**
- **Slope exits:** a quiet period trims the churn (fewer trades; e.g. v2 + retention 5 % on M1: −3385 → −2278 USD). Every variant stays deeply negative on every timeframe. Their problem is MA lag, which a delay can't fix; holding longer only adds more lag.
- **`s10_guard` exit:** no consistent effect.
  - On M1 every hold is worse (+297 → +161..+292).
  - Elsewhere the totals jump up and down by hundreds of USD as the hold changes, with no monotonic pattern. Examples: M5 year 657 / 556 / 377 / 314 / 745; v2 IMA60 M5 year 451 / −66 / +907.
  - The jumps track which trade is open when a large move arrives (worst trade −122 to −844 p), not the hold.
- **Why the s10 exit gains little from a hold:** it already has a quiet phase. It never closes on loss, and its retention exit arms only after the peak passes ~2.8 p. A hold only blocks quick profit-takes in the first bars.

**Verdict:**
- Don't adopt a quiet period.
- The stuck-trade swings are larger than any exit tweak, so a wide disaster stop is the next thing to test. With it in place, exit variants can be compared fairly.
