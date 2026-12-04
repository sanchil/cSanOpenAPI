# TASK 44 — Slope retention signal (closeOnProfitPercentageSIG on |slope|): review, port, replay

Date: 2026-12-03. Status: **ported (V1-T68)** as `SlopeRetention` in `capp/signals/slope_thermostat.py`. `T_SIG.slope_analyzer_sig` carries it (logged only), and no strategy uses it.

## 1. The MQ4 version

The signal described in TASK 44 is MQ4's **`SlopeSingle::analyze`** (line 7220), called as:

```
slopeAnalyzerSIG = slopesing.analyze(imaSlope120Data, atr[1])   // line 2272
```

It reads the IMA120 slope over 5 bars and keeps its own state (BUY / SELL / flat plus the peak slope):

| Step | MQ4 rule |
|---|---|
| Floor | \|slope\| < EXIT_GATE (5.6) → CLOSE if in a trade, else NOSIG |
| Spark (entry) | flat and \|slope\| > ENTRY_GATE (7) and > max(0.5 · ATR pips, 1) → BUY / SELL by sign; peak = slope |
| Hold | a new extreme raises the peak; the side is kept while slope ≥ peak · leash |
| Decay exit | slope < peak · leash → CLOSE, on the first bar |

The leash is dynamic: 0.65 + 0.25 · clamp((peak − 7) / 18), so slow grinds get a loose leash and spikes a tight one. This is the same leash as `tradeSlopeSIG` v8 (TASK 42) and the same idea as `closeOnProfitPercentageSIG` (TASK 35), with the slope in place of profit.

**Against the TASK 44 description:**
- **Trade in the direction of a growing |slope|:** yes (the spark).
- **Track the max:** yes (the peak).
- **Measure decay against the max:** yes (the leash).
- **"Stays decayed for a set period":** missing. MQ4 exits on the first bar below the line.

**Defects:** the same units bug as TASK 42. The slope is already in pips/bar but is divided by the pip size again.
- On USDJPY, ENTRY 7 / EXIT 5.6 mean **0.07 / 0.056 pips/bar**.
- The ATR test compares those ×100 units with ATR in pips, so it is effectively off.

## 2. The port

`SlopeRetention(period=120, span=5, entry_gate=0.07, exit_gate=0.056, atr_entry=0, leash=None (MQ4 dynamic) | fixed fraction, decay_bars=1)`:
- **Units:** everything is in pips/bar. The defaults reproduce MQ4's effective USDJPY behaviour.
- **`decay_bars=N`:** close only after N bars in a row below the retention line; a bar back above it resets the count (your "stays decayed for a set period").
- **`follow(ind, side)`:** the exit-only mode for a trade opened by another signal.
  - Tracking starts at the fill.
  - The peak starts at the exit gate, so a slope that never supports the trade also counts as decay.
- Checked by hand on synthetic slopes: the MQ4 rule, decay 3 and a fixed 0.5 line.

## 3. Replay

**Setup:** USDJPY, 60 days (2026-10-06..12-03). One position, no SL / TP; the decision is taken on the closed bar and filled at the next open. Net of 0.3 p + 0.70 USD per trade, mtm includes the open trade.

**As a stand-alone signal** (opens and closes by itself):

| variant | M1 trades | M1 mtm USD | M5 mtm USD | M15 mtm USD |
|---|---|---|---|---|
| MQ4 (IMA120, dynamic leash, decay 1) | 1278 | −1388.78 | −810.61 | −545.23 |
| IMA120, dynamic, decay 5 | 970 | −1072.79 | −529.72 | −413.66 |
| IMA120, fixed 0.5, decay 3 | 623 | −750.57 | −454.25 | −428.00 |
| IMA240, fixed 0.5, decay 5 | 232 | **−356.35** | −431.27 | −485.20 |
| IMA30, gates 0.2 / 0.1, fixed 0.5, decay 5 | 754 | −790.31 | −517.56 | **−420.92** |
| IMA30, MQ4 rules | 5267 | −4931.57 | −1902.11 | −1029.38 |

**As an exit added to `s10_guard`** (candle-vote entries; CLOSE when the slope has decayed):

| variant | M1 trades | M1 gross p | M1 mtm USD | M1 worst p | M5 mtm USD | M5 worst p | M15 mtm USD | M15 worst p |
|---|---|---|---|---|---|---|---|---|
| s10_guard (no slope exit) | 220 | +780 | **+297.26** | −55.5 | **−27.42** | −364.6 | **−124.02** | −372.4 |
| + IMA30, fixed 0.5, decay 5 | 3797 | +328 | −3171.96 | −34.0 | −1161.33 | −52.0 | −527.61 | −64.2 |
| + IMA30, fixed 0.3, decay 10 | 2712 | −336 | −2627.11 | −41.1 | −929.73 | −55.3 | −305.22 | −73.5 |
| + IMA120, fixed 0.5, decay 5 | 3886 | +101 | −3395.17 | −36.5 | −933.75 | −47.9 | −544.69 | −62.1 |

## 4. Findings

1. **Stand-alone, it loses everywhere, and gross pips are negative.**
   - It does best on slow MAs with a loose line and a decay period: IMA240, 0.5, decay 5 is −356 USD on M1.
   - Your "stays decayed" rule helps every time (MQ4 IMA120 on M1: −1389 → −1073 with decay 5), but it doesn't create an edge.
   - The slope of an MA confirms a move only after part of it has happened. The decay then fires on the first real pullback, so the win rate is 25–40 %.
   - Larger timeframes are not better here: M15 loses as much as M5.
2. **As an exit it does what an exit should, but the churn kills it.**
   - It caps the tail: the worst trade on M5 goes from −365 p to −48 p, and on M15 from −372 p to −64 p.
   - But the candle vote re-enters at once, so trades go from 220 to 2,700–3,900 on M1. Costs (≈ 1.4 p per round trip) eat the remaining gross pips.
   - This is the same re-entry churn as Exit 5 in TASK 39.
3. **What would have to come with it, if you want it as a loss cover:** a re-entry rule after a slope-decay exit.
   - For example: no new entry for K bars, or none in the same direction until the slope sets a new peak.
   - Or use it only once the trade is N pips under water (the TASK 38 "depth" idea).
   - Neither is built.

## 5. Verdict

- **Imported:** `SlopeRetention` is the clean, unit-correct version of MQ4's `SlopeSingle`, with your decay period added. It fills `T_SIG.slope_analyzer_sig` (IMA120, MQ4 rules) for logging and comparison. No strategy uses it.
- **Not a trading signal on its own on USDJPY M1–M15.**
- **Possible exit or disaster cover only together with a re-entry rule.** If wanted, that is the next replay to run: `s10_guard` + slope-retention exit + re-entry cooldown, on M5 / M15.

Prototypes: `/tmp/claude-1000/-home-azure-spaces-cTrader-cSanOpenAPI/a9d30550-44e0-46dd-bf79-2a10f1db0b88/scratchpad/t44.py` (stand-alone) and `t44x.py` (exit on `s10_guard`), args `<minutes> <bars.csv>` (scratch, may be cleared).

## 6. Follow-up (2026-12-03): loss covers on `s10_guard` (stops)

**Setup:** USDJPY, 60 days, `s10_guard` entries and profit exits, plus one loss cover.
- The stop is checked on the closed bar's close and filled at the next open (no intrabar stop).
- "× ATR" uses the ATR at entry.
- The lock blocks a new entry on the stopped side until the IMA240 slope turns back that way.
- Net of 0.3 p + 0.70 USD per trade; mtm includes the open trade.

| variant | M1 stops | M1 mtm USD | M1 maxDD p | M5 stops | M5 mtm USD | M5 maxDD p | M15 stops | M15 mtm USD | M15 maxDD p |
|---|---|---|---|---|---|---|---|---|---|
| no stop (`s10_guard`) | 0 | **+297.26** | −248 | 0 | −27.42 | −448 | 0 | −124.02 | −449 |
| 16 p (≈ 10 USD) | 254 | −1104.65 | −268 | 137 | −612.14 | −485 | 94 | −585.04 | −607 |
| 30 p | 92 | −698.11 | −354 | 64 | −485.22 | −402 | 42 | −297.58 | −263 |
| 50 p | 44 | −564.77 | −640 | 31 | −426.24 | −365 | 23 | −310.18 | −458 |
| 100 p | 8 | +68.31 | −360 | 10 | −262.28 | −508 | 12 | −575.54 | −840 |
| 10 × ATR | 157 | −1006.24 | −463 | 30 | −427.90 | −432 | 11 | −323.64 | −447 |
| 20 × ATR | 36 | −313.26 | −322 | 4 | **−19.04** | **−271** | 2 | −100.47 | −400 |
| 20 × ATR + lock | 37 | −492.29 | −485 | 5 | −67.28 | −346 | 2 | **−82.04** | −363 |
| 40 × ATR | 7 | +92.29 | **−205** | 1 | −52.01 | −452 | 0 | = no stop | = no stop |
| deep 30 p + IMA240 slope against × 5 (+ lock) | 86–91 | −743…−803 | −408…−429 | 40–46 | −437…−498 | −312…−386 | 26–30 | −320…−407 | −408…−464 |

Average bar range: M1 1.9 p, M5 4.6 p, M15 8.3 p. So 20 × ATR ≈ 40 / 90 / 165 p and 40 × ATR ≈ 80 / 185 / 330 p.

**Findings:**
1. **On M1 every stop costs money.**
   - The cheapest are 40 × ATR (≈ 80 p; 7 stops, +92 USD) and 100 p (8 stops, +68 USD), against +297 without a stop.
   - Each stop realises a loss that would have recovered (on M1 14 of 14 trades at −40 p came back) and resets the trade sequence.
   - The 10 USD stop (16 p) is the worst variant on every timeframe: 254 stops on M1, −1105 USD.
2. **On M5 / M15 a wide ATR stop is about free and lowers drawdown.**
   - 20 × ATR: M5 −19 vs −27 USD with maxDD −271 vs −448 p; M15 −100 vs −124 USD. With the lock, M15 is −82 USD.
   - It hits only 2–5 times and cuts the stuck Oct 30 SELL.
   - It does not make M5 / M15 profitable.
3. **Tight and middle stops (16–75 p, 10 × ATR) lose everywhere,** and so do the deep slow-slope exits. They fire in drawdowns that recover, and the re-entries add costs.
4. **The re-entry lock is not consistent:** it helps on M15, hurts on M1 and M5.

**Verdict:**
- **Disaster cover:** if one is wanted, scale it by ATR, at about 20 × ATR on M5 / M15 and 40 × ATR on M1. It is insurance with a cost on M1 (≈ −205 USD over these 60 days) and little or none on M5 / M15.
- **The 10 USD stop doesn't suit this strategy.**
- **Caveat:** one 60-day window, where one or two trades decide totals.

Prototype: `/tmp/claude-1000/-home-azure-spaces-cTrader-cSanOpenAPI/a9d30550-44e0-46dd-bf79-2a10f1db0b88/scratchpad/stops.py <minutes> <bars.csv>` (scratch).

## 7. Follow-up (2026-12-03): exit when the close crosses IMA120 / IMA240

**Setup:** as in §6. `s10_guard` entries and profit exits, plus an MA exit. Variants:
- **A:** close on the wrong side of the MA → CLOSE.
- **B:** a real cross after entry (the close must first be on the right side) → CLOSE.
- **C:** B, only while the trade is at a loss.
- **E:** entries only on the right side of the MA, plus A. The gate also works as a re-entry lock. Tested with and without a 1 ATR buffer.

| variant | M1 trades | M1 mtm USD | M5 trades | M5 mtm USD | M15 trades | M15 mtm USD |
|---|---|---|---|---|---|---|
| no MA exit (`s10_guard`) | 220 | **+297.26** | 87 | **−27.42** | 38 | **−124.02** |
| A wrong side IMA120 / IMA240 | 3184 / 2774 | −3013 / −2880 | 868 / 777 | −1144 / −1003 | 294 / 277 | −513 / −495 |
| B cross IMA120 / IMA240 | 2234 / 1843 | −1968 / −1473 | 637 / 500 | −699 / −461 | 234 / 191 | −448 / −494 |
| C cross, loss only, IMA120 / IMA240 | 2224 / 1833 | −1958 / −1488 | 636 / 499 | −694 / −460 | 234 / 190 | −448 / −484 |
| E gate + side + 1 ATR buffer, IMA120 / IMA240 | 1965 / 1624 | −2054 / −1856 | 563 / 460 | −904 / −708 | 191 / 169 | −392 / −394 |

**Findings:**
1. **Every variant is far worse than no exit, on every timeframe.**
2. **Price crosses even a 240-bar SMMA very often:** 466–1,749 MA exits on M1 and 29–386 on M5 in 60 days.
3. **Each cross realises a pullback loss, and the candle vote re-enters at once.**
   - Trades multiply by 5–15 ×, and costs (≈ 1.4 p each) dominate.
   - On M1, B on IMA240 is still +265 p gross, but 1,843 trades cost about 2,600 p.
4. **The entry gate and the 1 ATR buffer reduce churn only partly.**
5. **"Loss only" (C) is the same as B,** because the price is below the MA almost only when the trade is losing.

**Verdict:** an MA-cross exit is the simplest loss cover. On USDJPY M1–M15 with these entries it behaves like the tight stops in §6: it cuts trades that would have recovered. It is not a candidate.

Prototype: `/tmp/claude-1000/-home-azure-spaces-cTrader-cSanOpenAPI/a9d30550-44e0-46dd-bf79-2a10f1db0b88/scratchpad/macross.py <minutes> <bars.csv>` (scratch).
