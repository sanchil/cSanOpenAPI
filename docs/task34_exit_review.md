# TASK 34: exit strategies for peak_trough_sig_v2 — evaluation and implementation plan (2026-12-02)

This report evaluates the two exit strategies proposed in TASK 34 for a "peak_trough_sig_v3". Both were prototyped as replay variants and run on recorded data before any code was written. No repo code was changed.

**Data and costs**
- **Data:** USDJPY M1 bars from `logs/bars/4_M1_2026-10-05_2026-10-21.csv`, trading from Oct 7 (about 11 trading days), at a volume of 10k.
- **Costs:** 0.3 pip spread plus 0.70 USD per round turn, about 1.4 pips per trade. One pip is worth 0.633 USD.
- **Reproducibility:** the reference profiles reproduce their recorded totals exactly.

**Firewall:** off in every variant (it is parked).

## 1. Summary

- **Neither exit, as written, makes trades both longer and cheaper.**
  - **Exit 1** (close on CLOSE only when the loss exceeds 3 USD) ends up the same as today's "exit on an opposite signal only" profile (`s8_candle_opp`): 527 trades and −374 USD, against 515 trades and −370 USD. The loss condition rarely fires, and it never closes a winning trade.
  - **Exit 2** (close on CLOSE only when ima30 is sideways or against the trade) ends up close to the live default: 1242 trades and −1020 USD, against 1406 trades and −1145 USD. That is because ima30 counts as "sideways" (|slope| < 0.2 pips/bar) on about 80 % of bars.
- **The data contradicts Exit 2's premise.** Holding through CLOSE while the trend is *with* the trade makes things worse. Holding through CLOSE while the market is *sideways* makes things better: that is the existing `sloping` profile, which has the best gross pips.
  - In a sideways market, a CLOSE from the candle vote is noise.
  - In a sloping market, a CLOSE is often the real turn.
- **The best exit is still "ignore CLOSE, exit on an opposite signal" (`opp`).** It beat every rule that gates CLOSE on P&L or trend, on both M1 and M5.
- **The real leak is giveback.** Under `opp`, trades reach an average best excursion of +6.3 pips on M1 (+14.5 on M5), but exit at +0.27 (+0.54 on M5). The money is lost after the trade has already worked, not at entry.
- **Recommendation:**
  - Don't build v3 as specified. Exits belong in the strategy's `close_when` rule, not in the signal (section 4).
  - If you want them anyway, add Exit 1 and Exit 2 as two opt-in profiles; it's cheap.
  - Put the real effort into a profit-protection exit on top of `opp`, and into running on M5.

## 2. The two exits as specified, and their open points

### Exit 1: loss-gated CLOSE

The rule: when the signal says CLOSE, close only if the trade's loss is more than L (3 USD, configurable); otherwise hold.

| Trade state on a CLOSE bar | Action |
|---|---|
| Loss > L | close |
| Small loss, or any profit | **hold** |
| Opposite signal (any P&L) | close (executor policy; the task doesn't change it) |

Points to settle:
1. **Winning trades are never closed by CLOSE.** A winner exits only on an opposite signal, or after it has turned into a loss larger than L. This is the main reason Exit 1 can't help: it protects losers from early exit, but it leaves winners free to give back everything.
2. **It is not a stop-loss.** It acts only on bars where the signal also says CLOSE. The worst trade is unchanged at −10.64 USD, the same as `opp`.
3. **Units.** 3 USD depends on volume and the exchange rate: at 10k USDJPY it is about 4.7 pips gross, and at 20k about 2.4 pips. The pips-not-price rule says the limit should be set in **pips**.
   - Live, the strategy receives `total_trade_profits`, the broker's average unrealized P&L in USD across positions. With one symbol and one position this is that trade's P&L.
   - Converting it to pips needs the volume and rate, or the entry price, so the cleaner input is the position's open pips.
4. **Gross or net?** The broker's unrealized figure excludes commission (0.70 USD), so "3 USD" in the replay and live differ by about 1 pip.

### Exit 2: trend-gated CLOSE

The rule: the market is sideways when |slope of ima30 or ima60| < 0.2 pips/bar (configurable). On a CLOSE, close if the market is sideways **or** the trend runs against the trade. An opposite signal closes the trade when the trend runs against it ("trend + and trade SELL → BUY closes").

| On a CLOSE bar | Trend sideways | Trend against trade | Trend with trade |
|---|---|---|---|
| Action | close | close | **hold** |

Points to settle:
1. **The "sideways" band covers most of M1.** ima30 has |slope| ≤ 0.2 pips/bar on about 80 % of bars (measured for idea 15 in `docs/current_report.md`). So CLOSE is allowed most of the time, and the exit behaves almost like the live default.
2. **Opposite signals.** The executor already closes on any opposite signal. Read literally, the task adds "hold through an opposite signal while the trend is *with* the trade". Both readings were replayed (`hold` = also hold through opposite signals while the trend is with the trade). It makes no difference, because opposite-signal exits are rare: 29 of 1406 exits.
3. **Slope window.** "ima30 or ima60" needs a span. The prototype used the existing `sloping` definition: the slope over 5 closed bars, in pips per bar.

## 3. Replay results

The variant names in these tables are prototype labels:
- `e1_lossN`: Exit 1 with a loss limit of N USD.
- `e2_maN_fX`: Exit 2 on imaN with a sideways band of ±X pips/bar.
- `band_…` / `slop_band_…`: the reformulations described below the M1 table.

In every table:
- **avg loss** is the average net USD of the losing trades.
- **giveback** is the average best excursion minus the pips at exit.

### M1 (Oct 7–21)

| Variant | Trades | Win % | Gross pips | p/trade | Net USD | Bars held | avg loss | worst | share < −3 USD | MFE (pips) | giveback (pips) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| s8_candle (live) | 1406 | 36 | +167.2 | 0.12 | −1145.36 | 5 | −1.55 | −7.41 | 5.1 % | +2.6 | 2.5 |
| s8_candle_opp | 515 | 34 | +139.7 | 0.27 | **−369.87** | 26 | −2.54 | −10.64 | 21.4 % | +6.3 | 6.0 |
| s8_candle_sloping | 1028 | 42 | +237.1 | 0.23 | −764.73 | 9 | −2.02 | −10.64 | 12.5 % | +3.5 | 3.3 |
| **Exit 1** e1_loss1 | 644 | 27 | +63.2 | 0.10 | −533.09 | 20 | −2.17 | −7.09 | 9.5 % | +5.2 | 5.1 |
| e1_loss2 | 543 | 33 | +151.5 | 0.28 | −387.32 | 25 | −2.41 | −10.64 | 25.0 % | +6.1 | 5.8 |
| e1_loss3 (as specified) | 527 | 34 | +149.7 | 0.28 | −374.22 | 26 | −2.50 | −10.64 | 23.5 % | +6.2 | 6.0 |
| e1_loss5 | 518 | 34 | +132.5 | 0.26 | −377.10 | 26 | −2.56 | −10.64 | 21.8 % | +6.3 | 6.1 |
| **Exit 2** e2_ma30_f0.2 (as specified) | 1242 | 35 | +133.9 | 0.11 | −1020.50 | 7 | −1.56 | −8.99 | 5.2 % | +2.9 | 2.8 |
| e2_ma30_f0.2_hold | 1239 | 35 | +150.4 | 0.12 | −1007.38 | 7 | −1.55 | −8.99 | 5.1 % | +2.9 | 2.8 |
| e2_ma60_f0.2 | 1340 | 35 | +131.8 | 0.10 | −1109.04 | 6 | −1.55 | −7.92 | 5.1 % | +2.7 | 2.6 |
| e2_ma60_f0.2_hold | 1333 | 35 | +122.3 | 0.09 | −1108.82 | 6 | −1.54 | −7.92 | 5.0 % | +2.7 | 2.6 |
| e2_ma30_f0.1_hold | 986 | 31 | +60.1 | 0.06 | −839.40 | 11 | −1.62 | −9.88 | 6.2 % | +3.5 | 3.4 |
| e2_ma60_f0.1_hold | 1085 | 34 | +27.0 | 0.02 | −948.45 | 9 | −1.57 | −8.99 | 5.9 % | +3.1 | 3.0 |
| Exit 1 + 2 (ma60, 0.2, hold, 3 USD) | 1333 | 35 | +126.9 | 0.10 | −1105.91 | 6 | −1.54 | −7.92 | 5.0 % | +2.7 | 2.6 |
| *Reformulation:* band L3 G2p | 818 | 43 | +123.7 | 0.15 | −649.64 | 14 | −3.04 | −10.64 | 27.5 % | +4.3 | 4.2 |
| band L3 G3p | 760 | 39 | +151.6 | 0.20 | −580.36 | 15 | −2.89 | −10.64 | 27.8 % | +4.6 | 4.4 |
| band L3 G5p | 692 | 35 | +179.3 | 0.26 | −502.31 | 18 | −2.76 | −10.64 | 28.0 % | +5.0 | 4.7 |
| band (no loss limit) G3p | 733 | 40 | +84.8 | 0.12 | −598.62 | 16 | −3.00 | −10.64 | 25.9 % | +4.6 | 4.5 |
| sloping + band L3 G3p | 1042 | 42 | **+258.9** | 0.25 | −763.39 | 9 | −2.00 | −10.64 | 12.9 % | +3.5 | 3.3 |

The two reformulations:
- **"band LxGy":** close on CLOSE only when the loss is more than x USD **or** the profit is more than y pips (3 pips ≈ 1.9 USD). It's an attempt to fix Exit 1's "winners never close" problem.
- **"sloping + band":** the same band, plus CLOSE whenever |ima30 slope| > 0.1 pips/bar.

### M5 (built from the same M1 bars)

| Variant | Trades | Win % | Gross pips | p/trade | Net USD | Bars held | avg loss | share < −3 USD | MFE (pips) | giveback (pips) |
|---|---|---|---|---|---|---|---|---|---|---|
| s8_candle | 264 | 35 | −10.8 | −0.04 | −241.77 | 5 | −2.86 | 28.0 % | +6.0 | 6.0 |
| s8_candle_opp | 97 | 33 | +52.8 | **0.54** | **−52.90** | 26 | −4.42 | 50.5 % | +14.5 | 14.0 |
| s8_candle_sloping | 233 | 37 | +52.0 | 0.22 | −174.43 | 7 | −3.17 | 30.0 % | +6.7 | 6.5 |
| Exit 1 (3 USD) | 108 | 31 | +24.2 | 0.22 | −80.79 | 23 | −4.21 | 55.6 % | +13.5 | 13.3 |
| Exit 2 (ma30, 0.2, hold) | 163 | 36 | −28.5 | −0.17 | −163.09 | 13 | −3.28 | 31.9 % | +9.0 | 9.2 |
| Exit 2 (ma30, 0.1, hold) | 120 | 30 | −1.7 | −0.01 | −107.86 | 20 | −3.62 | 38.3 % | +11.3 | 11.3 |
| band L3 G5p | 167 | 37 | +3.7 | 0.02 | −146.27 | 12 | −4.89 | 55.1 % | +9.3 | 9.3 |

### Follow-up: Exit 2 with the sideways band tightened to ±0.01 pips/bar (user question, 2026-12-02)

How often each band counts as "sideways": the share of bars whose 5-bar MA slope is inside the band.

| Series | Median \|slope\| (pips/bar) | < 0.01 | < 0.05 | < 0.1 | < 0.2 |
|---|---|---|---|---|---|
| M1 ima30 | 0.091 | 6.4 % | 30.5 % | 53.7 % | 81.1 % |
| M1 ima60 | 0.065 | 8.8 % | 40.1 % | 68.2 % | 91.9 % |
| M5 ima30 | 0.230 | 3.0 % | 12.0 % | 22.7 % | 43.3 % |
| M5 ima60 | 0.161 | 2.9 % | 16.0 % | 30.1 % | 62.6 % |

A slope of 0.01 pips/bar is 0.05 pip over 5 bars, which is effectively zero. With that band, Exit 2 becomes "close only when the MA slope turns against the trade". With `hold`, it also holds through opposite signals while the slope is with the trade.

| Variant | TF | Trades | Win % | Gross pips | p/trade | Net USD | Bars held | avg loss | worst | share < −5 USD | MFE (pips) | giveback (pips) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| e2_ma30_f0.01 | M1 | 607 | 30 | +101.3 | 0.17 | −476.05 | 22 | −2.22 | −10.64 | 3.5 % | +5.4 | 5.2 |
| e2_ma30_f0.01_hold | M1 | 439 | 30 | +44.9 | 0.10 | −362.24 | 31 | −2.55 | −12.54 | 6.6 % | +6.5 | 6.4 |
| e2_ma60_f0.01 | M1 | 706 | 29 | +95.2 | 0.13 | −568.01 | 18 | −2.00 | −10.32 | 2.4 % | +4.7 | 4.6 |
| e2_ma60_f0.01_hold | M1 | 356 | 25 | +20.2 | 0.06 | **−304.02** | 39 | −2.53 | −12.54 | 5.9 % | +7.1 | 7.0 |
| e2_ma30_f0.05_hold | M1 | 728 | 29 | +63.1 | 0.09 | −607.90 | 17 | −1.83 | −9.88 | 2.3 % | +4.4 | 4.3 |
| e2_ma30_f0.01 | M5 | 106 | 31 | +38.7 | 0.37 | −69.83 | 24 | −4.01 | −14.12 | 19.8 % | +13.3 | 13.0 |
| e2_ma30_f0.01_hold | M5 | 69 | 33 | +56.9 | **0.82** | **−25.39** | 38 | −4.90 | −14.12 | 29.0 % | +17.6 | 16.7 |
| e2_ma60_f0.01 | M5 | 121 | 33 | +2.3 | 0.02 | −106.22 | 20 | −3.91 | −14.12 | 19.8 % | +11.8 | 11.8 |
| e2_ma60_f0.01_hold | M5 | 56 | 25 | −114.5 | −2.04 | −122.31 | 47 | −6.18 | −12.98 | 48.2 % | +18.1 | 20.2 |
| e2_ma30_f0.05_hold | M5 | 86 | 35 | +60.0 | 0.70 | −38.55 | 29 | −4.20 | −14.12 | 17.4 % | +15.0 | 14.3 |

**M1.** The tight band gives the smallest M1 loss so far: −304 USD for ma60 + hold, against −370 for `opp`. The reason is fewer trades (356), not a better trade.
- The per-trade edge drops to 0.06–0.10 p/trade.
- Gross pips shrink to +20 to +45.
- Losses get bigger: the worst trade is −12.54 USD.
- In other words, it is a slower version of `opp`.

**M5.** ima30 + hold is the best M5 result recorded: 69 trades, 0.82 p/trade and −25 USD. The previous best was `opp` with trail 6/3 at −31 USD (V1-T49), and `opp` alone is at −53 USD. A 0.05 band is close behind at −39 USD.
- ima60 on M5 (a 5-hour MA) is too slow. It holds through real reversals: −2.04 p/trade.

**Caution.**
- 69 trades over about 11 days is a small sample.
- Losers are large: 29 % of trades lose more than 5 USD, and the average loss is −4.90 USD.
- The average trade still gives back about 17 of its 17.6 pips of best excursion.
- Before choosing it, test it on the 60-day window and combine it with a profit lock (Option B).

### Follow-up 2: M5, Exit 2 (ima30, ±0.01, hold) with a profit lock (user request, 2026-12-02)

**How the lock works**
- At each M5 bar close, it reads the trade's open pips and keeps the best reading so far (the peak).
- Once the peak reaches the arm level A pips, it forces a CLOSE when the open pips fall to the stop.
- The CLOSE overrides Exit 2's hold. The exit fills at the next bar's open.

**Lock types**
- **trail:** stop = peak − B pips.
- **pct:** stop = keep share K × peak.
- **floor:** stop = fixed F pips.
- **ATR:** the existing `ProfitTrail`, checked against bar high/low, with arm and giveback in ATRs.

| Variant (all with Exit 2 unless noted) | Trades | Win % | Gross pips | p/trade | Net USD | Bars held | avg loss | worst | share < −5 USD | MFE (pips) |
|---|---|---|---|---|---|---|---|---|---|---|
| no lock | 69 | 33 | +56.9 | 0.82 | −25.39 | 38 | −4.90 | −14.12 | 29.0 % | +17.6 |
| trail A5 B3 | 147 | 54 | +45.6 | 0.31 | −101.95 | 14 | −6.23 | −18.11 | 29.3 % | +9.9 |
| trail A8 B3 | 129 | 52 | +98.3 | 0.76 | −52.57 | 17 | −6.93 | −18.11 | 31.0 % | +11.0 |
| trail A12 B3 | 110 | 44 | +112.8 | 1.03 | −26.49 | 21 | −6.32 | −16.71 | 32.7 % | +12.5 |
| trail A5/A8/A12 with B5 | 110–135 | 40–45 | +4 to +27 | 0.03–0.25 | −81 to −117 | | | | | |
| floor A6 F2 | 93 | 45 | +28.7 | 0.31 | −64.59 | 26 | −4.45 | −18.11 | 23.7 % | +14.4 |
| floor A10 F4 | 81 | 48 | +101.8 | 1.26 | −7.64 | 31 | −4.85 | −14.69 | 23.5 % | +16.1 |
| ATR 3/2 | 118 | 46 | +75.3 | 0.64 | −57.34 | 19 | −6.05 | −16.71 | 33.1 % | +12.3 |
| ATR 6/3 | 83 | 30 | +68.5 | 0.83 | −30.50 | 30 | −4.67 | −14.12 | 30.1 % | +15.6 |
| pct A8 K40 / K50 / K60 | 102 / 106 / 120 | 49–52 | +70 / +102 / +10 | 0.68 / 0.96 / 0.08 | −46.59 / −29.95 / −100.65 | | | −18.11 | | |
| pct A10 K40 | 91 | 45 | +100.4 | 1.10 | −17.43 | 27 | −5.10 | −14.69 | 25.3 % | +15.0 |
| **pct A10 K50** | 93 | 48 | **+137.3** | **1.48** | **+4.15** | 27 | −5.18 | −14.69 | 25.8 % | +15.0 |
| pct A10 K60 | 105 | 47 | +54.3 | 0.52 | −59.07 | 23 | −5.68 | −16.71 | 29.5 % | +13.3 |
| pct A12 K40 / K50 / K60 | 88 / 89 / 101 | 41–44 | +87 / +116 / +36 | 0.98 / 1.30 / 0.35 | −23.56 / −5.84 / −67.41 | | | | | |
| pct A15 K40 / K50 / K60 | 81 / 80 / 88 | 33–35 | +60 / +100 / +35 | 0.75 / 1.25 / 0.40 | −33.85 / −7.77 / −56.22 | | | | | |
| `opp` + pct A10/A12/A15 K50 (no Exit 2) | 116 / 113 / 107 | 35–43 | +65 / +54 / +64 | 0.48–0.60 | −62 / −66 / −55 | | | | | |
| `opp` + ProfitTrail 6/3 (`s8_candle_opp_trail63`) | 100 | 33 | +91.9 | 0.92 | −30.82 | 25 | −4.54 | −12.98 | 25.0 % | +14.2 |

**Reading**
- **A percentage lock armed late works with Exit 2.** Arming at 10–15 pips and keeping 40–50 % of the peak gives a plateau of −34 to +4 USD (1.1–1.5 p/trade). pct A10 K50 is the first candle setup with a positive net: +4.15 USD, 1.48 p/trade, right at the cost line.
- **Early or tight locks hurt.**
  - An arm of 5–8 pips, or a 5-pip trailing giveback, cuts trades in M5 noise.
  - The setup then re-enters the same trend and pays costs again: 110–147 trades instead of 69.
  - Keeping 60 % is consistently bad.
- **The lock needs Exit 2's hold.** The same lock on `opp` (CLOSE ignored, no trend hold) stays at −55 to −66 USD. The trend hold keeps winners open long enough to reach the arm level.
- **The losing side is unchanged.**
  - The average loss is about −5 USD, and a quarter of trades lose more than 5 USD.
  - The worst trade is −14.69 USD.
  - Large losers come from trades that never reach the arm level. The lock only shapes winners.
- **Caution.** 13 + 15 variants were tried on 11 days and about 90 trades each, so the winner is chosen in-sample. The neighbours (K40 and K50 at A10–A15) all sit within −34 to +4 USD, which is a plateau rather than a lone spike. But the steep drop at K60 and the net sitting right at zero mean this is not evidence of an edge yet.
- **Next:**
  1. Replay pct A10–A15 / K40–K50 unchanged on a second window (60-day fetch, with the bot stopped) to confirm it.
  2. Then decide on a live M5 setting.

### Follow-up 3: MQ4 profit-retention exit + blanket loss stop; entries and exits separated (user request, 2026-12-02)

**The MQ4 original**
- `SanSignals::closeOnProfitPercentageSIG(currProfit, maxProfit, closeProfit, percentage = 0.05)`:
  - tracks the trade's peak profit (`maxProfit`, USD)
  - arms once 0.95 × peak > 1.2 × `TAKE_PROFIT` (input default 1.4 USD, so it arms at a peak of about 1.77 USD)
  - returns CLOSE when the current profit is below 95 % of the peak
  - so "5 %" is a 5 % retreat from the peak
- `closeOnLossSIG(lossAmt)` is the blanket loss exit. Both functions add `spreadLimit × 5 × Point` to USD amounts, which mixes units; the port drops it, per the pips rule.
- `SanUtils::pruneByTrailingProfit` is the same idea in points, with retention 0.80 and an activation level.

**How the port works**
- Units are pips at each bar close: 3 USD ≈ 4.74 pips at 10k USDJPY, and the arm of 2.8 pips ≈ 1.77 USD.
- **Entries:** only `peak_trough_sig_v2` opens trades.
- **Exits:** only the money rules close them. Candle CLOSE and opposite signals are ignored, unless noted:
  - `opp`: opposite signals still close.
  - `e2`: Exit 2 (ima30 ±0.01, hold) also closes.
- The loss stop is checked at bar close, so it overshoots. This is a signal-driven CLOSE, not a broker stop-loss.

| Variant | TF | Trades | Win % | Gross pips | p/trade | Net USD | Bars held | avg loss | worst | share < −5 USD |
|---|---|---|---|---|---|---|---|---|---|---|
| **MQ4 as described:** keep 95 %, arm 2.8 p, stop 3 USD | M1 | 706 | 61 | +154.8 | 0.22 | −530.28 | 16 | −4.03 | −9.69 | 6.5 % |
| same | M5 | 244 | 55 | −59.5 | −0.24 | −254.80 | 7 | −4.58 | −13.17 | 21.3 % |
| same + opposite closes | M1 / M5 | 920 / 251 | 52 / 55 | +290.9 / −20.4 | 0.32 / −0.08 | −634.57 / −236.28 | | | | |
| keep 80 % or 50 %, arm 2.8 / 5 / 10 p, stop 3 USD | M1 | 223–663 | 32–62 | −211 to +82 | −0.95 to 0.17 | −332 to −539 | | | | |
| same grid | M5 | 102–232 | 36–54 | −60 to −5 | −0.46 to −0.03 | −111 to −235 | | | | |
| keep 95 %, arm 2.8 p, stop 7.5 / 10 / 15 / 20 p | M1 | 548 / 454 / 343 / 282 | 68–83 | +17 / +8 / −31 / +29 | ≤ 0.10 | −477 / −399 / −325 / −232 | | −5.2 to −8.8 | | |
| keep 95 %, arm 2.8 p, stop 15 p | M5 | 155 | 76 | +170.4 | 1.10 | −30.07 | 13 | −6.14 | −17.03 | 16.8 % |
| keep 95 %, arm 2.8 p, stop 20 p | M5 | 140 | 78 | +142.3 | 1.02 | −34.51 | 15 | −6.60 | −16.78 | 14.3 % |
| keep 50 %, arm 10 p, stop 7.5–20 p (money rules only) | M5 | 56–92 | 48–59 | −214 to −43 | −3.81 to −0.47 | −99 to −185 | | | | |
| keep 50 %, arm 10 p, stop 20 p | M1 | 78 | 73 | +99.6 | 1.28 | −6.37 | 190 | −14.44 | −15.89 | 26.9 % |
| **keep 50 %, arm 10 p, stop 10 p + Exit 2** | M5 | 96 | 49 | +161.0 | 1.68 | **+16.48** | 26 | −4.98 | −13.17 | 25.0 % |
| **keep 50 %, arm 10 p, stop 15 p + Exit 2** | M5 | 92 | 51 | +160.9 | 1.75 | **+19.98** | 27 | −5.32 | −14.69 | 25.0 % |
| keep 50 %, arm 10 p, stop 7.5 p + Exit 2 | M5 | 106 | 45 | +86.1 | 0.81 | −39.83 | 23 | −5.26 | −13.17 | 32.1 % |
| keep 50 %, arm 10 p, stop 20 p + Exit 2 (stop never binds = follow-up 2's pct A10 K50) | M5 | 93 | 48 | +137.3 | 1.48 | +4.15 | 27 | −5.18 | −14.69 | 25.8 % |
| same with Exit 2, stops 7.5–20 p | M1 | 480–484 | 31 | +26 to +58 | ≤ 0.12 | −394 to −411 | | | | |
| *No stop (artefact)* keep 95 % / 50 % | M1 | 40 / 11 | 100 | +152 / +119 | | +60 / +65 | 307 / 1375 | | | |
| *No stop (artefact)* | M5 | 40 / 28 | 82 / 93 | +206 / +174 | | +95 / +85 | 63 / 84 | | | |

**Reading**
- **The "no stop" rows are not results.**
  - With signals ignored and no loss exit, a losing trade can only close by recovering, so only winners get counted.
  - Each run ends with a loser still open: M1 keep 95 % holds a BUY for 2673 bars at −38.5 pips (worst −74.5).
  - The M5 runs end at −29.5 / −27.9 pips (worst −45 / −48).
  - A blanket loss exit is required, as you said.
- **The MQ4 rule as described loses on both timeframes** (−530 USD on M1, −255 on M5).
  - **The 3 USD (4.7 pip) stop sits inside normal noise.** 37–41 % of trades end below −3 USD, and checking at bar close overshoots it (average loss −4 to −4.6 USD).
  - **Keeping 95 % exits at the first pullback after a ~3 pip gain.** That gives a 55–61 % win rate but tiny winners, and the signal re-enters right away.
- **Wider stops help on M5 only.**
  - Keep 95 % with a 15 to 20 pip stop: 1.0–1.1 p/trade, −30 to −35 USD.
  - On M1 every money-only exit stays at ≤ 0.10 p/trade.
- **The best combination uses all three exit layers:**
  - **Entry:** `peak_trough_sig_v2`.
  - **Exits:**
    - Exit 2's trend exit (the ima30 slope turns against the trade)
    - a 50 % profit retention armed at 10 pips
    - a 10–15 pip blanket stop
  - Result: **+16 to +20 USD, 1.7 p/trade, about 95 trades on M5.**
  - Without the trend exit the same money rules lose −99 to −185 USD.
  - Without a binding stop it's +4 USD.
  - A 7.5 pip stop is too tight: −40 USD.
- **This does separate entries from exits.** In the best setups the signal only opens trades. Exits come from the trend (Exit 2) and the money rules, and candle CLOSE is ignored.
- **Caution.**
  - About 60 variants have now been chosen on the same 11 days.
  - The best ones are +16 to +20 USD over about 95 trades. That's roughly the size of one or two large trades, and the worst trade is about −14 USD.
  - Only an unchanged replay on a second data window can tell an edge from fitting.

**Implementation notes**, if this survives the second window:
1. **Per-position peak state.**
   - It belongs in `CStrategies` (or the executor), keyed by position id.
   - It resets on a new position.
   - After a restart or reconnect it has to be rebuilt from the entry price and the bars since entry. The MQ4 version kept a per-ticket memory bank (`updateAndGetPeak`), which a restart wiped.
2. **Bar close or tick.** The replay checks at bar close. Checking on every tick would exit sooner and give different numbers, so start with bar close.
3. **The loss stop.**
   - A signal-driven CLOSE at bar close needs no change to the execution policy. It is a PnL exit, so the `CLAUDE.md` line "no … PnL exit for Strategy_8" changes.
   - A real broker stop-loss (fills intrabar, no overshoot) would change the no-SL/TP policy and needs a V1-T18/T19 redesign task.
4. **Units.** Set the arm, retention and stop in pips, not USD.

### Follow-up 4: one strategy, separate open and close signals, profit phases (user design, 2026-12-02)

**The design**
- **Open:** `peak_trough_sig_v2` BUY/SELL (0.6 gate).
- **Phase 1 (from entry):** the signal's CLOSE and opposite signals are ignored. The trade is guarded by `closeOnProfitPercentageSIG`: once the peak reaches the arm level, close when the profit falls below R × peak.
- **Phase 2 (peak profit has crossed criterion C, latched):** the signal's CLOSE or opposite signal is also a valid exit.
- **Loss:** a blanket close at −5 USD ≈ −7.9 pips (10k USDJPY), checked at bar close.

All 18 combinations of R ∈ {95, 80, 50 %}, arm ∈ {2.8, 5} pips and C ∈ {3, 5, 10} pips were replayed, plus "C = never" (the signal never closes).

| Variant | TF | Trades | Win % | p/trade | Net USD | avg win | avg loss | exits guard / stop / signal |
|---|---|---|---|---|---|---|---|---|
| R95 arm 2.8 (MQ4), any C | M5 | 211 | 52 | −0.26 | −222.33 | +3.09 | −5.48 | 138 / 73 / 0 |
| R95 arm 5 C3 | M5 | 195 | 50 | 0.19 | −150.05 | +3.89 | −5.38 | 97 / 67 / 31 |
| R80 arm 5 C3 | M5 | 186 | 49 | 0.19 | −143.18 | +4.11 | −5.44 | 84 / 66 / 36 |
| R50 arm 2.8 C10 | M5 | 175 | 40 | 0.22 | −131.68 | +5.06 | −4.63 | 79 / 61 / 35 |
| R50 arm 5 C3 | M5 | 175 | 46 | 0.24 | −129.21 | +4.59 | −5.33 | 35 / 63 / 77 |
| R50 arm 5, C never | M5 | 103 | 50 | −0.08 | **−96.85** | +3.54 | −5.33 | 63 / 40 / 0 |
| all 20 variants | M5 | 103–211 | 39–54 | −0.40 to 0.24 | −97 to −233 | | | |
| R50 arm 5, C never | M1 | 226 | 54 | −0.10 | −215.99 | +3.06 | −5.67 | 139 / 87 / 0 |
| all 20 variants | M1 | 226–535 | 47–62 | −0.76 to −0.04 | −216 to −534 | | | |

Average net USD by exit reason:
- **Loss stop:** −6.6 to −7.3 USD. That is 5 USD plus costs plus the overshoot from checking at bar close.
- **Profit guard:** +1.6 to +3.8 USD at R80–95; about 0 at R50 with an arm of 2.8–5 pips.
- **Signal CLOSE in phase 2:** +3.5 to +12 USD. It grows with C: about +6 to +9 USD at C = 10.

**Reading**
- **The structure works as intended.** Phase 1 keeps the signal's early CLOSEs from cutting trades, and once the trade is well in profit, the signal's CLOSE is a good exit: every phase-2 group averages positive.
- **The payoff is lopsided the wrong way.** Winners are banked at +2 to +5 USD by the guard, while every loser costs about −7 USD.
  - Break-even then needs a win rate of about 60–65 %. It reaches 40–54 % on M5 and 47–62 % on M1.
  - 30–40 % of trades end at the loss stop.
- **The losers are entries that never take off.** In the example trades, the stopped trades peaked at only 0–5 pips at bar close before falling 8–11 pips.
  - A loss stop can only cap them. It can't tell an entry that failed from a pullback.
  - That is the "close on reversal" signal you set aside. With a reversal signal in its place (Exit 2: the ima30 slope turns against the trade), plus a 10–15 pip backstop, the same structure is the best result so far: +16 to +20 USD on M5 (follow-up 3).
- **An early arm gives winners away.** An arm of 2.8–5 pips with R95/R80 closes winners at the first wiggle.
  - R50 lets them run, but then the guard exits at about breakeven.
  - In the examples, a SELL peaked at +60.8 pips and closed at +26.2 pips. Keeping 50 % gave back 34 pips there.

### Follow-up 5: the follow-up 4 design with the flat loss close removed (user question, 2026-12-02)

**How it was measured**
- **Exits:** only the profit guard (the peak must first reach the arm level) and the signal's CLOSE in phase 2 (the peak must first reach C). A trade that goes straight into a loss has no exit until it recovers.
- **What is reported:** closed-trade results, plus the open trade at the end of the data, the equity drawdown and the worst excursion against a trade.

| Variant (no stop) | TF | Closed | Win % | Closed net | Open at end | Total | Max equity DD | Worst MAE (pips) | Longest trade |
|---|---|---|---|---|---|---|---|---|---|
| R95 arm 2.8 C3 | M5 | 40 | 72 | +94.93 | −18.67 | +76.26 | −86 p (−54 $) | −82.9 | 793 bars (2.8 days) |
| R80 arm 5 C3 | M5 | 38 | 66 | +97.91 | −18.67 | +79.24 | −88 p (−56 $) | −82.9 | 797 bars |
| R50 arm 5 C3 | M5 | 35 | 60 | +94.50 | −18.67 | +75.83 | −88 p (−56 $) | −82.9 | 797 bars |
| R50 arm 5 C10 | M5 | 8 | 62 | +10.29 | −36.97 | −26.68 | −132 p (−83 $) | −120.0 | 1226 bars (4.3 days) |
| R50 arm 10 C10 | M5 | 15 | 87 | +75.71 | −22.47 | +53.24 | −97 p (−61 $) | −88.0 | 617 bars |
| R50 arm 5, C never | M5 | 11 | 64 | +16.61 | −36.97 | −20.36 | −154 p (−97 $) | −120.0 | 1226 bars |
| R95 arm 2.8 C3 | M1 | 40 | 90 | +60.43 | −24.37 | +36.06 | −112 p (−71 $) | −110.2 | 4378 bars (3 days) |
| R80 / R50 arm 5 C3 | M1 | 10 | 100 | +16.7 to +17.0 | −46.97 | −30 | −139 p (−88 $) | −138.2 | 7547 bars (5.2 days) |
| R50 arm 5 C10 / arm 10 C10 | M1 | 10 / 4 | 80 / 100 | +28.00 / +23.72 | −41.46 / −44.12 | −13 / −20 | −134 to −139 p | −130 to −134 | ~7500 bars |
| R50 arm 5, C never | M1 | 13 | 92 | +61.80 | +0.32 | +62.11 | −110 p (−70 $) | −91.1 | 5207 bars (3.6 days) |
| *with the 5 USD stop:* R50 arm 5 C3 | M5 / M1 | 175 / 468 | 46 / 56 | −129.21 / −445.59 | 0 | −129 / −445 | −112 p / −149 p | −23.5 / −34.9 | 69 / 240 bars |

**Reading**
- **It becomes "hold every loser until it comes back".** Trade count collapses to 4–40 in 11 days, and single trades stay open for 3–5 days.
  - Closed-trade stats look excellent (60–100 % wins), because a loser can only close by recovering first.
  - The losses sit in the trade still open at the end: −19 to −47 USD.
- **Risk is open-ended.**
  - Trades sat 83–138 pips against the position, up to −88 USD at 10k.
  - Equity drawdowns reached 86–154 pips (−54 to −97 USD), against −112 / −149 pips with the stop.
  - A sustained move against the position (a news trend, a central bank day) has no limit at all. This is the behaviour TASK 3 flagged in Strategy_6: losing trades are held until the market turns.
- **The positive totals are luck of the sample, not an edge.**
  - USDJPY ranged roughly 157–159 in Oct 7–21, so most adverse trades came back.
  - Totals swing from −30 to +79 USD depending on whether the last trade recovered before the data ended.
  - 4–40 trades is too few to measure anything.
- **Not recommended.** Some loss exit is needed. Follow-ups 3–4 show the useful form is a reversal signal (the ima30 slope turning) with a wide backstop (10–15 pips), not a tight flat stop.

## 4. Findings

1. **Exit 1 is `opp` with a rarely used extra exit.**
   - With a 3 USD limit it differs from `opp` by 12 trades and 4 USD.
   - A tighter limit makes things worse. At 1 USD (≈ 1.6 pips, inside M1 noise) gross pips fall from +150 to +63: it cuts trades that would have recovered.
   - A looser limit converges to `opp`.
   - It doesn't cap the worst trade either, because it isn't a stop.
2. **Exit 2 holds in the wrong place.**
   - With the 0.2 band, CLOSE goes through on most bars, so trade count stays near the live default.
   - Narrowing the band to 0.1 makes it hold more, and gross pips **collapse**: from +134 to +60 with ima30, and to +27 with ima60.
   - The inverse rule (`sloping`: hold in sideways, close when sloping) gives the best gross pips of any setup, +237. Adding a profit band to it gives +259.
   - So a candle counter-vote in a trend carries information; in a sideways market it's noise.
3. **Holding longer by itself trades small losses for bigger ones.** The task notes average losses of 1–2 USD and up to 5 USD. Every longer-holding variant raises the average loss: `opp` to −2.54 USD (−4.42 on M5), with 21 % of trades below −3 USD (50 % on M5). What it buys is fewer trades. That cuts total cost, but the per-trade edge doesn't grow.
4. **Giveback is the main leak.**
   - Under `opp` the average trade goes 6.3 pips in favour on M1 and 14.5 on M5, but closes at +0.27 and +0.54.
   - The entries work: the trend is identified, as the task says. The exits hand the move back, because nothing ever books a profit.
   - Exit 1 makes this worse, because it explicitly holds winners.
5. **No exit of this family closes the cost gap.** The best result is 0.28 p/trade on M1 and 0.54 on M5, against about 1.4 pips per trade of cost (gap G24).

## 5. Implementation plan

### Where the code goes

The task asks for a `peak_trough_sig_v3` with a "current trade value" input. I recommend against putting position state into the signal. The reasons:
- Signals (`capp/signals/`) are computed once per bar from bars alone. They are logged, compared and replayed without positions.
- V1-T57 already moved exit rules into `CStrategies.decide` as `close_when`.
- `decide()` already receives `total_trade_profits` and `position_side`.

So `peak_trough_sig_v2` stays as it is, and each exit becomes a `close_when` mode selected by a profile. A P&L-gated CLOSE doesn't change the executor policy (one position, no SL/TP, opposite closes), so no V1-T18/T19 redesign is needed. It does change the `CLAUDE.md` statement "no … PnL exit for Strategy_8", which should be updated if this is built.

### Option A: build both exits as specified, opt-in (small, about 1 hour)

| Piece | Change |
|---|---|
| `profiles.py` | `CLOSE_WHEN += ("loss", "trend")`; new fields `close_loss_pips` (default 4.7 ≈ 3 USD at 10k), `close_trend_ma` (30 or 60), `close_flat` (0.2), `hold_opp_in_trend` (bool); profiles `s8_candle_exit1` and `s8_candle_exit2` |
| `strategies.py` `decide()` | `loss`: CLOSE passes only if the position's open pips < −`close_loss_pips`. `trend`: CLOSE passes only if \|slope\| < flat or the slope opposes the side; optionally turn an opposite signal into NOSIG while the trend is with the trade. Reuse `_close_slope` with a configurable MA |
| Position P&L in pips | Add `position_pips` to `decide()`, filled by the replay from the entry price. Live, the executor knows the entry price, so pass it from `CTraderApp` too; fall back to `total_trade_profits / usd_per_pip` |
| Logging | `last_close_gate[sid]` (reason plus the value used), shown on the `Signals` line |
| Docs | V1-T60 entry in `design_v1.txt`, the `CLAUDE.md` profile list, and the policy wording above |
| Verification | Replay must reproduce the prototype rows above (e1_loss3: 527 / −374.22; e2_ma30_f0.2: 1242 / −1020.50) and leave every existing profile unchanged |

Expected value: low. It's useful only if you want to watch them live in a dry run.

### Option B (recommended): attack the giveback, keep `opp` entries and holds

1. **Profit lock on top of `opp`:** once the open profit has reached A pips (above cost, e.g. 4–6), close when it falls back to A − B pips, or on a CLOSE while in profit. This targets the 6 to 14 pips per trade that are currently handed back.
   - The existing `ProfitTrail` (3/2 ATR, V1-T49) is one version of this: `s8_candle_opp_trail` and `_trail63`.
   - On M5, `opp` + trail 6/3 was the best result so far at −31 USD (V1-T49). A pip-based lock with a cost floor hasn't been tried.
2. **Sloping + profit band** as the M1 candidate. It has the best gross pips (+259), so its weakness is trade count, not edge.
3. **Run on M5** (needs the live timeframe setting, V1-T01 subset). The same `opp` exit earns 0.54 p/trade on M5, twice the M1 figure. On M1 no exit rule closes the cost gap.
4. Check the winner on a **second data window** (60-day fetch, with the bot stopped) before running it live.

## 6. Decisions for you

1. Build Exit 1 and Exit 2 as opt-in profiles anyway (Option A), or skip them on this evidence?
2. Keep the exit in `close_when` (recommended) rather than in a new `peak_trough_sig_v3` signal?
3. Set the loss limit in pips (recommended, per the pips rule) or in USD?
4. Go ahead with Option B: a profit lock over `opp`, prototyped on M1 and M5 first?

The prototype script is at `/tmp/claude-1000/-home-azure-spaces-cTrader-cSanOpenAPI/a9d30550-44e0-46dd-bf79-2a10f1db0b88/scratchpad/t34.py`. It runs `tools/replay.py` with the exits patched in, without editing the repo, and the scratchpad may be cleared.
