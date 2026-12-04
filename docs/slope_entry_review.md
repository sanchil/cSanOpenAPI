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
