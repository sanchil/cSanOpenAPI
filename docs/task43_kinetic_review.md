# TASK 43 — kineticAccelerationSIG: review, hold variant, replay

Date: 2026-12-03. Status: **already imported** (TASK 3 / 4 / 9). TASK 43 adds the missing "decay for some time" hold as `KineticThermostat` (V1-T67, opt-in class, wired to no strategy).

## 1. The MQ4 signal

MQ4 calls it as `kineticAccelerationSIG(f, s, zone, close_limit)` (line 3537). The inputs are two slopes of the **same** MA, both ending at the last closed bar (`slopeVal(ima, 5, 21)`, pips/bar):
- f = the active end (last 5 bars)
- s = the average (last 21 bars)

It is used twice:
- `baseSlopeSIG`: IMA240, zone 0.015, close −0.06
- `slope30SIG`: IMA30, zone 0.015, close −0.2

With r = (f − s) / s:

| Condition | Output |
|---|---|
| \|s\| ≤ zone | CLOSE (flat market) |
| r ≥ −0.05 | BUY / SELL by the sign of f |
| r < close limit | CLOSE |
| otherwise | NOSIG (hold band) |

It is stateless: one bar below the close limit closes the trade.

**Against the TASK 43 description:**
- **"Active slope compared to an average; spreading and steeper → BUY in an up trend, SELL in a down trend":** yes, r > 0 means the active end is steeper than the average. The open gate (−0.05) also lets it enter a curve that has already slowed by up to 5 %.
- **"Exit if the active slope decays for some time within a percentage":** only the percentage is there (the close limit). "For some time" is missing: MQ4 closes on the first bar.
- **Units and the hold band:** the zone (0.015 pips/bar) is fixed across timeframes and symbols. The base signal's hold band is 1 point wide (−0.05 to −0.06), so it chatters (TASK 3 review).
- **Relation to the thermostat (TASK 42):** this is the same idea on one MA. The ratio f/s of the TASK 42 thermostat compares two MAs; here r + 1 = f/s compares two windows of one MA.

## 2. What exists in the bot

| Version | Where | What it is |
|---|---|---|
| MQ4 port | `SanSignals.kinetic_acceleration_sig` → `T_SIG.base_slope_sig` (IMA240), `slope30_sig` (IMA30) | exact MQ4 (TASK 3); Strategy_6 |
| v1 | `kinetic_acceleration_sig_v1` → `base_slope_sig_v1`, `slope30_sig_v1` | ATR-normalised acceleration, flat regime with hysteresis (TASK 3 / 4); Strategy_7 |
| v2 | `kinetic_acceleration_sig_v2` → `base_slope_sig_v2` (IMA120) | tail vs the history *before* the tail, so no window overlap (TASK 9); Strategy_9 |
| **hold (new)** | `capp/signals/slope_thermostat.py` `KineticThermostat` | MQ4 gates plus in-trade state and `decay_bars` (TASK 43) |

`KineticThermostat(period=30, fast_span=5, slow_span=21, flat=0.015, open_limit=−0.05, close_limit=−0.2, decay_bars=1)`:
- **Entry:** when flat and f·s > 0 and r ≥ open_limit, BUY / SELL.
- **Flat:** |s| ≤ flat → CLOSE when in a trade.
- **Reversal:** the average slope s turns against the trade → CLOSE at once.
- **Decay:** r < close_limit for `decay_bars` bars in a row → CLOSE. Any bar back at or above the limit resets the count.

`decay_bars=1` reproduces MQ4 exactly under one-position execution (replay: identical trades and totals, see §3).

## 3. Replay

**Setup:**
- USDJPY, 60 days (2026-10-06..12-03), each signal traded on its own.
- One position and no SL / TP. The decision is taken on the closed bar and filled at the next open. BUY / SELL opens and an opposite signal only closes. CLOSE / SIDEWAYS closes; NOSIG holds.
- Net of 0.3 p + 0.70 USD per trade. mtm includes the open trade.

| variant | M1 trades | M1 mtm USD | M5 mtm USD | M15 mtm USD |
|---|---|---|---|---|
| MQ4 base (IMA240, −0.06) | 1537 | −1681.05 | −662.94 | −425.56 |
| MQ4 slope30 (IMA30, −0.2) | 2126 | −2115.06 | −675.14 | −456.00 |
| v1 IMA240 (Strategy_7) | 399 | **−637.58** | −329.62 | **−150.71** |
| v2 IMA120 (Strategy_9) | 709 | −1001.88 | −337.18 | −294.71 |
| hold IMA30, −0.2, decay 1 (= MQ4) | 2126 | −2115.06 | −675.14 | −456.00 |
| hold IMA30, −0.2, decay 5 | 1862 | −1931.78 | −577.19 | −358.52 |
| hold IMA30, −0.5, decay 3 | 1590 | −1664.79 | −553.35 | −382.03 |
| hold IMA120, −0.3, decay 3 | 976 | −1151.05 | −491.54 | −467.43 |
| hold IMA240, −0.3, decay 5 | 601 | −1108.01 | −464.46 | −338.02 |

Reference over the same 60 days: `s10_guard` M1 +297.26 USD.

**Findings:**
1. **No version makes money on any timeframe, and gross pips are negative too** (−250 to −900 p). Costs make it worse but don't cause it.
2. **The decay hold does what was asked, but helps only a little.** On IMA30, waiting 3–5 bars or widening the limit to −0.5 cuts trades by 10–25 % and losses by 10–20 % (M1 −2115 → −1665). It doesn't turn the signal positive.
3. **Why it can't:** the active 5-bar slope is part of the 21-bar average, so r is a smoothed second derivative of an MA that already lags. It confirms a move after the move. It then sits through pullbacks that look identical to the start of a reversal.
4. **The best of the family is v1 on IMA240 (Strategy_7)**, the most conservative: fewest trades, smallest loss. That matches TASK 9's observation that it "doesn't give losses" — but on 60 days it still loses.
5. **The same conclusion as TASK 42.** MA-slope signals (two MAs, or one MA over two windows) are late on USDJPY M1–M15. Their exits don't help the candle-vote entries either (TASK 34 / 37 / 38).

## 4. Verdict

- **Imported:** all three variants were already in `T_SIG` and used by Strategy_6 / 7 / 9. The TASK 43 hold-with-decay is now available as `KineticThermostat`.
- **Not used:** no strategy or profile uses it. As an entry or exit signal it doesn't earn on this data.
- **Possible use:** as a feature. `r`, f and s per MA are cheap columns for the TASK 41 dataset if an ML model is tried later.

Prototype: `/tmp/claude-1000/-home-azure-spaces-cTrader-cSanOpenAPI/a9d30550-44e0-46dd-bf79-2a10f1db0b88/scratchpad/t43.py <minutes> <bars.csv>` (scratch, may be cleared).
