# Where we stand — 2026-12-02 (TASK 31)

This report collects the ideas from TASK 26 to TASK 30 and the follow-up discussions of 2026-12-01/02, and records what was built, what the numbers say and what is still open.
- **Specs and as-built details:** `docs/design_v1.txt` (V1-T44 … V1-T57, gaps G23–G25).
- **Setup and run:** `CLAUDE.md`.

All replay numbers are USDJPY M1, `logs/bars/4_M1_2026-10-05_2026-10-21.csv`, trading from Oct 7 (≈ 11 trading days), 10k volume. Costs are 0.3 pip spread + 0.70 USD per round turn, about 1.4 pips per trade.

## 1. Summary

- **Entries are fine; exits and trade count are the problem.** The candle signal (`peak_trough_sig_v2`) has a positive gross edge, but it trades about 130 times a day and holds about 5 bars. That earns about 0.12 pips per trade gross against a cost of about 1.4 pips.
- **The firewall makes things better, but not enough.** It blocks entries in dead, whipsaw, flat or quiet markets. The best "entries only" setup earns 0.166 pips per trade. A firewall that only blocks entries cannot change how long a trade is held, and short holds are the real problem.
- **Changing exits does more than blocking entries.** Three exit rules held trades 2–5 times longer:
  - holding through counter-candle CLOSEs while ima30 is sideways (`sloping`)
  - closing only when the firewall also says NOTRADE (`fwclose`)
  - closing on an opposite signal only (`opp`)

  They raised the per-trade edge to 0.23–0.34 pips. That is the right direction, but still below the cost.
- **No setup makes money on M1 after costs.** The only positive replay is the swing mode: 28 trades, +46 USD, with large drawdowns (G23).
- **Strategy profiles (V1-T57) now bundle each candidate.** A profile holds the strategy, firewall and exit rule under one name, so any candidate can be run live with `--profile <name>`.

## 2. Live status

| Item | State |
|---|---|
| Process | `python main.py` from this root, restarted 2026-12-02 18:08 UTC (after the V1-T57 edits, so the profile code is live) |
| Profile | `s8_candle` (default): Strategy_8 candle, entry gate 0.6, CLOSE always, firewall **off** (would-be decisions logged) |
| Account | FxPro demo, USDJPY M1 only |
| Seeds | 2000-bar history; TodRVOL seeded 8576 bars / 8 days at 18:08 UTC |
| Live trades | Dec 1: 43 trades, +18.4 p gross, −19.54 USD net. Dec 2 (to 01:11 UTC): 21 trades, +13.9 p, −6.02 USD |

The live sample (64 trades, about 0.5 pips per trade gross, −25.56 USD) is too small to judge. It is consistent with replay: there is a gross edge, and costs take all of it.

## 3. Ideas and their status

| # | Idea (source) | Status | Result / evidence |
|---|---|---|---|
| 1 | Swing-structure peaks/troughs, latch until a structure break (TASK 21, V1-T44) | Built; opt-in `s8_swing` | 28 trades, +112.8 p, **+46.49 USD**; gives back winners (G23), fixes a–f pending (V1-T45) |
| 2 | Candle-body vote `peak_trough_sig_v2`: exponential weights, trend from the ima14 slope, peaks and troughs must agree (TASK 27, V1-T46) | Built; live | Raw: 1820 trades, −1490.55 USD |
| 3 | Minimum score 0.6 before entering (TASK 27, V1-T47) | Built; live | 1406 trades, 0.12 p/trade, −1145.36 USD |
| 4 | Exit on an opposite signal only, ignoring CLOSE (V1-T46 option) | Profile `s8_candle_opp` | 515 trades, 0.27 p/trade, 26 bars, −369.87 USD |
| 5 | Slower timeframe, M5 / M15 from M1 (V1-T48/T49) | Replay only (`--resample`) | M5 opp: 97 trades, 0.54 p/trade, −53 USD (Oct 8–21); live has no timeframe setting yet |
| 6 | Profit trail on top of opp (V1-T49) | Profiles `*_trail`, `*_trail63` | No variant is net positive; best is M5 6/3 at −31 USD |
| 7 | Tick-volume proxies: RVOL, time-of-day RVOL, CLV split, VPA, effort vs result, tick rule (TASK 28, V1-T50–T52) | Built and logged | No directional edge on M1 (48–52 % hit rate). Useful only as an **activity** gauge. Tick-rule pressure is still unjudged (G25) |
| 8 | Weakening-volume exit (V1-T53) | Studied, not built | Quiet bars reduce next-15-bar moves both ways (upside −37 %, downside −20 %): they mark "nothing happening", not a direction |
| 9 | Market regime UP / DOWN / SIDEWAYS from several lenses: structure, efficiency, ATR slope, volatility, ADX, MA, kinetic, distribution, trend, activity (TASK 29, V1-T54) | Built; logged every bar | Direction gate `rg:consensus`: 223 trades, −180.72 USD, but gross only +28 p. It cuts trades, not losses per trade. Gate off |
| 10 | Market firewall SPREAD → REGIME, TRADE / NOTRADE, direction-blind (TASK 30, V1-T55) | Built; off by default | `fw_regime` (dead or whipsaw): 1143 trades, −915.56 USD |
| 11 | "A trend must exist": \|EMA15 slope\| > 0.1 p/bar, either side, never matched to the signal (user, rev 3) | Built | `fw_trend_alive`: 1080 trades, 0.156 p/trade, −854.56 USD. EMA15 flickers: median open zone 3 bars, ~7 zones per hour |
| 12 | Volume stage: block entries when activity is quiet for the time of day (V1-T56) | Built; off by default | `fw_trend_alive_vol`: 976 trades, 0.166 p/trade, −765.93 USD (best entries-only setup) |
| 13 | Regime CLOSE overrides the inner signal (TASK 30 text) | **Not built** | The user decided on 2026-12-01 that the firewall never closes a trade. Idea 14 is the softer version |
| 14 | CLOSE only when the inner signal says CLOSE **and** the firewall says NOTRADE (2026-12-02) | Profiles `s8_candle_fwclose`, `_fwclose_vol` | 485 trades, 23 bars, 0.29 p/trade, **−343.55 USD** (the smallest loss of the candle setups) |
| 15 | CLOSE only on reversed candles while ima30 is sideways (user, 2026-12-02) | Replayed, rejected | 0.108 p/trade, worse than live. ima30 is "sideways" (≤ 0.2) on 80 % of bars |
| 16 | The inverse of 15: CLOSE only while ima30 is **sloping** (> 0.1 p/bar) | Profile `s8_candle_sloping` | 1028 trades, 9 bars, 42 % win (best), +237.1 p gross (best), −764.73 USD |
| 17 | Firewall owned by the strategy, one switch per strategy (2026-12-02, V1-T57) | Built | 33 profiles. Live and replay share one registry, and all old variants reproduce exactly |

## 4. Replay table (M1, Oct 7–21)

| Profile | Trades | Win % | Gross pips | p/trade | Bars held | Net USD |
|---|---|---|---|---|---|---|
| s8_candle (live) | 1406 | 36 | +167.2 | 0.12 | 5 | −1145.36 |
| s8_candle_fw_trend_alive_vol | 976 | 38 | +162.1 | 0.17 | 5 | −765.93 |
| s8_candle_sloping | 1028 | 42 | +237.1 | 0.23 | 9 | −764.73 |
| s8_candle_opp | 515 | 34 | +139.7 | 0.27 | 26 | −369.87 |
| s8_candle_fwclose | 485 | 36 | +139.1 | 0.29 | 23 | −343.55 |
| s8_candle_opp_fw_regime_vol | 415 | 35 | +140.4 | 0.34 | 28 | −280.44 |
| s8_candle_rg_consensus | 223 | 37 | +28.0 | 0.13 | 5 | −180.72 |
| s8_swing | 28 | 46 | +112.8 | 4.03 | 392 | +46.49 |

Gross pips stay in a narrow band (+130 to +240) across every candle setup. What changes is how many trades share that gross. Net USD therefore tracks trade count far more than signal quality.

## 5. What we learned

1. **M1 noise is mainly an exit problem.** Of the S8 candle exits, 1377 come from CLOSE and only 29 from an opposite signal. 72 % of those CLOSEs come from a weak counter-vote (score < 0.6). In the signal itself, CLOSE covers 32 % of bars and strong BUY/SELL 28.5 %.
2. **Blocking entries reduces the number of trades but does not extend holds.** Every entries-only firewall keeps the 5-bar hold time.
3. **Holding longer raises the per-trade edge.** Setups that hold 5 bars earn 0.12–0.17 p/trade, while every exit-side idea that holds 9–28 bars earns 0.23–0.34 p/trade.
4. **Direction gates (V1-T54) mostly remove good trades with the bad ones.** The gross edge drops roughly in proportion to the trades removed.
5. **Tick volume measures activity, not direction.** It works as a "quiet" veto, but not as a signal.
6. **The trend lens needs smoothing.** EMA15 changes state about 7 times per hour, so it can't serve as a "stay in the trade" condition as it is.

## 6. Open problems

- **G24 (cost):** no M1 candle setup covers about 1.4 pips per trade. To break even, a setup needs about 5× the current per-trade edge, or about 5× fewer trades with the same gross.
- **G23 (swing):** the only profitable mode gives back winners and has no profit exit. Fixes a–f are specified but not built.
- **G25 (tick-rule pressure):** a live-only measure, unjudged. It needs 1–2 weeks of `logs/tickvol_*.csv`, then `tools/tick_volume_eval.py`.
- **Small sample:** 11 days of M1. Every replay ranking above should be checked on a second window. The 60-day `--fetch` is pending: it uses the live token, so ask first.

## 7. Decisions waiting for the user

1. **Which profile runs live.**
   - Candidates: `s8_candle_fwclose` (smallest loss among the candle setups that act on CLOSE), `s8_candle_opp_fw_regime_vol` (smallest candle loss overall) and `s8_candle_sloping` (best win rate and gross pips).
   - The default stays `s8_candle` until you choose.
2. **Firewall defaults** (V1-T55 step 4, V1-T56 step 5): `fw_dead_or_whipsaw` vs `fw_trend_alive`, and whether the volume stage is on. These now belong to each profile rather than being global.
3. **Regime direction gate** (V1-T54 step 4): keep it off (recommended; see learning 4).
4. **Timeframe:** M1 is used on purpose for noise isolation. On M5 the opp setup earns 0.54 p/trade (−53 USD over Oct 8–21), against 0.27 p/trade (−370 USD) on M1. A live timeframe setting (V1-T01) would be needed to try it.

## 8. Recommended next steps

> **Update (user, 2026-12-02):** the market firewall is parked. Effort goes into fine-tuning the inner signals and their exits first; decision 2 and any next step that tunes the firewall wait until those exist. See `CLAUDE.md` "Direction of effort".

1. **Combine the exit rules.** Add a profile for `sloping` + the entries firewall (`fw_trend_alive_vol`), and one for `fwclose` + `sloping`. Each roughly halves the losses on its own side, so together they may stack. This is cheap with profiles.
2. **Smooth the trend lens.** Add hysteresis or require N bars in a state, then re-test `fw_trend*` and `sloping` with it.
3. **Second data window.** Fetch 60 days of bars while the bot is stopped, and replay every profile on M1 and M5 before choosing a live profile.
4. **Live timeframe setting** (V1-T01 subset) so an M5 profile can run.
5. **Swing fixes (V1-T45 a–f):** this is the only mode with a positive net, and its exit is the known weakness.
