# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository. The repository is **`~/spaces/cTrader/cSanOpenAPI`**: a git repo with a GitHub remote, and the only working folder. All paths below are relative to this root unless they start with `~`.

**Where each kind of information lives (one owner per topic):**
- **`CLAUDE.md` (this file):** project structure, environment setup, credentials and env vars, how to run, verify and troubleshoot, where the bot runs, and working conventions. Update it whenever defaults, files, commands or the run location change.
- **`docs/design_v1.txt`:** the blueprint. Architecture contracts, signal and strategy specs, invariants, gaps (G#), task specs and the status board (V1-T#), and replay results. Don't duplicate specs or results here; point to them.
- **`docs/TASKS.txt`:** the user's task requests (TASK N). Read-only for Claude unless asked, and never copied into the other two.

**History.** Until 2026-12-01 the work happened in `~/spaces/cTrader/claude/claudeApp_v1`, and this repo was a mirror kept in sync by copying. That folder is now a **retired, read-only archive**: don't edit it or sync to it. The workspace `~/spaces/cTrader/claude/` keeps only a pointer `CLAUDE.md`, an old `TASKS.txt` copy and `code_base/`. "claudeApp_v1" in older tasks and design entries means this code base.

## What this project is

The goal is to port the **live execution path** of an MQ4 trading EA (and its partial C# cBot port) to Python on the **cTrader Open API**. Port the behavior, not every line. MQ4 has a lot of unused code, and only the path that starts at `HSIG::initSIG` matters. Since TASK 21 the live strategy is an intentional non-MQ4 design: Strategy_2's candle vote, and since 2026-12-03 Strategy_1 (`guard`, the default profile since tag `v0.2-s10-guard`), which opens on the same vote and exits on profit only. Strategy_3 remains the MQ4-parity baseline.

- **`docs/TASKS.txt`:** the user's numbered task list. Requests like "execute TASK N" refer to it. Task inputs live in `docs/inputs/`; trade screenshots and logs live in `logs/`.
- **The app:** this folder. Its internal name is "grokApp_v6". The trade label is `cSanOpenAPI` (set by `CTraderApp`, overriding `OrderExecutor`'s own default `GrokApp`).
- **MQ4 reference:** `code_references/mq4/code_base_v98.txt` (~18k lines; also `~/spaces/cTrader/code_base/mq4_code_base_v98.txt`). This is the original source and the reference for behavior. Useful anchors: `class SanStrategies`, `class SanSignals`, `class HSIG`, `HSIG::initSIG`, `class MarketMetrics`, `class Stats` (`slopeVal`, `computeStencilKinematics`), `class SanUtils` (`getTotalTradeProfits`), `class CircularBuffer`. Use grep; the file is too large to read whole.
- **C# reference:** `code_references/cBot/` (`PhyBot.cs`, `CSignal.cs`, `CStrategies.cs`, `CStats.cs`, `CTypes.cs`, `PhysicsEngine.cs`). The concatenated version is `~/spaces/cTrader/code_base/cb_v1_v2.txt`.
- **Git:**
  - Working branch `feature/f1`, remote `origin` = github.com/sanchil/cSanOpenAPI.
  - Check `git log -1` and `git status` before quoting commits.
  - Commit or push only when the user asks.
  - Ignored, so never committed: `.env`, `logs/`, `data/`, `env_setup.txt`, `.claude/settings.local.json`, and **everything in `docs/inputs/`** (its own `.gitignore`; task inputs such as screenshots, statements and resumes are local only). `ctrader_6.png` and `peak_trough_sig_v2.txt` were committed before that rule and stay tracked until removed.
  - Before any commit, scan staged files for credentials.

The reference sources are read-only.

## Direction of effort (user, 2026-12-02)

**Focus now: fine-tune the inner signals.** Entries from simple slope or peak/trough signals are accurate; the exits and the trade count are what lose money on M1 (`docs/current_report.md`). Work goes into the inner signals and their exit rules (Strategy_2 candle, `close_when`, profiles), judged with `tools/replay.py`.

**Profiles by timeframe (user, TASK 102, 2026-12-11).** M1–H1: `touch`, `zigzag_logit`, `touch_logit`. H4 / D1: `zigzag_split`, `candle_split`. On the noisier frames (M1–H1) work on: more trades, and fewer losses from stuck trades and from costs (spread + commission + swap). Analysis and levers: `docs/design_v1.txt` V1-T117.

**Trade points for M1–H1 (user + review, TASK 107, 2026-12-12; profiles guard, touch, touch_logit, zigzag_logit; point 5 added the same day).** Detail and evidence: `docs/design_v1.txt` V1-T123.
1. **More trades pay only at the same edge per trade** (profit ≈ trades × (edge − cost); cost 1.41 p = 83 % of the M1 ATR). Gain trades by freeing the time stuck trades hold (70–93 % of the year) or by a better entry, not by adding exits: every exit rule that only added trades lost (V1-T116..T121).
2. **No automatic bottom close on M1–H1;** the manual check is the stuck-trade guard and must be explicit. M1 / M5 long trades recover; on M15–H1 one stuck trade (a SELL into the USDJPY trend that never armed retention) can erase years. A notify-only stuck-trade alert (no order) is **parked** for a later review.
3. **Oracle / zigzag (zz4) are reference values, not targets:** efficiency = net / zz4 (bots reach 1–5 % on M1–H1) and winner / stuck labels (TASK 108). Proposed addition: an entry-conditioned reference (best exit after costs for each trade taken) to separate entry quality from exit quality.
4. **A stuck-trade hunter is judged as a classifier first:** precision / recall on labelled long samples (stuck = still open or MAE >= 1 D1 ATR). It may close only where its precision clears break-even; until then it alerts. Depth, time and k × ATR do not separate stuck from recovering trades (V1-T118..T121); candidate inputs come from TASK 108.
5. **Better entry points lower the stuck risk, mostly through the side (user, 2026-12-12):** trading at better points, above all on the side of the new leg soon after a turn, lowers the chance of a stuck trade. With the leg 2–6 % of trades get stuck; against it 13–34 %. The worst place is the old side just after a turn (33 %, the candle vote's momentum entries). Better points lower the risk but don't remove it: a stuck trade still needs a guard, manual for now (point 2). "Optimal" is hindsight; live work needs causal proxies (turn zone, zigzag side, D1 / H4 trend) judged by their stuck share (V1-T123 P5).

**Two signal design structures (user, TASK 124, 2026-12-15; for internalization).** Signal work falls into two families:
1. **Inner signal + guard window:** an inner signal (today `peak_trough_sig_v2`, the candle vote) + `GUARD_WINDOW(sensors)` with an UPPER (profit) and a LOWER (loss) side + optional COOLING. This is the structure below; `guard`, `touch`, `touch_logit`, `zigzag_logit` follow it.
2. **Trend huggers:** signals that stay with the trend's side. For now each is an individual signal with its own logic, not a shared structure. The user will define their structure in `docs/TASKS.txt` as it evolves; until then don't force them into the guard-window frame or invent a common one. Existing pieces that read like trend huggers (Claude's reading, unconfirmed): `ZigZagSig`, `OracleTrendSig`, `SwingStructure`, `InflectionTurnSig` (stays on the current leg's side), the `*_split` profiles.

**Entry and exit must not share one logic (user, TASK 127, 2026-12-15; reviewed against the replays, V1-T150).** Holds for both families above.
1. **Separate the exit from the entry:** either two signals (one enters, another exits), or one simple BUY / SELL / CLOSE / NOTRADE logic whose exits are **damped and slowed** by extra criteria (a profit arm, a guard window, a confirmation, a second variable).
2. **Hysteresis on entry:** with damped exits, enter only when the signal is not itself flashing CLOSE or an exit (the entry condition must be stricter than the exit condition), so a new trade does not start where the same logic would close it.
3. Evidence and limits (V1-T150): every same-logic signal lost (candle vote closing on every opposite vote −1145 vs exit on opposite only −370 on the same entries; kinetic v2, `InflectionTurnSig`, `ChaikinSig`, zigzag / oracle sides alone), the separated design (`guard`: candle entry, retention exit) is the one that pays on M1 / M5, and every faster exit on M1–H1 lost (V1-T118..T149). The price of damping is the stuck trade: a damped exit still needs the stuck-trade guard (manual today, trade point 2). The rule matters most where cost is large against the ATR (M1–H1); on H4 / D1 faster exits sometimes paid.

**Recency and entry vs exit (user, TASK 131, 2026-12-17; reviewed V1-T154).** Holds for both families.
1. **Recency:** decide from the current state and the last few bars, weighted toward the newest, smoothed (an MA, not raw closes) and in ATR / pips scale. Longer history sets only the scale (ATR), the risk depth (D1 ATR) and the side context (trend), not the timing. Evidence: a recency-weighted heartbeat reads the MA best; 3 / 5-bar IMA slopes pay on M15 / M30 (KineticV3) while 3 / 5-bar raw-close slopes are noise; no recent-bar reading forecasts the close (AUC ≈ 0.5), so recency sharpens the state reading, not a forecast.
2. **The exit makes the profit:** a decent simple entry is enough. Any entry, even a random side, reaches +cost +1 p within a day 95–97 % of the time and its best exit of the day is ≈ 0.6 D1 ATR (≈ 35 × the cost); holding blindly for a week gives ≈ 0. Entry work aims at the stuck risk (3–4 % of entries fall a D1 ATR before they ever profit; side of the new leg, trade point 5); exit work aims at taking the opportunity. Manual exits cannot be replayed, so "close to optimal" is the user's experience; automated exits take 1–5 % of the zz4 optimum on M1–H1.
3. **Exit speed follows the family:** inner signal + guard (candle vote, M1 / M5) → fast profit capture (retention); trend huggers (KineticV3, M15 / M30) → slow flat-zone exit, retention capture loses. Both keep the loss side damped.
4. Rule index (I-1..I-15) and the conflict check: `docs/design_v1.txt` V1-T154; the three tensions are answered by TASK 132 below.

**Guidelines, not hard rules (user, TASK 132, 2026-12-17; V1-T155).** The rules and insights in this section are experience-based guidelines for signal design, not laws. Signals may deviate and take risks to explore; understand a signal's nature before wrapping it in layers and rules. Exploration first, experience as the fallback.
1. **Open bottom (trade point 2, exit philosophy):** a test of a signal's accuracy and a way to measure and study losses, not a ban. Signals may carry a Trade UP (profit) close and a Trade Bottom (loss) close; the bottom stays the open problem. The live default keeps it unhandled to study the losses.
2. **Trend vs noise:** noisy timeframes (M1 and neighbours) have no clear trends and ≈ 50 / 50 signals do as well as any there; trend huggers fit higher timeframes (user experience; replays agree, V1-T154). A signal may still try trends on noisy frames.
3. **Placement:** a signal belongs where it makes the most impact (KineticV3 on M15 / M30); profiles by timeframe are a starting map.
4. **Hard or candidates for hard:** the execution policy (one position, no pyramiding, no SL / TP orders, opposite only closes), pips not price, csys never imports capp; candidates (user): the firewall's no trading in wide spreads and in sideways / choppy markets. Claude's practical limits stay: no live-bot changes, restarts, firewall defaults or live loss close without the user.

**Exit on the legs of mid timeframes (user insight, 2026-12-20; reviewed V1-T162).** A guideline, refined against the replays.
1. **Exit horizon:** a trend-hugging signal makes its money on the leg of a mid timeframe (M15–H1, hours, ≈ 4–12 h). Read its entry and exit state on that frame and execute on any faster bar (M1 / M5 only time the fill; M1-read entries and M1 dip timing add nothing). Exits faster than the leg pay the cost (cost ≈ 83 % of an M1 ATR); slower legs (H4 / D1 both-flat) give the move back.
2. **Scope:** confirmed on USDJPY (KineticV3 M15–H1, M1 executing the M30 / H1 state, boosted M1 picks at 15–60 bar holds). Not on EURUSD: KineticV3 fails there and the pair is mean reverting at the same hours scale (a fade leans positive), so the hours-scale leg may be universal while its side is pair-specific (unconfirmed). Exception: the candle vote + guard on M1 / M5 keeps fast capture (TASK 131 point 3). Check a new pair or signal with `tools/random_benchmark.py compare` before adopting.

**Way forward: probabilistic exits (user, TASK 161, 2026-12-26; reviewed V1-T198).** Entries stay metric-based; exits become layers of judgement (manual, or a model that replaces it) at the top (profit), side and bottom (loss) of a trade. Guidelines from the review:
1. **Top and bottom need different breath rules:** a winner is best left at the end of the inhale (StdDev peak, ±1 bar), a loser at the end of the exhale.
2. **Judge a metric forecast against the flat-price projection** (`docs/algo.txt` §19.2), not persistence: a slow MA or slope is forecastable mostly because its future is already known. Then judge the exit against the matched random exit (`tools/exit_bench.py`).
3. **Manual exits are the premise and the label source.** First session on the manual exit bench (`tools/manual_exit_bench.py`, V1-T199): break-even, not yet better than random (z +0.46), losers cut well and winners too early; second, with the wide view: z +1.17, winners held longer, a lean and no proof; own entries on M5 (`tools/manual_raid_bench.py`, V1-T202): two sessions of 100 raids lost, no edge shown in the entries, losers held too long, closeOnProfit % beat the hand (t +2.3); then, not started: breath-end timing for the top, exhale-end re-read for the bottom, imitation model. Bollinger pair, slope heartbeat and visual language models are low priority.

**Discipline and market view (user, 2026-12-29, lessons of the manual sessions; guidelines).** Evidence: `docs/design_v1.txt` V1-T202 Result 2 / follow-up 3.
1. **The hand judges, the bot keeps the rules.** A human knows the raiding rules but gets swayed by emotions and tiredness; a bot holds its rules every time but does not learn and adapt by itself. So rules that must hold every time (loss cut, profit guard) belong to the bot; judging and changing the rules belongs to the user, between sessions and not inside a trade. A bot adapts only as far as it is built to (levels from recent bars, refits checked walk-forward).
2. **The market view is not the timeframe.** View = how many candles the user or the bot sees; candles × timeframe = the stretch of market in view. Each view shows another aspect: narrow (10–20 candles) = candles and noise, raiding; wide = ranges, old levels, the bigger leg, trend hugging. Measured: the present leg read over the same stretch agrees across timeframes in 90–97 % of hours, but another view on the same timeframe agrees in only 59–74 %. So state the view (candles and hours) of every signal, sensor and test next to its timeframe, and match it to the holding time. A view describes the present; no view tested so far forecasts the next move.
   **Span** = the set of candles a signal works on (its working window): state it as candles × timeframe, e.g. 96 × M5 = 8 h. View = what is seen, span = what the signal calculates on. Neutral for every family; a *slat* is a trend hugger's span plus its width (TASK 167).
3. **Two views, two signal kinds (user, 2026-12-29; V1-T205).** *Trend huggers* (KineticV4) work on the terrain view (wide, squeezed). *Raiders* work on a small view ruled by coin toss and Brownian candles: small profits, quick escape, buy / sell / hold / no trade read from the last 1–5 candles (body size, shadows, place of the body within the shadows), perhaps volume; ATR and other readings may weigh in for a bot. Don't mix the two in one signal. Measured: the candles hold what little side there is (AUC up to 0.51, still below the cost on M1 / M5), ATR holds trade / no trade (0.68–0.87), so candles pick the side and ATR gates the raid. Names: **terrain view** = the wide, squeezed view (user, 2026-12-29); candle view = the raider's small view.
4. **t0 for raids, t1 for the terrain view (user, 2026-12-29; V1-T207).** Raid signals read the live candle (t0): a push exists while it lasts, and a spike that comes back is lost to whoever reads only closed candles. Terrain view signals read closed candles (t1). Measured: 7 % of raids show >= 5 p live that no M5 close ever shows, and a guard read more often wins more often with smaller worst raids, but the gross per raid stays ≈ 0 (the cut is touched live as often as the target). Live trailing exits must be tested on real ticks: minute data flatters them.
5. **One frame for both families (user, 2026-12-29): trade top, trade side, trade bottom.** The two families stay apart, but each signal is built from the same three parts, with derivative indicators and ML readings working on the exits. This is the structure for trend huggers that TASK 124 left open; a guideline like the rest (TASK 132).
   - *Terrain signals* (KineticV4, swing peaks / troughs, all trend huggers): analysis starts at t1.
   - *Raider signals* (coin toss / Brownian view): t0 plus the last closed candles, t1 … t10, t20, t30 or t50 (state which).
   - Open (Claude's reading, unconfirmed): `peak_trough_sig_v2`, the candle vote, reads about 5 bars and exits fast, so by its view it is a raider although its name says peak / trough; `SwingStructure` is the terrain one.

**KineticV3 rule t133, the trend-hugger algorithm (user, TASKS 133 / 151 / 152, 2026-12-22).** The canonical statement is `docs/algo.txt` §17 (spec and checks: `docs/design_v1.txt` V1-T158, V1-T183, V1-T184); the code is `KineticV3Sig(trade_level, flat_level, unit="atr", rule="t133")` in `capp/signals/kinetic_v3.py`, which matches it trade for trade. In short, with TL / FL = trade / flat level × ATR: wait one bar after an exit; trade only when the slow slope is tilted (|ss| >= TL) and the fast slope is not flat (|fs| > FL); BUY when both are up, SELL when both are down; close when both slopes are flat or on the opposite signal (close only, no reversal); no other exit. Best on USDJPY M15–H1 (V1-T158 settings); not wired into the live bot. Variants of the entry or exit go to new replay tasks, not into this rule.

**Signal structure (user, TASK 55 / 57, 2026-12-06): SIGNAL(any) + GUARD_WINDOW(sensors) + COOLING(optional).** A recommended general structure for signal and exit work, not a hard rule: a signal may follow it, part of it, or none of it.
- **Signals** say what to do (BUY / SELL / CLOSE).
- **Sensors** never open trades. They estimate the odds that an open trade succeeds or fails and act within a guard window: pardon, hold or close.
  - **Profit sensors** watch the top end (today: `ProfitRetentionSensor` = `closeOnProfitPercentageSIG`, live in `guard`).
  - **Loss sensors** watch the bottom end (today: `TouchSensor` / `BayesSensor` guard windows, opt-in `touch*`; `LossDeepeningSensor` = `closeOnLossPercentageSIG` + `LossTracker`, opt-in `loss`; the close / armed checks are replay only).
- Sensors are built from atomic market metrics (ATR, ADX, StdDev, RSI, OBV, tick volume, …) with simple scaling heuristics (e.g. k · ATR, N candles).
- Windows are fixed (N candles, e.g. touch) or variable and price-driven (the profit sensor's window runs from the arm point to a 5 % pullback). One window may hold several sensors, or each sensor may have its own window.
- A sensor may be a simple scaled metric (k · ATR) or a probability updated candle by candle (Bayesian P(trade ends positive | tick count, shadows, open / close so far)): success switches the window off and the main signal takes over; failure at the window's end closes the trade.
- Behaviour as built (TASK 64, validated; `docs/algo.txt` §12 g):
  - **Touch / touch_bayes window:** success (PASS) closes the window and the trade lives on; failure is the clock only (no PASS in N candles) and closes the trade.
  - **Profit retention:** no success / failure pair. It watches from the first candle, opens its window at the ≈ 2.78 p arm point, stretches it with every new peak, and closes the trade **in profit** on a 5 % pullback (verdict CLOSE).
  - **Closing a window deactivates only the sensors in that window.** Windows (touch, profit, loss) run in parallel from entry. Each bar Strategy_1 checks profit CLOSE → +5 p signal exit → loss FAIL → touch FAIL, and the first to fire closes the trade.
  - **AND / OR:** `AnyOf` passes on any member's pass and fails when all fail; `AllOf` passes when all pass and fails on any fail.
- Preferred organisation (user, TASK 57): a **hierarchy of sensors**, one active at a time: touch (k · ATR, N candles) → on success hands over to `closeOnProfitPercentageSIG` → after +5 p the peak_trough exits join; touch failure closes the trade. As built this is the order in which sensors can close, not a hand-over: the profit sensor already runs from entry (TASK 64). Open point: nothing guards a trade between the touch and the 2.78 p arm point (`docs/algo.txt` §12 a2).
- **Cooling** is an optional pause on new entries after a sensor's failure close.
- **Successful sensors and profiles (TASK 67):** profit retention (live, `guard`), touch in a guard window (`touch`), touch OR logit (`touch_logit`, best on M5–H1, = `guard` on M1) and touch OR Bayes (`touch_bayes`, superseded by logit). Math models, variables, windows / sensors per profile and results by timeframe: `docs/design_v1.txt` §1.14 (short form `docs/algo.txt` §15). Failed and left out: loss deepening, probability sensors alone, body balance, close / armed checks.
- Inventory, metrics and scaling rules: `docs/algo.txt` §10 and §12. Model and input parameters of each sensor (touch, candle p, Bayes, Logit, window, profit retention, loss deepening): §14 (TASK 65). Tunable parameters, their timeframe direction and the armed-losses question: §14.10–14.11 and `docs/design_v1.txt` V1-T76 (TASK 66, planned; user: current values are good, tune by direction only, keep compute small). Not a module yet. Don't wire a loss sensor into the live bot on your own: it is a loss close (no-SL policy, user decision).

**The market firewall is parked.** It is built (V1-T55..T57) as a rough sketch, stays off in the live default profile, and gets only occasional parameter tuning. It will be tested properly only once a set of fine-tuned inner signals exists. Don't pick firewall defaults or a live firewall profile on your own. The intended meaning of each layer:
- **Spread:** a clear filter. Wide spreads are not tradeable. The width limit should come from the timeframe and perhaps market activity (today: max(0.5 pip, 0.25 × ATR pips), fixed for M1).
- **Regime:** the direction, energy, momentum or strength of the trend. Slope/direction is the simplest metric and the starting point (today: the EMA15 trend lens, `fw_trend*`).
- **Volume / energy:** volume is one form of energy that can support a trend. Energy may later become a mix of metrics (kinetic, volume, volatility, …) rather than tick volume alone (today: the `activity` lens, `fw_quiet`).

## Architecture direction (TASK 68, planned)

Review and roadmap: `docs/task68_architecture_review.md` and `docs/design_v1.txt` V1-T77..T83. Until those tasks land, the current code layout (below) is what runs. When adding code now, follow the target where it costs nothing:
- **Layers:** L0 `csys` (rare, additive) → L1 math → L2 metrics (pure, in pips) → L3 signals (market-bound, one per symbol) / sensors (trade-bound) → L4 strategies → L5 engine → L6 edges (`CTraderApp`, `tools/replay.py`, tradelog, dataset). A layer imports only layers below it. Idea work stays in L1–L4.
- **Reuse before adding:** `stats.resolve_pip`, `firewall.atr_pips_of`, `stats.slope_val`, `candle_prob` (CLV / candle p). Don't add another copy of a pip, ATR-pips, slope, EMA or CLV helper (G28).
- **New signals:** a stateful class in its own file. Avoid new `T_SIG` fields in `csys` where possible (G26).
- **State for restarts:** position-bound state must persist (today only Strategy_1 does, G29). Market-bound state is rebuilt from the history seed.

## Folder structure

```text
~/spaces/cTrader/cSanOpenAPI/              # THIS root: git repo + working folder; the live bot runs here
├── CLAUDE.md                              # this file (setup, run, structure)
├── docs/
│   ├── design_v1.txt                      # authoritative blueprint (spec, gaps, tasks, status board)
│   ├── algo.txt                           # TASK 48: plain-language algorithms as built (KineticV3 t133 clean statement §17, TASK 152; KineticV4 §18, TASK 154; TASK 161 idea definitions §19, not built): peak_trough_sig_v2 (+ draft corrections), retention / Strategy_1, kinetic MQ4 / v1 / v2, thermostat, kinetic thermostat, slope retention, slope distribution, EXIT 9 failure checks touch / close / armed (TASK 53, replay only), sensor scaling (TASK 56), signal structure SIGNAL + GUARD_WINDOW (sensors) + COOLING (§12, TASK 57), sensor models (§14, TASK 65 / 66), successful sensors and profiles (§15, TASK 67), breath swing / inflection-turn heuristic models with their formulas and coefficients (§16, TASKS 109–120)
│   ├── TASKS.txt                          # user's task list
│   ├── current_report.md                  # TASK 31 status report: ideas, replay results, open decisions, next steps (2026-12-02)
│   ├── task34_exit_review.md              # TASK 34: Exit 1 (loss-gated CLOSE) / Exit 2 (trend-gated CLOSE) replay evaluation + implementation options
│   ├── task37_exit_review.md              # TASK 37: Exit 4 (close past slow EMA + fast/mid EMA slope condition) review + replay; not implemented
│   ├── task38_exit_review.md              # TASK 38: Exit 5 (close past slow SMMA + flat fast/mid slope zones) loss-cover review + replay; not implemented
│   ├── task39_exit_review.md              # TASK 39: flat-zone entry gate (no entry while the Exit 5 close is on) review + replay; not implemented
│   ├── task40_slope_angle_review.md       # TASK 40: IMA 5/14/30 slope angles (ATR-normalised) as go / no-go zones; study, no stable zone; features for the ML dataset
│   ├── task41_dataset_design.md           # TASK 41: dataset builder design, user decisions, as-built (V1-T65) and checks
│   ├── task42_trade_slope_review.md       # TASK 42: MQ4 tradeSlopeSIG (SlopeDouble v8) review, defects, port (V1-T66), 60-day replay (loses)
│   ├── task44_slope_retention_review.md   # TASK 44: MQ4 SlopeSingle slope-retention signal review, port (V1-T68), replay stand-alone + as s10 exit (loses)
│   ├── task43_kinetic_review.md           # TASK 43: kineticAccelerationSIG review, KineticThermostat hold variant (V1-T67), 60-day replay (loses)
│   ├── task45_exit_review.md              # TASK 45: S10 guard phase split by trade sign (negative → peak_trough exit) review + replay; loses, not implemented
│   ├── task46_smoke_exit_review.md        # TASK 46: EXIT 6 smoke test (close if negative after 5 / 10 bars) review + replay; loses, not implemented
│   ├── task47_ma_stack_exit_review.md     # TASK 47: EXIT 7 IMA stack against the trade (5/14/30, 30/60/120, 60/120/240) review + replay; loses, not implemented
│   ├── ml_exit_feasibility.md             # can a losing trade's recovery be predicted? walk-forward LR / GBM on 60 days: M1 at chance, M5 faint; ML loss exit not viable yet
│   ├── slope_entry_review.md              # slope-decay signals as entries with the guard exit: M1 candle vote best; M5 kinetic v2 / IMA240 / retention / thermostat beat it (+57..+94 USD), unconfirmed
│   ├── task49_one_action_per_candle_review.md  # TASK 49: one open or close per candle: already guaranteed by the bar-close cycle + executor; edge cases; MQ4 guard compared
│   ├── task50_kinetic_v3_review.md        # TASK 50: simple slope retention (max tail slope, 5–30 % decay) and kinetic thermostat at ratio ≥ 1 on IMA60/120, 60 days + 1 year; both lose, no v3 merge
│   ├── task51_entry_timeframes_review.md  # TASK 51: kinetic v2 / thermostat f/s≥1.1 / retention f/s≥1.1 entries + guard exit vs candle vote, M1/M15/M30/H1, one year; candle best on M1/M15/H1; stuck trades decide
│   ├── task52_loss_exit_review.md         # TASK 52: EXIT 8 closeOnLossPercentageSIG (loss-deepening exit, swing / step, arm floor) + LossTracker; one-year replay M1/M5/M15: loses, not wired
│   ├── task53_quick_exit_review.md        # TASK 53: EXIT 9 quick exit if the trade never moves its way in N bars / minutes + cooling; one-year replay: loses on M1 (live); touch ≈1–1.5 p within 1–4 h beats base on M5 (up to +1372 vs +657) and M15; review only
│   ├── task56_sensor_window_review.md     # TASK 56: touch sensor size (1/1.5/3/5 p) × guard window (4–20 candles) on M5/M15/M30/H1, one year; size ≈ 0.2–0.3 ATR matters most, window secondary; replay only
│   ├── task68_architecture_review.md     # TASK 68: architecture review: duplicates, per-bar recomputation (indicators 88 % of bar cost), layers L0–L6, Signal class per file, StateStore; roadmap V1-T77..T83 (planned)
│   ├── task70_kinetic_guard_review.md     # TASK 70: kinetic v2 (IMA60 / IMA120) instead of peak_trough in guard / touch_logit, M5–H4, one year: candle better on M5–H1; kv60 best on H4 (+745..+851, stable across start dates); exit swap irrelevant (retention closes ~all)
│   ├── oracle_readings.csv                # TASK 92 / V1-T104: hindsight profit ceilings per timeframe × year (tools/oracle_eval.py); bot efficiency = net / zz4
│   ├── oracle_readings_eurusd.csv         # V1-T169: the same for EURUSD M1–D1, 2024 / 2025 / 2026ytd / 2025-26 (tools/oracle_eval.py --symbol 1); trades in logs/oracle/
│   ├── oracle_readings_usdjpy_m1.csv      # V1-T169 follow-up: USDJPY on the same basis (every TF from the 3-year M1 file, same periods; --m1), to compare with EURUSD
│   ├── breath_indicators.csv              # TASK 113 / V1-T129: median RSI / %K / ATR at 0–100 % of breaths (inhale / exhale × up / down) and zz4 legs, M1–D1; zz4 rows also carry the turn → SD peak / trough offsets (TASK 115)
│   ├── breath_readings.csv                # TASK 109 / V1-T125: breath / RSI / %K swing lengths, turn and guard-trade positions in a breath, zz4 profit / legs, guard trades / net, per timeframe M1–D1 (reference values)
│   ├── metrics_math_review.md             # TASK 32: MQ4 metrics / math → Python table (ported, import, library, drop), MQ4 defects
│   ├── inputs/                            # task inputs, all git-ignored (own .gitignore): screenshots, TASK 27 draft,
│   │                                      #   statement.html, resumes
│   ├── ctraderapp_flow.txt                # CTraderApp startup / live-loop call graph (2026-10-12)
│   ├── env_setup.txt                      # scrubbed personal scratch notes (no credentials)
│   └── tree.txt                           # old layout sketch
├── main.py                                # entry point (CLI flags, see Commands)
├── basic.py                               # incomplete experiment, not an entry point
├── csys/                                  # SYSTEM layer (never imports capp)
│   ├── ctypes.py                          #   re-export facade of ctrader_api/ctypes.py
│   ├── ctrader_api/                       #   client.py (Open API + heartbeat/reconnect), execution.py (OrderExecutor),
│   │                                      #   config.py (load_config), ctypes.py (canonical SIG/DTYPE/T_SIG/IndData), cenums.py
│   └── cindicators/                       #   ma.py atr.py adx.py stddev.py rsi.py stochastic.py obv.py (TASK 106) mfi.py (TASK 136) chaikin.py (V1-T145: CLV, A/D, CMF, Chaikin oscillator) _utils.py, snapshot.py (compute_indicators)
├── capp/                                  # BUSINESS layer
│   ├── ctraderapp.py                      #   CTraderApp orchestrator (lifecycle, per-bar cycle, PnL, trade log)
│   ├── signals/                           #   signals.py (SanSignals.init_sig), body_vote.py (peak_trough_sig_v2),
│   │                                      #   swing.py (SwingStructure), slope_thermostat.py (MQ4 tradeSlopeSIG V1-T66, KineticThermostat V1-T67, SlopeRetention V1-T68), stats.py (slope_val, slope_distribution, mql_at),
│   │                                      #   regime.py (market regime panel: 8 lenses + consensus, V1-T54)
│   │                                      #   oracle_trend.py (OracleTrendSig: causal oracle side, TASK 93 / V1-T105, not wired)
│   │                                      #   zig_zag.py (ZigZagSig / zig_zag_sig: causal zigzag side + leg position, TASK 94 / V1-T106, not wired)
│   │                                      #   turn_zone.py (TurnZoneSig: self-tuning P(price turn in the next 5 bars), timing only, V1-T133, not wired)
│   │                                      #   inflection_sig.py (InflectionTurnSig: close against the turn, else trade the turn's side, V1-T136, not wired)
│   │                                      #   chaikin_sig.py (ChaikinSig: BUY / SELL when the Chaikin oscillator-slope and CMF scores agree, TASK 125 / V1-T146, not wired)
│   │                                      #   zone_trend.py (ZoneTrendSig: slow IMA zone / OLS channel, HH-HL structure, zone peaks, breakouts, TASK 143 / V1-T174, not wired)
│   │                                      #   candle_sig.py (CandleSig, first of the raider family: live tradability gate + strong 15 min push + 60 min clock, read every minute, V1-T219, a USDJPY candidate, not wired)
│   │                                      #   fall_sig.py (FallSig, raider family: SELL after a very large red M15 candle, 1 h clock, yen pairs, V1-T237, a candidate, not confirmed, not wired)
│   │                                      #   range_fade.py (RangeFadeSig: fade the floor / ceiling of a proven sideways range, loses, V1-T200, not wired)
│   │                                      #   kinetic_v4.py (KineticV4Sig: fs SMMA3 / ss SMMA5 entry pair + base SMMA ≈ 8 h for side and holding, adaptive levels, TASK 154 / V1-T187, algo.txt §18; Strategy_4 profiles kinetic / kinetic_manual, TASK 156 / V1-T188)
│   │                                      #   kinetic_v3.py (KineticV3Sig: fast / slow slope with trade and flat levels, TASK 130 / V1-T153; rule="t133" both-flat close and slope bars, TASK 133 / V1-T158, one bar wait after an exit and the clean statement in algo.txt §17, TASK 152 / V1-T184; kv3_signal_tf / KineticV3SignalTF signal timeframe, V1-T159; lead on USDJPY M15–H1 with ATR levels, and M1 read on M30 / H1, not wired)
│   ├── strategies/                        #   strategies.py (CStrategies Strategy_1..4: 1 guard, 2 candle, 3 MQ4, 4 kinetic, ProfitTrail),
│   │                                      #   kinetic.py (Strategy_4: KineticV4Runner / KineticV4Config, profiles kinetic / kinetic_manual, TASK 156 / V1-T188),
│   │                                      #   firewall.py (MarketFirewall: spread → regime TRADE / NOTRADE, V1-T55),
│   │                                      #   profiles.py (StrategyProfile registry: strategy + exit + firewall, V1-T57)
│   ├── sensors/                           #   TASK 61 / V1-T73: base.py (Sensor contract, Verdict, SENSORS registry), sensors.py (TouchSensor,
│   │                                      #   BayesSensor, LogitSensor, ProfitRetentionSensor, LossDeepeningSensor, ZigZagSensor, OracleTrendSensor (TASK 95), AnyOf, AllOf, GuardWindow); used by Strategy_1
│   ├── tradelog/                          #   agent.py (TradeLogAgent), journal.py (TradeJournal), ml.py (feature CSV)
│   ├── dataset/                           #   TASK 41 / V1-T65: columns.py (registry + presets), labels.py (SwingLabeler: y),
│   │                                      #   writer.py (rotation by bar day), builder.py (DatasetBuilder, DatasetConfig)
│   ├── physics/                           #   metrics.py (MarketMetrics, find_extrema, cov-det, V1-T58/T59 metrics), math.py (det, acf, pacf),
│   │                                      #   metrics.py also holds scatter_plot (TASK 77 / V1-T91, MQ4 scatterPlot),
│   │                                      #   and oracle_max_profit / zigzag_profit (TASK 92 / V1-T104: hindsight profit ceilings),
│   │                                      #   candle_bayes.py (TASK 59 / V1-T71: candle pressure → per-candle Bayesian posterior),
│   │                                      #   candle_prob.py (TASK 61 / V1-T73: candle → P(buy) method registry: heuristic, clv, body)
│   │                                      #   breath.py (TASK 117 / V1-T134: breath_swing, bars / time left in the current SD(CP) breath; inputs ADX / DI since TASK 120; model v2 since V1-T193: p_ended, kind_now, calibrated probabilities; not wired)
│   │                                      #   inflection.py (TASK 118 / V1-T135: inflection_turn, P(price turn soon / just past), bars to turn; inputs ADX / DI since TASK 120; model v2 since V1-T195: causal zz4 leg, p_turned, leg_now; not wired)
│   │                                      #   chaikin_metrics.py (TASK 125 / V1-T146: oscillator-slope and CMF scores in [-1, 1], sign = side, |value| = strength; V1-T147: range / extreme / swing divergence vs price; not wired)
│   │                                      #   candle_dynamism.py (TASK 163 / V1-T206: how a candle forms minute by minute; tradability = P(next move >= 3 × cost), size only; live_tradability, V1-T219: static + dynamic, updated every minute; not wired)
│   │                                      #   zones.py (TASK 164 / V1-T210: nested price zones for the terrain view, unbroken swing highs / lows, touch / break events; TurnZones = regions ranked by turns, drawn by the raid bench --zones; a map, not a forecast; not wired)
│   │                                      #   bollinger_breath.py (TASK 165 / V1-T212: Bollinger band width as a breath; p_turn calls its full / empty point about a bar ahead; says when to look, not what follows; not wired)
│   │                                      #   heartbeat.py (TASK 126 / V1-T149: slope heartbeat, P(IMA5 gap-2 slope side) over N slopes, z_recent weakening; heartbeat_skew, TASK 133 / V1-T158; heartbeat_beats, TASK 162 / V1-T203: heartbeat_series + boosted category, V1-T204; flips vs a random walk, recency-weighted drift, calibrated P(the present leg is up); not wired)
│   │                                      #   ml/ (2026-12-23: the ml layer, trained / fitted models stacked on bars and other metrics; L2):
│   │                                      #     boosted.py (TASK 136 / V1-T164: BoostedMetric, boosted-tree P(up / sideways / down) over H bars from pruned indicator families; moved from physics/boosted.py, the old path is a shim; not wired)
│   │                                      #     exit_ensemble.py (V1-T194: ExitEnsemble, 8 weak profit-gated exit layers → vote / weighted / logistic EXIT / HOLD; bar_readings, trade_rows, layer_fires, live reading(); not wired)
│   │                                      #     candle_transformer.py (TASK 160 / V1-T197: CandleTransformer, candles as tokens for a small encoder, context vector + next-candle / zz4 turn heads; torch lazy; ties or trails boosted on hand features; not wired)
│   │                                      #   double_slope.py (TASK 157 / V1-T189: double-slope trend strength of two close SMMAs, bounded S in [-1, 1] + state, array and streaming; not wired)
│   │                                      #   trend_health.py (TASK 158 / V1-T191: trend strength [0, 1], health [−1, 1], persistence P(trend state alive in 2 h), hold_or_exit reading, on the 8 h slope trend; not wired)
│   │                                      #   correlation.py (TASK 128 / V1-T151: rolling correlation of slope3 / slope5 / StdDev CP / OP / ATR / RSI / %K, coherence, absorption; V1-T196: recency weighting, trend_coherence_series; not wired)
│   ├── tick_volume.py                     #   tick-volume metrics: RVOL, TodRVOL, CLV pressure, VPA, quote pressure (V1-T50..T52; read by the regime "activity" lens, V1-T56)
│   └── utils.py                           #   SanUtils (pure math)
├── tools/                                 # offline: replay.py (variant replay, --resample, --fetch, --regime-er), tick_fetch.py (past bid / ask ticks → logs/ticks/, V1-T216; uses the live login, ask first), kv3_replay.py (KineticV3 with --signal-tf, V1-T159), random_benchmark.py (random-trade benchmark / compare / overlay, V1-T161), scorecard.py (gate / side / top / bottom of any signal vs chance, V1-T209), exit_bench.py (exit sensors vs a matched random exit, walk-forward, votes, V1-T190), manual_exit_bench.py (your own exits on blind chart replays vs a matched random exit, V1-T199), manual_raid_bench.py (your own entries and exits on blind M1–M5 charts, V1-T202), boosted_eval.py (walk-forward of the boosted metric, V1-T164), signal_eval.py, build_dataset.py, candle_prob_eval.py, oracle_eval.py,
│                                          #   tick_volume_eval.py, regime_eval.py
├── deploy/                                # ctrader-bot.service (systemd), healthcheck.py, requirements.docker.txt
├── Dockerfile, compose.yaml, .dockerignore   # container (V1-T43); compose maps data/logs, data/state
├── code_references/                       # read-only copies: mq4/code_base_v98.txt, cBot/*.cs (+ .csproj)
├── logs/                                  # runtime output (UTC, git-ignored): trade_<day>.log, trades_<day>.csv, tickvol_<day>.csv, regime_<day>.csv,
│                                          #   datasets/std_<day>.csv (+ .meta.json; TASK 41, on by default), ml/ (if --ml-capture), bars/<sym>_M1_<from>_<to>.csv (replay data; 60-day file 4_M1_2026-10-02_2026-12-03.csv, one-year file 4_M1_2025-12-03_2026-12-04.csv; D1 / W1 / MN files 4_D1_1989-05-27_2026-12-07.csv, 4_W1_…, 4_MN1_… from TASK 78; native multi-year 4_H4_2007-01-02_2026-12-09.csv, 4_H1_2011-07-06_2026-12-10.csv, 4_M15_2018-11-12_2026-12-10.csv from TASK 87; USDJPY M1 three years 4_M1_2023-12-13_2026-12-18.csv (fetched 2026-12-18) and six years 4_M1_2020-12-09_2026-12-18.csv (fetched 2026-12-19, same bars on the overlap); EURUSD M1 three years 1_M1_2023-12-14_2026-12-18.csv (fetched 2026-12-19, --digits 5); GBPUSD (symbol 2) and EURJPY (symbol 3) M1 three years 2_M1_ / 3_M1_2023-12-11_2026-12-18.csv (fetched 2026-12-30, V1-T225); GBPJPY (symbol 7) and AUDJPY (symbol 11) M1 three years 7_M1_ / 11_M1_2023-12-08_2026-12-18.csv (fetched 2026-12-31, V1-T237); EURUSD (symbol 1) one year 1_M1_2025-12-16_2026-12-18.csv fetched 2026-12-17 with --digits 5, plus 1_M5 / M15 / M30 / H1 / H4 / D1 files resampled from it (D1 on UTC days)), ctrader_*.png, report_*.md
├── AGENTS.md, design.txt                  # agent conventions; historical task log (TASK 1–11)
├── .env                                   # credentials; never print (.ctrader_tokens.json appears here after a token refresh)
├── strategy_state.json                    # Strategy_1 open-position peaks (runtime, git-ignored; only with --profile guard*)
├── .claude/settings.local.json            # Claude Code permissions (git-ignored)
├── _requirements.txt, requirements.txt, environment.yaml   # see Setup §1
├── .gitignore, Python.gitignore
└── .git/

Around it (not part of the repo):
~/spaces/cTrader/code_base/                # read-only references: mq4_code_base_v98.txt, cb_v1_v2.txt (+ cb_v1_v1.txt, cb_cTrader_v1.txt)
~/spaces/cTrader/claude/                   # old workspace: pointer CLAUDE.md, old TASKS.txt, code_base/, .claude/
~/spaces/cTrader/claude/claudeApp_v1/      # RETIRED archive of the former working folder (read-only; its root env_setup.txt
                                           #   still holds plaintext credentials)
~/spaces/cTrader/{cSanBots,grokApp,TradeSpace,ctrader-algo-samples,Interface_1}, signals.py, strategies.py
                                           # earlier/other projects; not used by this app
```

## Where the live bot runs

- The live bot runs as `python main.py` from this root (no container in use), and writes to `logs/` here. The code default profile is `guard`; the user often starts it with another `--profile`, so read the running one instead of assuming it: `for p in $(pgrep -x python); do readlink /proc/$p/cwd; done` finds the process, and `tr "\0" " " </proc/<pid>/cmdline` shows its flags. No matching process means the bot is not running. Don't use `pgrep -f "python main.py"`: it also matches the shell running the check. The account is an FxPro **demo** account. It trades USDJPY M1 only.
- Python does not reload code, so edits take effect **only after the user restarts it**. Before saying which version is live, compare the process start time (`ps`, `/proc/<pid>`) with file modification times. Never restart or stop it yourself.
- The host sleeps and drops the connection several times a day. Look for "host sleep / stall detected" and "Reconnected — reseeding history" in the log before judging results. `systemd-inhibit --what=sleep:idle --why="cTrader bot" python main.py` keeps it awake.

## Project docs (read before changing behavior)

- `docs/design_v1.txt`: the **authoritative blueprint**. It covers:
  - the as-built architecture (§1; §1.0 and §1.2 point to this file)
  - the signal specs (§1.7, including the exact `peak_trough_sig_v2` and swing algorithms) and the strategies (§1.8)
  - the gaps (G1–G31; **G30, fixed 2026-12-29: live M1 bars closed at their low, so live signals, trades and logs from 2026-12-01 until the first start after the fix are distorted; replays are not**) and the invariants (I1–I10)
  - the task specs `V1-T01..T237` (§9: spec, replay results and follow-ups per task; §2 is the one-line registry) with a status board (§10). Grep the task id or the class name; the file is too large to read whole
  - the "definition of done"

  When a task lands, add or update its §9 entry, the §2 registry line and the §10 status line.
- `docs/TASKS.txt`: the user's task requests.
- `docs/current_report.md`: where the project stands (TASK 31, 2026-12-02): every recent idea with its status and replay result, open problems, decisions waiting for the user, next steps. Refresh it when asked for a new status report; specs and results still belong in `docs/design_v1.txt`.
- `docs/ctraderapp_flow.txt`: the startup and live-loop call graph of `CTraderApp` (synced 2026-10-12; does not cover V1-T35+ logging or V1-T42 reconnects).
- `docs/env_setup.txt`: scrubbed scratch notes (conda export commands, `.env` template). Its setup content now lives in this file. Old credentials remain in the repo's git history (G18), so rotating them is the only real fix. A root `env_setup.txt` would be git-ignored; never create one with secrets.
- `docs/inputs/`: task inputs referenced by `docs/TASKS.txt`.
- `AGENTS.md`: agent conventions plus a task table and signal notes (synced through V1-T47). Prefer `docs/design_v1.txt` and the code where they disagree.
- `design.txt`: historical task log (TASK 1–11) with the original MQ4 function signatures being ported.
- `logs/`: daily `trade_<UTC day>.log`, `trades_<day>.csv` (real-trade journal), screenshots, `bars/` (M1 bar CSVs for replay) and analysis reports (`report_2026-11-30_strategy8_swing.md`, TASK 26).

## Setup and run (from scratch)

This section owns setup and run, including Docker and VPS (moved from `env_setup.txt` on 2026-12-01).

**Start Claude Code from this root** (`cd ~/spaces/cTrader/cSanOpenAPI && claude`) so this `CLAUDE.md` loads. Claude Code keeps memory per starting folder; this folder's memory is `~/.claude/projects/-home-azure-spaces-cTrader-cSanOpenAPI/memory/`. It was copied from the claudeApp_v1 sessions on 2026-12-01. A session started in `~/spaces/cTrader/claude/` only sees a pointer to this file.

### 0. Rebuild the whole project from scratch

*References:* "§1"–"§7" (one digit) are the subsections of this "Setup and run" section. Dotted numbers ("§1.3", "§1.12") and "§0", "§2", "§6", "§8", "§9", "§10" written after "design_v1.txt" are sections of `docs/design_v1.txt`. In steps 4–6 every dotted number is a `docs/design_v1.txt` section.

**What the documents cover and what they don't.**
- `CLAUDE.md` gives the structure, environment and run steps.
- `docs/design_v1.txt` gives the module contracts, signal and strategy specs, invariants and task history.
- `docs/TASKS.txt` gives the intent behind every change.

All three are in git. They don't contain the code itself, and four other inputs are needed:
1. the reference sources (`code_references/` in the repo; `~/spaces/cTrader/code_base/` outside it), needed for MQ4-parity pieces (Strategy_3, kinetic MQ4, indicators)
2. bar data `logs/bars/*.csv` (not in git), needed to reproduce replay numbers
3. `.env` credentials
4. a cTrader Open API app plus a demo account

Back up items 2 and 3 separately.

**Path A — restore (fast, exact).** The code and the documents are in git, so restore them rather than regenerate them.
1. Clone:
   ```bash
   mkdir -p ~/spaces/cTrader
   git clone -b feature/f1 https://github.com/sanchil/cSanOpenAPI.git ~/spaces/cTrader/cSanOpenAPI
   ```
   Compare against the `docs/design_v1.txt` §10 status board, and finish any task that was never committed with Path B steps 5–6.
2. Restore `logs/bars/*.csv` (or fetch new bars, Path B step 7), write `.env` (§2), and copy any personal `docs/inputs/` files (git-ignored).
3. Continue with §1–§5 below, then step 8 of Path B.

**Path B — regenerate from the documents (e.g. with Claude Code).**
1. **Root.** Create this root with `CLAUDE.md` and `docs/` (`design_v1.txt`, `TASKS.txt`) in place, and `code_references/` (`mq4/code_base_v98.txt`, `cBot/*.cs`, from `~/spaces/cTrader/code_base/` or a backup).
2. **Environment.** Create the conda env and install `deploy/requirements.docker.txt` (§1). Write that file first from the pins listed in §1.
3. **Rules first.** Read `docs/design_v1.txt` §0 (purpose), §1.1 (two layers: `csys` never imports `capp`), §1.4 (indexing: oldest → newest, `mql_at`), §6 (invariants I1–I10), §8 (definition of done), and "Invariants and gotchas" below.
4. **Build the system layer (`csys/`)** in this order, checking each piece with `python -c` on small series:
   1. `ctrader_api/ctypes.py` (+ facade `csys/ctypes.py`, `cenums.py`): §1.3
   2. `cindicators/`: §1.12 "Indicators computed" (MA types, ATR, ADX, StdDev, `snapshot.compute_indicators`)
   3. `ctrader_api/config.py`: the env var table in §2 below
   4. `ctrader_api/client.py`: §1.11, plus V1-T42 in §9 (heartbeat, watchdog, session rebuild, token refresh, `NotReadyError` / `ApiError`)
   5. `ctrader_api/execution.py`: §1.9 (one position, no SL/TP, opposite closes)
5. **Build the business layer (`capp/`)** in the same check-as-you-go way:
   1. `signals/stats.py`, then `signals/signals.py` (`init_sig`, kinetic MQ4 / v1 / v2, slope distribution, `close_on_profit_percentage_sig`): §1.7, V1-T25..T34 and V1-T60
   2. `physics/`: V1-T24, T28, T33, T58, T59
   3. `signals/swing.py` and `signals/body_vote.py`: §1.7 swing and `peak_trough_sig_v2` specs (V1-T44, V1-T46)
   4. `strategies/strategies.py` (Strategy_1..3, `ProfitTrail`, candle gate and `candle_close`, the guard strategy): §1.8 and V1-T26/T30/T38/T46/T47/T61/T84
   5. `utils.py`: §1.10
   6. `tradelog/`: §1.12 "Trade log agent" and V1-T35/T36
   7. `ctraderapp.py`: §1.5 per-bar pipeline and §1.6 lifecycle, V1-T39/T42/T43
   8. `main.py`: CLI flags in "Commands"
6. **Replay the task history.** Use the `docs/design_v1.txt` §2 registry and §10 status board as the checklist. For each DONE task, read its TASK in `docs/TASKS.txt` (the why) and its V1-T entry in §9 (the as-built spec and verification). Implement it, then run that entry's "Verified" checks.
7. **Tools and deploy.** Build `tools/replay.py` (V1-T40/T48/T49: `--fetch`, `--resample`, variants) and `tools/signal_eval.py` (V1-T37). Then add `deploy/`, the `Dockerfile` and `compose.yaml` (§7, V1-T43). If no bar CSVs were saved, fetch them read-only:
   ```bash
   python tools/replay.py --fetch --symbol 4 --days 60
   ```
   Do this before any live bot is running, because it uses the same token.
8. **Acceptance.**
   1. The offline smoke test (§4 below) prints `cSanOpenAPI 2000 [4] 2 candle`.
   2. On `logs/bars/4_M1_2026-10-05_2026-10-21.csv`, `tools/replay.py` must reproduce the recorded totals:
      - swing: 28 trades, +46.49 USD
      - candle: 1406 trades, −1145.36 USD
      - candle_raw: 1820 trades, −1490.55 USD
      - candle_opp: 515 trades, −369.87 USD

      Any difference points to a spec deviation (`docs/design_v1.txt` §9: V1-T44/T46/T47/T49).
   3. `--dry-run` follows the startup sequence in §5 below.
   4. Then go live on demo.
9. **Keep the documents current.** As code lands, record specs and results in `docs/design_v1.txt` and setup or run changes here, as the ownership note at the top says.

A prompt that works for Claude Code started in a fresh root: *"Read CLAUDE.md, docs/design_v1.txt and docs/TASKS.txt. Rebuild the app following CLAUDE.md 'Setup and run' §0 Path B, one step at a time. Verify each module against its design_v1 section before moving on, and stop for my review after each layer."*

### 1. Python environment (conda)

The app runs in the conda env **`genai`** at `/home/azure/dev/miniconda3/envs/genai`. It currently has Python 3.12.15, Twisted 24.3.0, protobuf 3.20.1, numpy 2.5.2, scipy 1.18.1 and statsmodels 0.15.0 (added 2026-12-02 for `capp/physics/math.py` acf / pacf).

```bash
conda activate genai                                   # interactive shells
/home/azure/dev/miniconda3/envs/genai/bin/python ...   # tool shells (conda activate is unreliable there)
```

Three dependency files exist. They serve different purposes:

| File | What it is | Use it for |
|---|---|---|
| `deploy/requirements.docker.txt` | **Tested minimal pins** for exactly what the bot imports: ctrader-open-api 0.9.2, **protobuf 3.20.1** (must stay 3.x for the SDK's `*_pb2`), Twisted 24.3.0, pyOpenSSL, service-identity, cryptography, requests, inputimeout, numpy, scipy, statsmodels (+ pandas, patsy), python-dotenv | **Recommended** for any new env or the container |
| `_requirements.txt` | Older minimal list (ctrader_open_api, Twisted 26.4.0, numpy, scipy, python-dotenv, fastapi, uvicorn). No protobuf pin, and its Twisted version differs from the tested one | Reference only |
| `requirements.txt` | Full `pip freeze` of the `genai` ML env, 205 lines (torch ROCm, pandas, …). Made with `pip freeze \| grep -v "@ file://"` | Rebuilding the whole `genai` env, not needed by the bot |
| `environment.yaml` | `conda env export` of `genai` (240 lines). Stale: it still lists python 3.11.15 | `conda env create -f environment.yaml` to clone the full env |

Fresh lean env (enough to run the bot and the replay), from this root:

```bash
conda create -n ctrader python=3.12 -y && conda activate ctrader
pip install -r deploy/requirements.docker.txt
```

### 2. Credentials and environment variables (`.env`)

`csys.ctrader_api.config.load_config()` loads `.env` from this root (the path is resolved from `config.py`, so it works from any cwd) with python-dotenv. Real environment variables override it, and the container passes it with `env_file`. Keep it at `chmod 600` and never commit or print it. Get the values from the cTrader Open API app (openapi.ctrader.com → app → playground for tokens) and the trading account's `accountId`. That is the ctid account id, not the account number shown in cTrader.

| Variable | Required | Default | Purpose |
|---|---|---|---|
| `CTRADER_CLIENT_ID` | yes | – | Open API application id |
| `CTRADER_CLIENT_SECRET` | yes | – | Open API application secret |
| `CTRADER_ACCESS_TOKEN` | yes | – | OAuth access token (superseded by the token store once refreshed) |
| `CTRADER_ACCOUNT_ID` | yes | – | ctid trading account id (int) |
| `CTRADER_REFRESH_TOKEN` | recommended | – | lets the app refresh expired tokens itself (V1-T42) |
| `CTRADER_REDIRECT_URI` | no | – | OAuth redirect (only for manual token flows) |
| `CTRADER_HOST` | no | `demo` | `demo` or `live` endpoint (port 5035) |
| `CTRADER_TOKEN_STORE` | no | `./.ctrader_tokens.json` (container: `/app/state/.ctrader_tokens.json`) | where refreshed tokens are persisted; keep this file |
| `CTRADER_STRATEGY_STATE` | no | `strategy_state.json` next to the token store (root; container: `/app/state/strategy_state.json`) | Strategy_1 open-position peak file (V1-T61); written only by a live (not dry-run) Strategy_1 run; keep it with the token store |
| `CTRADER_HEALTH_FILE` | no | unset (container: `/app/state/health.json`) | watchdog health file for the Docker HEALTHCHECK |
| `CTRADER_DRY_RUN` | no | off | `1` = simulated orders (same as `--dry-run`) |
| `CTRADER_LOG_LEVEL` | no | `signals` | `off` / `bar` / `signals` / `debug` (same as `--log-level`) |
| `CTRADER_ML_CAPTURE` | no | off | `1` = per-bar feature CSV (same as `--ml-capture`) |
| `CTRADER_DATASET` | no | `std` | dataset capture (V1-T65): preset name or `off` (same as `--dataset`); rows with swing label `y` → `logs/datasets/<preset>_<day>.csv` |
| `CTRADER_TIMEFRAME` | no | `M1` | bar timeframe (V1-T110): `M1` / `M5` / `M15` / `M30` / `H1` / `H4` / `D1` (same as `--timeframe`); H4 / D1 for `zigzag` / `zigzag_split` |
| `CTRADER_PROFILE` | no | `guard` | strategy profile (V1-T57): strategy, signal mode, exit rule, firewall and trail in one name (same as `--profile`; list with `python main.py --list-profiles`) |
| `CTRADER_PT_MODE` | no | profile's | Strategy_1 / 2 signal: `candle` / `swing` |
| `CTRADER_PROFIT_TRAIL` | no | profile's | `1` = ProfitTrail over Strategy_2 |
| `CTRADER_FIREWALL` | no | profile's | override of the profile's market firewall over entries: `off`, or any `+`-joined subset of `spread` / `regime` / `volume`, e.g. `spread+regime+volume` (same as `--firewall`, V1-T55 / V1-T56) |
| `CTRADER_FIREWALL_POLICY` | no | profile's | firewall regime-stage policy: `fw_dead_or_whipsaw` / `fw_whipsaw` / `fw_dead` / `fw_trend` / `fw_trend_alive` (same as `--firewall-policy`) |
| `CTRADER_FIREWALL_VOLUME_POLICY` | no | profile's | firewall volume-stage policy (same as `--firewall-volume-policy`, V1-T56) |
| `CTRADER_KV4_<NAME>` | no | profile's | KineticV4 options for the `kinetic*` profiles (TASK 156): `EXIT` (signal / manual), `REENTRY` (any / fresh), `TRADE_Q`, `TRADE_LEVEL`, `FLAT`, `BASE_Q`, `GATE`, `WINDOW_DAYS`, `WAIT`, `BASE_HOURS` (same as `--kv4-<name>`) |

CLI flags override the env vars, which override the defaults. The `PT_MODE`, `PROFIT_TRAIL` and `FIREWALL*` variables are overrides on top of the chosen profile; leave them unset to run the profile as defined. A missing required variable raises `ValueError: Missing required environment variable: …` at startup.

### 3. Symbol ids (per broker)

`fxpair_arr` in `CTraderApp.__init__` holds **broker symbol ids**. On the FxPro demo these are 1 = EURUSD and 4 = USDJPY. The current setting is `[4]`. On another broker, look them up: the startup log prints `symbol <id> <name>: digits=… pipPos=…`, or use `get_symbols`. Then edit `fxpair_arr`; it isn't a setting yet (V1-T01). The account must match `CTRADER_HOST` (demo account ↔ demo host).

### 4. Verify without connecting

From this root:

```bash
python -c "from csys.ctrader_api.config import CTraderConfig; from capp import CTraderApp; \
  a=CTraderApp(CTraderConfig('x','y','z',1),active_strategy=2,dry_run=True); \
  print(a.executor.label, a.bar_count, a.fxpair_arr, a.strategies.active, a.signals.pt_mode)"
# expected: cSanOpenAPI 2000 [4] 2 candle
python tools/replay.py logs/bars/4_M1_2026-10-05_2026-10-21.csv     # offline strategy check (~2 min)
```

### 5. Run

From this root:

```bash
python main.py --dry-run                 # first run: signals + simulated orders, check logs/trade_<day>.log
python main.py                           # live (real orders on the account in .env)
systemd-inhibit --what=sleep:idle --why="cTrader bot" python main.py      # laptop: keep the host awake
cp deploy/ctrader-bot.service ~/.config/systemd/user/ && systemctl --user enable --now ctrader-bot
                                         # supervised (Restart=always, RestartSec=15, sleep inhibited;
                                         # WorkingDirectory=%h/spaces/cTrader/cSanOpenAPI)
loginctl enable-linger $USER             # keep the user service running after logout; logs: journalctl --user -u ctrader-bot -f
```

**Names (TASK 69, 2026-12-08).** Strategies are numbered 1 guard (was 10), 2 candle (was 8), 3 MQ4 baseline (was 6), and since TASK 156 4 kinetic (KineticV4); the old Strategy_1–5, 7 and 9 and the `structure` / `peaks` signal modes were removed. Profiles dropped the strategy prefix: `s10_<x>` → `<x>` (`s10_guard` → `guard`, `s10_touch_logit` → `touch_logit`), `s8_<x>` → `<x>` (`s8_candle` → `candle`, `s8_swing` → `swing`), `s6` → `mq4`. The old names and numbers still work (`PROFILE_ALIASES` with a ⚠️ note; `strategy_number`), so `--profile s10_guard` and `CTRADER_PROFILE=s10_guard` keep running the same thing. Older docs, task entries and replay tables use the old names. Profile fields and strategy internals lost their `s8_` / `s10_` prefixes too (`s10_touch_k` → `touch_k`, `s8_min_score` → `entry_min_score`, `s10_snapshot` → `guard_snapshot`; full table in `docs/design_v1.txt` V1-T84), and `strategy_state.json` is written under the key `guard` (`s10` is still read).

**Strategy profiles (V1-T57).** A profile bundles the strategy, signal mode, entry gate, exit rule (`close_when`: `always` / `never` / `sloping` / `firewall`), market firewall and trail under one name (`capp/strategies/profiles.py`). Plain `python main.py` runs profile `guard` (default since 2026-12-07, tag `v0.2-s10-guard`): candle-vote entries, profit-retention exit, peak_trough exits after +5 p, no loss close, firewall off. The former default `candle` (CLOSE always) is still available with `--profile candle`. Replay results per profile: `docs/design_v1.txt` V1-T57.

```bash
python main.py --list-profiles                        # names, descriptions, resolved settings
python main.py --profile guard                        # default since 2026-12-07 (tag v0.2-s10-guard)
python main.py --profile candle                       # former default (CLOSE always)
python main.py --profile candle_sloping               # CLOSE only while |ima30 slope| > 0.1 pips/bar (holds in sideways)
python main.py --profile guard                        # Strategy_1 (V1-T61): retention exit (keep 95 % once peak > ~2.8 p), peak_trough exits after +5 p, NO loss close
python main.py --profile loss                         # guard + loss-deepening sensor (V1-T74; TASK 52 step arm20 30 %): a loss close, opt-in
python main.py --profile touch_logit                  # touch + logit pass (V1-T75): touch OR sigmoid(Σ w·logit(candle P)) >= 0.7, w = min(1, 30 / TF min) = 1.0 on M1 (opt-in)
python main.py --profile touch_bayes                  # touch + Bayesian pass (V1-T72): touch OR candle-body posterior >= 0.7 passes (opt-in)
python main.py --profile touch                        # guard + touch loss sensor (V1-T70): CLOSE if no move of 0.1 ATR its way within 20 candles (a loss close; opt-in)
python main.py --profile guard_fm                     # guard + entry gate (V1-T63): BUY only if ima5 > ima14, SELL only if ima5 < ima14 (M1)
python main.py --profile zigzag                       # guard + zigzag window (V1-T108): CLOSE if the 2-ATR zigzag trend has not agreed with the trade in 20 candles (opt-in; D1 / H4 lead)
python main.py --profile zigzag_split                 # zigzag + split exit: in a loss >= k entry ATR (k by timeframe: H4 3, D1 1) the opposite candle vote closes it (opt-in; H4 / D1 only, a loss close)
python main.py --dry-run --timeframe H4 --profile candle_split   # V1-T115: candle vote + split, no guard window; depth auto H4 3 / D1 1 ATR (opt-in; H4 / D1 only, a loss close)
python main.py --dry-run --timeframe D1 --profile touch_logit_split   # V1-T115: touch_logit window + split (depth H4 3 / D1 1 ATR); ≈ candle_split on H4 / D1
python main.py --dry-run --timeframe H4 --profile zigzag_split   # V1-T110: run on H4 (or D1); env CTRADER_TIMEFRAME; default M1
python main.py --profile zigzag_logit                 # zigzag OR logit window (V1-T109): best replay on M1 (+942 / yr) and M5 (+1137); = zigzag on H4 / D1 (opt-in)
python main.py --profile touch_zigzag                 # touch OR zigzag window (V1-T109): replays = guard; kept for reference
python main.py --dry-run --timeframe M15 --profile kinetic   # Strategy_4 KineticV4 (TASK 156 / V1-T188): trend hugger, exit when all three slopes are flat or on the opposite signal; fetches a 10-day history seed first (opt-in; replay best USDJPY M15–H1, EURUSD negative)
python main.py --timeframe M15 --profile kinetic_manual      # KineticV4 entries, no automatic exit (close by hand), fresh re-entry; same as --profile kinetic --kv4-exit manual --kv4-reentry fresh
python main.py --profile kinetic --kv4-trade-q 0.8 --kv4-gate 0.5 --kv4-base-hours 6   # tune KineticV4 (--kv4-exit, --kv4-reentry, --kv4-trade-q, --kv4-trade-level, --kv4-flat, --kv4-base-q, --kv4-gate, --kv4-window-days, --kv4-wait, --kv4-base-hours; env CTRADER_KV4_*)
python main.py --profile candle_fwclose_vol           # firewall spread+regime+volume on entries; CLOSE only on firewall NOTRADE
python main.py --profile candle_fw_trend_alive_vol    # firewall spread+regime+volume (fw_trend_alive); CLOSE always
python main.py --dry-run --profile candle_sloping     # try a profile with simulated orders first
systemd-inhibit --what=sleep:idle --why="cTrader bot" python main.py --profile candle_sloping   # laptop, kept awake
# or in .env: CTRADER_PROFILE=candle_sloping
```

The console prints `Profile: <name> — <description>` and its summary line. The firewall switches below still work as overrides on top of the profile (`Profile: … (with overrides)`).

**Market firewall (V1-T55 / V1-T56).** Plain `python main.py` runs with the firewall **off** (profile `guard`) unless `CTRADER_FIREWALL` is set in `.env` or the environment. Off still logs the would-be decision. The switch (`--firewall`) picks which checks may block new entries: `off`, or any `+`-joined subset of `spread`, `regime` and `volume`, always checked in that order. The policy (`--firewall-policy`) is the rule the regime check uses, and it matters only when the switch includes `regime`. The volume check (`--firewall-volume-policy`, only `fw_quiet` so far) blocks entries when tick activity is quiet for the time of day; until its time-of-day baseline is ready it lets entries through. The firewall never closes a trade or blocks an exit.

```bash
python main.py --firewall off                         # explicit off (overrides CTRADER_FIREWALL in .env)
python main.py --firewall spread                      # block entries when ask − bid > max(0.5 pip, 0.25 × ATR pips)
python main.py --firewall regime                      # block entries when the regime is dead or whipsaw (default policy)
python main.py --firewall spread+regime               # both checks, spread first
python main.py --firewall volume                      # block entries when tick activity is quiet for this time of day (RVOL tod < 0.7)
python main.py --firewall spread+regime+volume --firewall-policy fw_trend_alive   # all three checks (best M1 replay so far)
python main.py --firewall regime --firewall-policy fw_trend_alive   # policies: fw_dead_or_whipsaw (default) | fw_whipsaw | fw_dead
                                                      #   | fw_trend (|EMA15 slope| > 0.1 pips/bar, either side) | fw_trend_alive (trend + not dead/whipsaw)
systemd-inhibit --what=sleep:idle --why="cTrader bot" python main.py --firewall spread+regime   # laptop, kept awake
python main.py --dry-run --firewall spread+regime     # try it with simulated orders first
# or in .env: CTRADER_FIREWALL=spread+regime+volume  CTRADER_FIREWALL_POLICY=fw_trend_alive  CTRADER_FIREWALL_VOLUME_POLICY=fw_quiet  (flags override .env)
```

Check the console after startup: the profile summary shows `firewall=<mode>(<policy>, <volume policy>)`. Shortly after the history seed the log should show `✅ TodRVOL seeded [USDJPY]: <n> bars, <d> days` (a separate 7-day M1 fetch that only feeds the time-of-day RVOL). `⚠️ TodRVOL seed failed` means the volume check stays in warm-up and lets entries through.

Healthy startup:
- **Console:** `✅ LIVE — orders will be sent` (or `⚠️ DRY RUN`), then `Profile: guard — guard: …` and its summary line (Strategy_1, candle, firewall off), then symbol, meta and history-seed lines (`✅ Loaded <k> historical bars … (capacity=2000)`) and the position reconcile.
- **Log** (`logs/trade_<UTC day>.log`): `✅ TCP/TLS connected` → `✅ Application authenticated` → `✅ Account <id> authenticated — session ready` → `▶️  Session 1 ready — trading enabled (<n> open position(s))`, and `✅ TodRVOL seeded [USDJPY]: …` once per process (V1-T56).
- **Every closed M1 bar:**
  - `New bar closed: <time> [USDJPY] O=… ATR=… ADX=… avgPnL=… SIG=…`
  - `TickVol [USDJPY] ticks=… rvol5=… … | quotes n=… up=… down=… imb=…` (V1-T51)
  - `Firewall [USDJPY] TRADE reason=off spread=0.30p limit=0.50p regime=OPEN:open volume=OPEN:normal (fw_dead_or_whipsaw@v1, mode=off) would=TRADE:…` (V1-T55 / V1-T56)
  - `Regime [USDJPY] UP (structure_eff_veto@v1: trend) up=… down=… side=… | structure=UP:hh_hl efficiency=… …` (V1-T54)
  - `Total Trade Profits: … Active Strategy: 1`
  - `Signals [USDJPY] Strategy_1 (active): … | Peak/Trough: … | Peak/Trough alt: …`
  - plus `EXEC` / `FILL` / `TRADE` lines when it trades
  - and one row each in `logs/tickvol_<day>.csv` and `logs/regime_<day>.csv` (the regime row ends with `ima5/14/30_slope` and `_angle`, V1-T64)
  - dataset rows in `logs/datasets/std_<day>.csv` (V1-T65) arrive late: a row is written once its swing label is known (minutes to hours); the console shows `Dataset: std → logs/datasets/` at startup
- **In dry-run:** orders are simulated (`[EXEC] … (dry_run)`), the startup reconcile is skipped and average PnL is 0.

Container and VPS setup: see §7 below.

### 6. Troubleshooting

- **`Missing required environment variable: …`:** `.env` is missing or incomplete.
- **`❌ Auth failed before ready` / Open API error at startup:** bad client id/secret, an expired token with no refresh token, or an account/host mismatch. Auth failures before the first ready session are fatal and exit with code 1. Later ones retry and become fatal after 5 in a row (`MAX_AUTH_FAILURES`).
- **`Dropping connection: host sleep / stall detected` or `no inbound data`:** expected after sleep or network drops. The app reconnects, re-authenticates, reseeds and reconciles by itself (V1-T42). Trading pauses until `Session N ready`.
- **Far fewer than 2000 history bars (Monday morning):** the seed window spans the weekend gap, so long MAs have less warm-up (G16).
- **`EXEC … open` every bar but no `FILL`, nothing on the cTrader web UI:** the server is rejecting the orders. Since V1-T62 the log shows `❌ Order rejected by server: <code> <description>` and `❌ EXEC [USDJPY] error …`. Check the account in cTrader (active, balance / free margin, trading allowed, market open) and try one manual order.
- **No `New bar closed` lines:** the market is closed, or the live trendbar subscribe failed (look for `❌`).
- **Existing positions not managed:** they were opened under another label (legacy `GrokApp`). Only `cSanOpenAPI` is reconciled (G21).

**Run only one instance per account.** Two bots with the label `cSanOpenAPI` on the same account will both trade, so stop the laptop bot before starting a container or VPS copy.

### 7. Container (Docker, V1-T43) and cloud VPS

Files (all in this root):
- `Dockerfile`: a dependency layer (python:3.12-slim plus pinned libs), then the app layer (`csys/`, `capp/`, `tools/`, `main.py`, `deploy/healthcheck.py` only, so no docs or secrets). Runs as uid `BOT_UID` (default 10001).
- `deploy/requirements.docker.txt`: tested pins. **protobuf must stay 3.20.1.**
- `compose.yaml`: volumes, restart policy, log rotation.
- `.dockerignore`: keeps `.env`, tokens, logs and `env_setup.txt` out of the build context. The image contains code only; credentials come from `.env` at runtime.
- `deploy/healthcheck.py`: the HEALTHCHECK. It reads `/app/state/health.json`.

Host → container mapping:

| Host (this root) | Container | Contents |
|---|---|---|
| `data/logs/` | `/app/logs` | `trade_<day>.log`, `trades_<day>.csv`, `ml/` |
| `data/state/` | `/app/state` | `.ctrader_tokens.json` (refreshed tokens, keep), `health.json`, `strategy_state.json` (Strategy_1 peaks) |
| `.env` | process env | `CTRADER_*` credentials and options |

From this root:

```bash
mkdir -p data/logs data/state && chmod 700 data/state && chmod 600 .env
# build with your uid so the bind mounts are writable (or: sudo chown -R 10001:10001 data/)

# compose (recommended)
BOT_UID=$(id -u) docker compose up -d --build     # build + start in background
docker compose logs -f                            # console (also in data/logs/)
docker compose ps                                 # STATUS shows (healthy) / (unhealthy)
docker compose down                               # stop (SIGTERM → clean shutdown)
docker compose up -d --build                      # redeploy after a code change
# first run dry: CTRADER_DRY_RUN=1 in .env (or uncomment `command: ["--dry-run"]` in compose.yaml)

# plain docker
docker build --build-arg BOT_UID=$(id -u) -t ctrader-bot .
docker run -d --name ctrader-bot --env-file .env \
  -v "$PWD/data/logs:/app/logs" -v "$PWD/data/state:/app/state" \
  --restart unless-stopped --init --log-opt max-size=10m --log-opt max-file=5 \
  ctrader-bot                                     # append args: ctrader-bot --dry-run --log-level debug
docker logs -f ctrader-bot ; docker stop ctrader-bot && docker rm ctrader-bot

# health
docker inspect --format '{{.State.Health.Status}}' ctrader-bot
docker inspect --format '{{range .State.Health.Log}}{{.Output}}{{end}}' ctrader-bot
cat data/state/health.json
```

The container turns **unhealthy** when the health file is more than 60 s old (event loop stuck), on a fatal auth error, or after being disconnected for more than 5 minutes. Short drops heal in-app (V1-T42). A fatal auth error exits 1, and `restart` brings the container back. Plain docker doesn't restart an unhealthy container on its own, so add autoheal or an external monitor.

Cloud VPS notes:
- **One instance per account.** Stop the laptop bot first.
- **Size:** 1 vCPU / 1 GB RAM is enough (image ≈ 540 MB, process < 300 MB). Add swap on 512 MB machines.
- **Region:** near the broker (cTrader/FxPro: London / EU). The endpoint is `demo|live.ctraderapi.com:5035`.
- **Network:** outbound only (TCP 5035, 443 for image pulls). Inbound only SSH, key-based (`ufw allow OpenSSH; ufw enable`).
- **Time:** keep NTP on (`timedatectl set-ntp true` or chrony). The container runs in UTC.
- **Secrets:** copy `.env` over SSH (`scp`), `chmod 600`, never commit it. Keep `data/state/`. If it's lost, the bot falls back to the `.env` tokens, which a refresh may have rotated; paste fresh tokens if so.
- **Boot:** `sudo systemctl enable docker`. `restart: unless-stopped` brings the bot back after a reboot.
- **Updates:** use unattended-upgrades for the OS. Redeploy the bot with `git pull && docker compose up -d --build`.
- **Disk:** `data/logs` rotates daily but is never pruned. Docker logs are capped at 10 MB × 5. Prune old logs and run `docker image prune` now and then.
- **Monitoring:** `willfarrell/autoheal`, or an uptime check on `docker compose ps`. Back up `data/state/` and `data/logs/`.
- **No host sleep on a VPS,** so `systemd-inhibit` and `deploy/ctrader-bot.service` are only for the laptop.

## Commands

Run everything from this root. Imports are top-level `csys` / `capp` and there is no package install. Python 3.11+ (the `genai` env has 3.12). Setup is covered in the section above.

In this tool shell `conda activate` is unreliable, so call the env's interpreter directly: `/home/azure/dev/miniconda3/envs/genai/bin/python` (the base `python` lacks `ctrader_open_api`).

```bash
pip install -r deploy/requirements.docker.txt   # tested minimal pins (see Setup); _requirements.txt is older, no protobuf pin
python main.py                          # live trading app (connects to cTrader and places real orders)
python main.py --dry-run                # orders simulated (or CTRADER_DRY_RUN=1 in env/.env)
python main.py --log-level debug        # off | bar | signals (default) | debug (debug also logs every T_SIG field, e.g. pt2_data scores)
python main.py --ml-capture             # per-bar feature rows → logs/ml/features_<day>.csv
python main.py --timeframe H4           # bar timeframe M1 (default) | M5 | M15 | M30 | H1 | H4 | D1 (env CTRADER_TIMEFRAME, V1-T110)
python main.py --dataset off            # TASK 41 dataset capture: std (default) | off (env CTRADER_DATASET) → logs/datasets/std_<day>.csv
python main.py --profile candle_sloping               # V1-T57 strategy profile (default guard; env CTRADER_PROFILE); --list-profiles
python main.py --pt-mode swing          # override: Strategy_2 signal: candle (default) | swing  (env CTRADER_PT_MODE)
python main.py --profit-trail           # ATR ProfitTrail over Strategy_2 (default off; env CTRADER_PROFIT_TRAIL=1)
python main.py --firewall regime        # V1-T55/T56 market firewall: off (default) or any '+' subset of spread | regime | volume
                                        #   (env CTRADER_FIREWALL); --firewall-policy fw_dead_or_whipsaw | fw_whipsaw | fw_dead | fw_trend | fw_trend_alive;
                                        #   --firewall-volume-policy fw_quiet

# Offline replay (no orders; reads local bar CSVs)
python tools/replay.py logs/bars/4_M1_2026-10-05_2026-10-21.csv                          # M1, all variants (~2 min)
python tools/replay.py logs/bars/4_M1_*.csv --resample 5 --warm 600                       # M5 built from M1 (M15: --resample 15 --warm 520)
python tools/replay.py logs/bars/*.csv --window 2026-10-20T01:00 2026-10-20T05:30         # mark-to-market detail for a window
python tools/replay.py --fetch --symbol 4 --days 60                                       # read-only M1 download; connects with the live token, so ask first
python tools/tick_fetch.py --symbol 4 --from 2026-12-07 --to 2026-12-18                  # read-only past ticks, one file per day in logs/ticks/ (V1-T216); uses the live login, ask first
python tools/replay.py --fetch --symbol 1 --days 366 --digits 5                            # EURUSD: pass --digits 5 (default 3 is USDJPY's and rounds EURUSD prices to 0.001)
python tools/kv3_replay.py logs/bars/4_M1_2023-12-13_2026-12-18.csv --signal-tf M30 --pair 10 15 --bars 3 5 --grid --start 2024-01-08   # KineticV3 read on M30, traded on M1 (V1-T159; no swap unless --swap-long/--swap-short; t133 waits one bar after an exit, --wait 0 for the pre-V1-T184 numbers)
python tools/kv3_replay.py logs/bars/4_M15_2018-11-12_2026-12-10.csv --pair 15 30 --bars 5 5 --grid --loss-clock 10 [--hold]   # add a loss clock exit (N closes in a row at a net loss); --hold drops the signal exit (TASK 139 / V1-T168)
python tools/random_benchmark.py null logs/bars/4_M1_2020-12-09_2026-12-18.csv --holds 15 30 60 --start 2024-01-08   # random-trade benchmark per hold (V1-T161)
python tools/random_benchmark.py compare logs/bars/4_M1_2020-12-09_2026-12-18.csv --trades trades.csv [--match-hour]   # signal vs random twins (CSV: entry_time, side, hold_bars | exit_time)
python tools/random_benchmark.py compare logs/bars/4_M1_2020-12-09_2026-12-18.csv --trades 'logs/trades_2026-12-*.csv'   # the live bot's journal vs random twins (bars must cover the trade days)
python tools/random_benchmark.py overlay logs/bars/4_M1_2020-12-09_2026-12-18.csv logs/bars/1_M1_2023-12-14_2026-12-18.csv --holds 15 60 120 --start 2024-01-08   # → logs/random_benchmark_overlay.png
python tools/scorecard.py logs/bars/4_M1_2020-12-09_2026-12-18.csv --tf M15 --start 2021-01-04 --signals kinetic guard candle coin [--max-days 5]   # one ruler for every signal: gate, side, top, bottom vs chance (V1-T209; own trades: --trades CSV --family terrain|raider; --out appends a CSV row)
python tools/exit_bench.py logs/bars/4_M1_2020-12-09_2026-12-18.csv --tf M15 --start 2021-01-04 --split 2024   # exit sensors on the 8 h rule's trades vs a matched random exit (V1-T190; --trades CSV from replay.py --trades-out, --any-pl, --skip-slow, --out)
python tools/manual_exit_bench.py start [--session NAME] [--n 150] [--tf M30]              # manual exit bench (V1-T199): blind bar-by-bar replay in the browser (127.0.0.1:8765), resumes; C curve / R raider once per trade (--no-modes: off); Z wide (20 days) / close view; log in logs/manual_exits/
python tools/manual_exit_bench.py report [--session NAME] [--labels labels.csv]          # judge the session vs the base and matched random exits
python tools/manual_raid_bench.py start [--session NAME] [--tf M5] [--n 100]               # manual raid bench (V1-T202): own entries on M1–M5; B / S enter, X exit, N next hunt, Z view (127.0.0.1:8766), resumes; log in logs/manual_raids/; --guard [pct|pips]: the bench closes raids at 2 ATR against you and by closeOnProfit % (or its pip twin), you pick the entry and may leave early; --live: the last candle forms minute by minute (→ a minute, ↑ to the candle's close); keys 1–5 before an entry mark the reading you saw; --zones: shaded regions where price turned back, with their counts (H hides; V1-T210); --breath: marks a full (dot) / empty (ring) Bollinger breath (V1-T212); --vengeance: B / S locked until V marks exhaustion, 15 min to enter, 15 min pause after an exit (V1-T229); --exhaustion: no trades, V marks only, fixed price scale (V1-T232)
python tools/manual_raid_bench.py report [--session NAME] [--labels labels.csv]          # entries vs random similar days, exits vs random exits at your own pace
OMP_NUM_THREADS=4 python tools/boosted_eval.py logs/bars/4_M1_2020-12-09_2026-12-18.csv --horizons 5 10 100 1000 --train-start 2021-01-04 --test-years 2024 2025 2026   # boosted metric walk-forward (V1-T164; --timeframe M30, --n-metrics, --categories; add `heartbeat` to --categories for the 1 / 2 / 5 h heartbeat inputs, V1-T204; its trade table ignores the 21–23 UTC rollover spreads)
python tools/replay.py logs/bars/4_M1_*.csv --profiles touch --quiet --gate gate.csv --trades-out trades.csv   # entry gate (CSV time, allow; allow 0 blocks flat entries) + trade list (V1-T165; kv3_replay.py takes --gate / --trades-out too)
python tools/build_dataset.py logs/bars/4_M1_2026-10-02_2026-12-03.csv [--resample 5] [--no-signals]   # offline dataset (V1-T65) → logs/datasets/offline/
python tools/signal_eval.py ...                                                            # forward-return evaluation of logged signals (V1-T37)
python tools/candle_prob_eval.py logs/bars/4_M1_*.csv [--resample 5] [--horizons 1 5 20]   # rank candle P(buy) methods by AUC + µs/candle (V1-T73)
python tools/oracle_eval.py                                                               # hindsight profit ceilings M1–D1 → docs/oracle_readings.csv (V1-T104); efficiency = replay net / zz4
python tools/oracle_eval.py --symbol 1 --trades-dir logs/oracle                           # EURUSD ceilings → docs/oracle_readings_eurusd.csv + hindsight trades logs/oracle/1_<tf>_2025-26_<oracle|zz1|zz2|zz4>.csv (V1-T169)
python tools/oracle_eval.py --m1 4_M1_2023-12-13_2026-12-18.csv --trades-dir logs/oracle   # USDJPY on the EURUSD basis → docs/oracle_readings_usdjpy_m1.csv (V1-T169 follow-up)
python tools/tick_volume_eval.py logs/tickvol_*.csv                                      # rank tick-volume metrics: activity vs direction (V1-T51)
python tools/regime_eval.py logs/bars/4_M1_*.csv [--resample 5 --warm 600] [--regime-er 0.25 0.25]  # rank regime lenses / policies (V1-T54)
python tools/replay.py logs/bars/4_M1_*.csv --regime-policy structure_eff_veto+vol --regime-er 0.25 0.25  # rg:consensus variants with a chosen policy
python tools/replay.py logs/bars/4_M1_*.csv --profiles candle candle_sloping   # replay chosen profiles only (V1-T57; default all; --list-profiles)
python tools/replay.py logs/bars/4_M1_*.csv --trend-min 0.1 --trend-span 1 --trend-ema 15   # trend lens for fw:trend / fw:trend+alive (V1-T55 rev 3)
python tools/replay.py logs/bars/4_M1_*.csv --tod-seed-days 7   # trade 7 days later, seed TodRVOL from the skipped bars (fw:*volume variants, V1-T56)
```

Strategy_2 settings that have no CLI flag are set in a profile (`capp/strategies/profiles.py`, V1-T57) or the `CStrategies` constructor: `entry_min_score` (entry gate, default 0.6), `candle_close` (default True; False = exit only on an opposite signal), and `regime_gate` (V1-T54, default `"off"`; `"consensus"`, `"lens:<name>"` or `"lens:a+lens:b"` block flat entries against the regime). Regime settings live in `SanSignals(regime_policy="structure_eff_veto", regime_er=(0.20, 0.30))`. Policies: `structure_only`, `structure_eff_veto`, `majority`, `structure_eff_veto+dist`, `structure_eff_veto+vol`. The best replay so far is `structure_eff_veto+vol` with ER 0.25/0.25; it is not the default until the user picks the gate. The same goes for `SanSignals(pt2_trend_ma=14, pt2_lookback=5, pt2_decay=0.75)`. Timeframe (M1) and ProfitTrail size (3/2 ATR) are not settings either. Replay variants cover them.

Container (V1-T43): `BOT_UID=$(id -u) docker compose up -d --build` from this root. Full steps and VPS notes: Setup and run §7 above.

`requirements.txt` is a full `pip freeze` of a large ML environment (torch, etc.) and is not the app's minimal set. `basic.py` is an incomplete experiment, so don't treat it as an entry point.

There is **no test suite or linter**. Check pure functions (indicators, signals, stats, utils, physics) directly with `python -c` using small series, and check signal or strategy changes with `tools/replay.py`. Check order logic with `OrderExecutor(..., dry_run=True)`. Smoke-test construction with `CTraderApp(CTraderConfig('x','y','z',1), active_strategy=2, dry_run=True)` (no network). Running `main.py` connects to a real account, so don't run it unless the user asks. `.env` provides the credentials listed in Setup §2, loaded by `csys.ctrader_api.config.load_config()`. Never print its contents.

## Architecture

There are two layers with a strict dependency rule: **`capp` may import `csys`, and `csys` must never import `capp`.**

- `csys/` (system): `ctrader_api/client.py` `CTraderOpenAPI` is the protobuf client built on Twisted Deferreds, with heartbeat, watchdog, reconnect and token refresh (V1-T42). `ctrader_api/execution.py` `OrderExecutor` holds the order policy (`position_side(sid)`). `ctrader_api/config.py` loads settings. `ctrader_api/ctypes.py` holds the **canonical** types `SIG`, `DTYPE`, `T_SIG`, `IndData`, `SymbolMeta`, `decode_trendbar`. `csys/ctypes.py` is only a re-export facade. `cindicators/` holds pure MA/ATR/ADX/StdDev/RSI/Stochastic/OBV/Chaikin (CMF, oscillator) functions plus `snapshot.compute_indicators`, which fills an `IndData`. Never add another types module under `capp`.
- `capp/` (business):
  - `ctraderapp.py` `CTraderApp` is the orchestrator. Defaults: `pt_mode="candle"`, `profit_trail=False`.
  - `signals/`: `signals.py` `SanSignals.init_sig` builds a `T_SIG` (kinetic MQ4/v1/v2, slope distribution, peak/trough). `body_vote.py` is `peak_trough_sig_v2`. `swing.py` is `SwingStructure`. `stats.py` has `slope_val`, `slope_distribution`, `compute_stencil_kinematics`, `mql_at`. `SanSignals.close_on_profit_percentage_sig` (V1-T60, MQ4 `closeOnProfitPercentageSIG`) is a stateless profit-retention exit in pips; the caller passes current and peak profit. Strategy_1 uses it through `ProfitRetentionSensor`.
  - `strategies/strategies.py`: `CStrategies.evaluate` with Strategy_1..4 (TASK 69: 1 guard, 2 candle, 3 MQ4; old numbers 10 / 8 / 6 still map; TASK 156: 4 kinetic, run by `strategies/kinetic.py` `KineticV4Runner` inside `decide` from the bars), plus `ProfitTrail`. Strategy_1 (V1-T61, TASK 36) opens like Strategy_2 and exits by profit only: `close_on_profit_percentage_sig` alone until the peak passes `guard_pips`, then also the peak_trough CLOSE / opposite; no loss close. Opt-in touch guard (V1-T70, profile `touch`): a loss sensor that closes the trade (`touch_fail`) if no closed candle's high / low reached `touch_k` × ATR pips its way within `touch_n` candles; `touch_bayes` (V1-T72) also passes the trade when the candle-body posterior reaches 0.7. It keeps per-symbol entry / peak state and gets the fill price through `evaluate(entry_price=…)` (`CTraderApp._entry_price`). The strategy does no I/O: `CTraderApp` saves `guard_snapshot()` to `strategy_state.json` after live cycles, loads it at startup, and on every history seed folds the missed bars into the peak (`guard_observe`). A state that sees a flat book is stashed, so the pre-reconcile seed cycle can't erase it.
  - `sensors/` (V1-T73, TASK 61): trade sensors for guard windows. One contract (`start(side, EntryContext)` → `update(CandleInput)` → `SensorReading(value, HOLD / PASS / FAIL)`, sticky, `to_dict` / `sensor_from_dict`). Kinds: `ProfitRetentionSensor` (closeOnProfitPercentageSIG, CLOSE verdict; Strategy_1's retention exit), `LossDeepeningSensor` (closeOnLossPercentageSIG + LossTracker, FAIL; profile `loss`), `TouchSensor` (raw k · ATR), `BayesSensor` and `LogitSensor` (w per timeframe: `logit_w_for_tf` = min(1, 30 / TF min); profile `touch_logit`) (read `capp/physics/candle_prob.py`, the candle → P(buy) method registry: `heuristic` default, `clv`, `body`; add one with `register_candle_prob`), `AnyOf`, `AllOf`, `GuardWindow(sensor, n)`. Strategy_1's touch guard is `GuardWindow(TouchSensor)` / `GuardWindow(AnyOf(Touch, Bayes))`. All O(1), 0.6–8.5 µs per candle. Accuracy of candle methods: `tools/candle_prob_eval.py`.
  - `tradelog/`: `agent.py` `TradeLogAgent` (daily log files, levels, signal comparison line, shadow paper books), `journal.py` `TradeJournal` (real fills, slippage, costs, MFE/MAE, exit reason → `trades_<day>.csv`), `ml.py` (feature CSV).
  - `utils.py`: `SanUtils.get_total_trade_profits` (pure math only).
  - `physics/`: NumPy/SciPy helpers: `metrics.py` (MarketMetrics port V1-T33, `find_extrema`, `covariance_matrix_determinant`; V1-T58: `candle_character`, `slope_peak_retention`, `zscore_band`, `return_autocorr`, `variance_ratio`, `ma_cluster_spread`, `linreg_fit`; V1-T59: `return_pacf`; V1-T91 (TASK 77): `scatter_plot` (MQ4 scatterPlot: slope / intercept / r² of any series, `start` / `length` window); all in pips, not wired) `math.py` (determinants; `acf`, `pacf` wrap statsmodels) and `candle_bayes.py` (V1-T71, TASK 59: `candle_pressure` reads one candle as P(buy) from body / tails, `CandleBayes` / `candle_bayes` update P(trade moves its way) per guard-window candle: prior, likelihood, evidence, posterior; heuristic, not wired). Review table: `docs/metrics_math_review.md`.
  - `signals/regime.py`: market regime panel (V1-T54).
    - **Lenses:** structure (reuses the swing tracker), efficiency, atr_slope, volatility, adx, ma, kinetic, distribution, trend (EMA15 slope in pips/bar, V1-T55 rev 3), activity (tick volume, V1-T56). Trend and activity are not part of the consensus. Each returns a `RegimeView` (verdict, direction, strength, energy, reason, values in pips).
    - **Consensus:** a policy from `POLICIES` (default `structure_eff_veto`) gives `T_SIG.market_regime`; the full panel is in `T_SIG.regime`.
    - **Build:** done once per bar in `init_sig`. Stateless apart from the swing tracker, so reseeds reproduce it exactly.
    - **Logging:** a `Regime` line and `logs/regime_<day>.csv`.
    - **Gate:** `CStrategies(regime_gate=…)`, off by default.
    - Spec, results and the pending gate choice: `docs/design_v1.txt` V1-T54.
  - `strategies/firewall.py`: market firewall (V1-T55), the outer shell over entries.
    - **Order:** SPREAD → REGIME → VOLUME. Output `SIG.TRADE` / `SIG.NOTRADE` + reason, decided once per closed bar per symbol inside `CStrategies.decide` (V1-T57: each strategy owns its firewall, built from its profile), before ProfitTrail and the executor. Spread comes in as `IndData.spread_pips`, set by `CTraderApp` from the cached quote on live cycles.
    - **Never closes:** NOTRADE only turns a flat-book BUY/SELL into NOSIG. CLOSE, same-side and opposite signals pass. No alignment with the regime: the regime side may be opposite to the signal (user decision).
    - **Spread stage:** NOTRADE when `ask − bid` (pips) > max(0.5, 0.25 × ATR pips); unknown spread (no quote, history seed, replay) → TRADE `spread_unknown`.
    - **Regime stage:** `FIREWALL_POLICIES` in `regime.py` (default `fw_dead_or_whipsaw`: volatility dead or distribution whipsaw → NOTRADE; volatility warm-up → NOTRADE). Rev 3 (user decision): a trend must **exist**, either side, never matched with the signal: `fw_trend` (trend lens, |EMA15 slope| > 0.1 pips/bar, else NOTRADE "flat") and `fw_trend_alive` (also dead / whipsaw → NOTRADE; best M1 replay, 0.156 p/trade). The default policy is unchanged until the user picks.
    - **Volume stage (V1-T56):** `FW_VOLUME_POLICIES` (`fw_quiet`): the activity lens says quiet (time-of-day RVOL < 0.7) → NOTRADE; activity warm-up → TRADE `volume_unknown`.
    - **Off (default):** answers TRADE but still computes the would-be decision, logged as `would=` and as a `Strategy_2 +fw` paper book (`Strategy_2 no-fw` when on). `fw_*` / `spread_pips` columns lead `regime_<day>.csv`; the journal's entry reason carries `[fw TRADE:…]`.
  - `tick_volume.py`: the only tick-volume module (V1-T50; the user's `TickVolumeTracker` was merged in by V1-T52, and `physics/tick_volume.py` is gone). Bar-based RVOL (rolling and time-of-day), spikes, CLV buy/sell split, delta/CVD, effort vs result and VPA. Live: `TickPressure`, which logs both strict and tick-rule quote pressure plus a pressure EMA, and `TodRVOL`, a streaming time-of-day RVOL. Since V1-T56 `TodRVOL` lives in `SanSignals` (fed in `init_sig`; `seed_tod()`), seeded at startup by a separate 7-day M1 fetch (`CTraderApp._seed_tod_history`), so it no longer reads NaN for days after a restart. The regime panel's **activity** lens computes the bar metrics once per bar (last 300 bars) and reads the closed bar's quote counts from `IndData.quote_bar`; `_tick_volume_row` reuses them. Since V1-T51 `CTraderApp` feeds every quote change into a per-symbol `TickPressure` (`_feed_tick_pressure`). At each bar close it logs a `TickVol` line and a row in `logs/tickvol_<day>.csv` (`TradeLogConfig.tick_volume_csv`, default on); with `--ml-capture` the same columns also go to the ML CSV. No signal or strategy reads it; only the firewall's volume stage (off by default) does. Evaluation results and the usage table are in `docs/design_v1.txt` V1-T50/T51 and G25.
- `tools/`: `replay.py` (offline variant replay, `--resample`), `signal_eval.py`.

**Strategy_2 (not MQ4; its candle vote is also Strategy_1's entry)** reads `T_SIG.peak_trough_sig`, chosen by `pt_mode`:
- `candle` (default) = `peak_trough_sig_v2` in `body_vote.py`
- `swing` = `SwingStructure`
- (`structure` / `peaks` were removed in TASK 69)

It has a 0.6 entry gate when flat (`entry_min_score`) and needs `position_side` passed into `evaluate`. Exact algorithms: `docs/design_v1.txt` §1.7 / §1.8. Replay results and open problems: V1-T44..T49, G23, G24.

**Per-bar pipeline** (`CTraderApp._finish_signal_cycle`): `compute_indicators(ind)` → (live only) `fetch_position_pnls()` → `CStrategies.evaluate(ind, total_trade_profits, position_side)` (`init_sig` → `decide`: `Strategy_N` → the profile's `MarketFirewall` (entries only) → `close_when` → `SIG`) → optional `ProfitTrail` → `OrderExecutor.handle_signal` → `_sync_position_state` → `TradeLogAgent.on_cycle` (with the tick-volume row from `_tick_volume_row`). `data.quote_bar` (closed bar's quote counts) and `data.spread_pips` are set just before `evaluate`. Separately, every spot quote change feeds `TickPressure` (`on_tick` → `_feed_tick_pressure`). Indicators and signals are computed **once per bar**. The rest of the cycle only reads `IndData` / `T_SIG`. The history seed runs with `execute=False`, and orders go out only after `_hist_ready`.

**Lifecycle:** auth → `on_init` → subscribe spots → symbols → `get_symbols_by_id` (SymbolMeta) → `init_ind_data` seeds trendbars for each symbol → reconcile positions → subscribe live trendbars → `on_message` loop. A new bar is detected when the live trendbar minute rolls. A bar gap (host sleep) reloads history (V1-T39). Spot mid-price synthetic bars are the fallback until live trendbars flow.

## Invariants and gotchas

- **Series indexing:** `IndData` deques run oldest → newest (`[-1]` is newest). MQ4/cBot `shift` counts from the other end (0 = newest). Always convert with `mql_at` / `mql_index`. Live analysis uses shift=1, the last closed bar. `[-1]` is the forming bar and is never used by signals.
- **Execution policy:** at most one position per symbol under the trade label, with no pyramiding and **no SL/TP**. A BUY/SELL while flat opens a position. The same side is a no-op. An **opposite signal only closes**, with no reversal in the same cycle. CLOSE closes. Changing any of this requires an explicit redesign task (V1-T18/T19). Exits are therefore signal-driven only: no stop-loss, take-profit, time or PnL exit for Strategy_2.
- **Async:** the trading path uses Twisted Deferreds, never asyncio. The PnL fetch is single-flight (`reconcile` then `get_unrealized_pnl` in sequence, and concurrent symbols join one in-flight Deferred). Joiner Deferreds must not chain onto the master (`_share_pnl_result`). On failure the average PnL degrades to 0. Network calls belong in `CTraderApp`, never in `utils.py`.
- **Connection health (V1-T42):**
  - Every TCP connect rebuilds the whole session (auth → `on_init` → resubscribe → reseed → reconcile). Treat `on_init` as re-entrant and gate its callbacks with the session number (`_stale(gen)`).
  - `api.send()` fails with `NotReadyError` before auth and raises `ApiError` on `ProtoOAErrorRes`. Handle errbacks and never treat an error reply as data.
  - Trading (`_hist_ready`) is off from disconnect until reconcile succeeds.
  - Refreshed tokens live in `.ctrader_tokens.json` (this root). Like `.env`, never print it.
  - A second connection (e.g. `replay.py --fetch`) uses the same token and can refresh it, so ask before running one while the bot is live.
- Protobuf fields like `symbolId` can come back as repeated containers. Coerce them to `int` before using them as dict keys. The SDK also forwards every RPC response and event to `on_message`, so `on_tick` only handles `ProtoOASpotEvent` (`is_spot_event`); keep that gate in any new handler (V1-T03, partial).
- `IndData.period` is in **seconds** (M1 → 60), via `period_seconds()`.
- **Pips, not price (user rule, 2026-12-01):** convert every price distance, slope, range, ATR and threshold to **pips** (`resolve_pip(pip_size, point)`) before comparing or logging it. Never compare raw price differences with thresholds. Price levels such as a swing peak may be stored as prices, but distances between them are computed in pips. MQ4 code often mixed units, e.g. pips/bar slopes against a price-unit ATR; ports must normalize both sides to pips.
- **Hardcoded defaults** (not yet config-driven, V1-T01):
  - `fxpair_arr=[4]` (USDJPY only; `[1, 4]` with EURUSD is commented out in `ctraderapp.py`)
  - M1 by default (`--timeframe` / `CTRADER_TIMEFRAME` since V1-T110), 2000-bar capacity/seed (`DEFAULT_HISTORY_BARS`; M5+ seeded in chunks, `HISTORY_CHUNK_DAYS`), 10000 volume
  - Strategy profile `guard` (default since 2026-12-07, tag `v0.2-s10-guard`; Strategy_1, candle vote, gate 0.6, retention exit, 5 p guard, firewall off). Former default `candle` (V1-T57 registry in `profiles.py`): Strategy_2, `pt_mode="candle"`, `entry_min_score=0.6`, `close_when="always"`, firewall off, ProfitTrail off; `sloping` exit defaults ima30 / 0.1 pips per bar / 5 bars
  - Firewall (V1-T55): mode `off`, policy `fw_dead_or_whipsaw`, volume policy `fw_quiet`, spread limit max(0.5 pip, 0.25 × ATR pips), `open_bars=1` (`FW_*` in `firewall.py`); activity quiet < 0.7 / active > 1.5 (`ACT_*` in `regime.py`); TodRVOL seed 7 days (`TOD_SEED_DAYS` in `ctraderapp.py`)
  - `mq4_profit_close_threshold=2.0` (Strategy_3, MQ4 baseline)
- **Log times:** `trade_*.log` and `trades_*.csv` are in UTC. The user's cTrader screenshots are in UTC-5.
- **Judging strategies:** use `tools/replay.py` over many days with costs (0.3 pip spread + 0.70 USD per round turn ≈ 1.4 pips on 10k USDJPY), not one day of live P&L. Report gross pips, trade count and net USD. **Rollover trap (V1-T204):** bars are bid prices and the logged USDJPY spread is ≈ 1 p at 20–21 / 23 UTC and ≈ 15 p (up to 25) at 22 UTC (17:00 New York, an hour earlier in UTC in summer), so leave out New York 16:00–19:00 or use the logged spreads before believing a short-hold edge.
- Style: `from __future__ import annotations`, dataclasses and type hints, snake_case with camelCase aliases kept for MQ4 parity (`fastSlowSIG`, `slopeVal`). Logs use ✅/❌/⚠️ prefixes. Document any intentional deviation from MQ4/cBot in the module docstring.
