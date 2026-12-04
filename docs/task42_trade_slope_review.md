# TASK 42 — tradeSlopeSIG (MQ4 slope "thermostat"): review, port, replay

Date: 2026-12-03. Status: **ported to the signal layer (V1-T66), wired into `T_SIG.trade_slope_sig`, used by no strategy.**

## 1. Which version is live in MQ4

`tradeSlopeSIG_v5` exists (line 4555), but the call in `SS::update` is commented out (line 2260). The live call is:

```
tradeSlopeSIG = slopedouble.tradeSlopeSIG(imaSlope120Data, baseSlopeData, atr[1], magic);   // line 2261
```

That is `SlopeDouble::tradeSlopeSIG` (line 7336, headed "tradeSlopeSIG_v8 – Pure Sentiment (No TP/SL) Thermostat"). Fast = IMA120 slope and slow = IMA240 slope, each `slopeVal(5, 21).val1` (pips/bar over 5 bars). The cBot (`CSignal.cs:1172`) ports v8 line for line. So **v8 was ported**; v5 is described below for comparison.

## 2. The algorithm

**v8 (live).** ratio = fast / slow. The signal keeps its own "in trade" memory: `m_peakRatio > 0`.

| Step | Rule |
|---|---|
| Structural floor | in trade and \|slow\| < EXIT_GATE (5) → CLOSE; not in trade and \|slow\| < ENTRY_GATE (7) → NOSIG |
| Regime veto (entry) | \|slow\| / ATR ≤ 0.09 · (1 − 0.12 k) → NOSIG; k = atrKineticNorm (ATR pips / 30 pips·√(TF/15)) |
| Spark (entry) | ratio > 1.12 → BUY / SELL by the fast slope's sign; peak = min(ratio, 2.0) |
| Flow (hold) | peak = max(peak, ratio); ratio ≥ peak · leash → keep BUY / SELL. leash = 0.65…0.90, wider for steeper slow slopes |
| Exhaustion | otherwise → CLOSE and reset |

The "emergency brake" (fast and slow slopes of opposite sign → CLOSE) is commented out. A negative ratio still closes through the leash, though.

**v5 (unused).** Similar idea with more machinery:
- a 5-step regime from |slow| / ATR, shifted by atrKinetic
- CLOSERATIO 1.45 → 0.89 by regime, as a hard floor
- PEAK_DROP = volatility-adaptive retention (0.72–0.975) times the peak
- an "ignition" override
- a flat branch on the fast slope

It also resets the peak when no order with the magic number is open.

**Against the TASK 42 description:**
- **"Two aligned indicators must agree; disagreement exits":** yes. ratio ≤ 0 (opposite slopes) is below any leash.
- **"The quantum of disagreement depends on efficiency ratio, ATR, timeframe":** partly. The leash depends on the slow slope's steepness, and the veto and v5's regimes on ATR. There is no efficiency ratio in v8.
- **"ima14 above ima20, slope of ima14 > ima20 for ~5 candles":** not in the code. The spark is one bar of fast slope > 1.12 × slow slope, and the MAs' order is never checked.
- **"Converging is no reason to exit; exit on decay that stays decayed for N bars without revival":** not in the code. v8 closes on the **first** bar below the leash; v5 likewise.

## 3. Defects found in the MQ4 code

1. **Units (pips divided by pips).** `slopeVal.val1` is already in pips/bar, but v8 divides it by the pip size again (`absSlowPips`).
   - On USDJPY, ENTRY 7 / EXIT 5 therefore mean **0.07 / 0.05 pips/bar**; on EURUSD, 0.0007 / 0.0005.
   - The veto compares pips/bar with a price-unit ATR. On JPY it passes everything above about 0.002 pips/bar, so it is a no-op.
   - v5 has the same mix: `s = absSlow / atr`, and MIN_SLOW = 0.25 × pip size against a pips value.
2. **Ghost entry.** v8 sets `peak = ratio` *before* the spark test.
   - When not in trade, a ratio in (0, 1.12] returns NOSIG but leaves peak > 0.
   - The next bar is then "in trade" and returns BUY / SELL without ever passing the spark.
   - Confirmed on synthetic slopes. On 60 days of M1 it adds 65 of 312 trades (MQ4 312 vs fixed 247).
3. **State is not tied to the position.** "In trade" is the signal's own memory. The sync with real orders is commented out (`OrdersTotalByMagic` reset), and the strategy calls `reset()` on its own closes. A strategy that opens on another signal would read BUY / SELL / NOSIG from a thermostat that thinks it is flat.
4. **Fixed pip gates across timeframes.** 0.07 pips/bar means something very different on M1 and M15. v5's comment says "timeframe agnostic", but its gates aren't.

## 4. The port (`capp/signals/slope_thermostat.py`, V1-T66)

`SlopeThermostat(fast=120, slow=240, span=5, entry_gate=0.07, exit_gate=0.05, speed_span=0.18, spark=1.12, peak_cap=2.0, leash 0.65 + 0.25·speed, veto_atr=0.0, decay_bars=1, require_order=False, ghost_entry=False)`.

`update(ind, shift=1)` returns:
- **BUY / SELL:** a spark entry, or in trade and holding
- **CLOSE:** the structural floor or exhaustion
- **NOSIG:** otherwise

State is kept per symbol, and bars are deduplicated by bar time, so reseeds don't step the state twice.

**Deviations from MQ4:**
- **Pips throughout.** The defaults reproduce MQ4's *effective* JPY values. The veto is ATR-normalised and off by default, as it effectively was on JPY.
- **Ghost entry fixed** (`ghost_entry=True` restores MQ4).
- **Opt-in extras from the TASK 42 description:**
  - `decay_bars=N`: close only after N bars in a row below the leash; a bar back above it (a revival) resets the count.
  - `require_order`: a spark needs the fast MA above the slow MA for BUY, below for SELL.
  - `veto_atr`: the ATR veto, in consistent units.

`SanSignals.init_sig` fills `T_SIG.trade_slope_sig` with the MQ4 pair (IMA120 / IMA240). No strategy reads it. It appears only in the `--log-level debug` T_SIG dump.

## 5. Replay: the thermostat as a stand-alone strategy

**Setup:**
- USDJPY, 60 days (2026-10-06..12-03).
- One position and no SL / TP. The decision is taken on the closed bar and filled at the next open; an opposite signal only closes.
- Net of 0.3 p + 0.70 USD per trade. mtm includes the open trade.
- There is no IMA 20, so the TASK's example "ima14 / ima20" is tested as 14 / 30.

| TF | variant | trades | win % | gross p | mtm USD | maxDD p |
|---|---|---|---|---|---|---|
| M1 | MQ4 120/240 (with ghost entry) | 312 | 35 | −109 | −346.90 | −611 |
| M1 | 120/240 fixed | 247 | 34 | −147 | −312.98 | −584 |
| M1 | 120/240 decay 5 | 233 | 33 | −150 | **−302.30** | −560 |
| M1 | 60/120 decay 3 | 666 | 34 | −320 | −795.49 | −1345 |
| M1 | 30/60 decay 3 | 1541 | 38 | −305 | −1564.15 | −2509 |
| M1 | 14/30 decay 5 + MA order | 2464 | 41 | −308 | −2387.74 | −3804 |
| M1 | 14/30 decay 5 + veto 0.09 ATR | 1599 | 41 | −384 | −1666.21 | −2669 |
| M5 | MQ4 120/240 (with ghost entry) | 215 | 27 | −553 | −541.12 | −920 |
| M5 | 120/240 decay 5 | 139 | 30 | −487 | −432.09 | −788 |
| M5 | 14/30 decay 5 + veto 0.09 ATR | 302 | 46 | −216 | **−405.73** | −728 |
| M15 | MQ4 120/240 (with ghost entry) | 105 | 30 | −793 | −596.87 | −1028 |
| M15 | 14/30 decay 5 + veto 0.09 ATR | 97 | 42 | −64 | **−127.02** | −311 |
| M15 | 60/120 decay 3 | 150 | 38 | −333 | −344.27 | −677 |

Reference over the same 60 days: `s10_guard` M1 mtm +297.26 USD (TASK 40 §7).

**Findings:**
1. **Every variant loses on every timeframe, before costs too** (gross pips negative). This is not a cost or a tuning problem. As an entry and exit signal on its own, the thermostat has no edge on USDJPY over these 60 days.
2. **Its entries come late.** A spark needs the slope of a slow MA (IMA120 / IMA240) to be steeper than the slope of a slower one, so a move is well under way first. The win rate is 27–35 % with the MQ4 pair.
3. **Sustained-decay exits (your "stays decayed without revival") help a little** on the slow pairs (M1 120/240: −313 → −302; M5: −470 → −432). They don't help on the fast pairs. With 14/30 on M1, 3–4 bars of decay is often the start of a reversal, not noise.
4. **Faster pairs (14/30, 30/60) on M1 churn:** 1,500–3,700 trades, and costs dominate. The ATR veto and the MA-order condition cut trades by a third, but they don't create an edge.
5. **Fixing the ghost entry helps slightly everywhere** (M1 −347 → −313, M5 −541 → −470, M15 −597 → −560).

## 6. Verdict and options

- **Ported faithfully, with the unit and ghost-entry defects fixed.** It is available as `T_SIG.trade_slope_sig` and as a `SlopeThermostat` object with its parameters.
- **It is not a candidate entry signal.** The candle vote (`peak_trough_sig_v2`) stays the entry.
- **Its intended role in MQ4 was an exit "thermostat",** so that is the remaining question. Using it as an exit for a trade opened by another signal needs a change: the thermostat must follow the real position (start "in trade" at the fill, with the peak seeded from the current ratio) rather than its own spark. That is a small `observe(side)` hook, and it could be replayed as an exit for Strategy_10 the way TASK 37–39 were. Given that the exit-slope ideas of TASK 34 / 37 / 38 all lost and that you prefer simple, manual exits for now, I haven't built that.

**Decisions for you:**
1. Replay it as an exit for `s10_guard` entries, synced to the real position?
2. Or leave it as a logged signal only, as now?

Prototype: `/tmp/claude-1000/-home-azure-spaces-cTrader-cSanOpenAPI/a9d30550-44e0-46dd-bf79-2a10f1db0b88/scratchpad/t42ts.py <minutes> <bars.csv>` (scratch, may be cleared).
