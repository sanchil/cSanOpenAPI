# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository. The repository is **`~/spaces/cTrader/cSanOpenAPI`**: a git repo with a GitHub remote, and the only working folder. All paths below are relative to this root unless they start with `~`.

**Where each kind of information lives (one owner per topic):**
- **`CLAUDE.md` (this file):** project structure, environment setup, credentials and env vars, how to run, verify and troubleshoot, where the bot runs, and working conventions. Update it whenever defaults, files, commands or the run location change.
- **`docs/design_v1.txt`:** the blueprint. Architecture contracts, signal and strategy specs, invariants, gaps (G#), task specs and the status board (V1-T#), and replay results. Don't duplicate specs or results here; point to them.
- **`docs/TASKS.txt`:** the user's task requests (TASK N). Read-only for Claude unless asked, and never copied into the other two.

**History.** Until 2026-12-01 the work happened in `~/spaces/cTrader/claude/claudeApp_v1`, and this repo was a mirror kept in sync by copying. That folder is now a **retired, read-only archive**: don't edit it or sync to it. The workspace `~/spaces/cTrader/claude/` keeps only a pointer `CLAUDE.md`, an old `TASKS.txt` copy and `code_base/`. "claudeApp_v1" in older tasks and design entries means this code base.

## What this project is

The goal is to port the **live execution path** of an MQ4 trading EA (and its partial C# cBot port) to Python on the **cTrader Open API**. Port the behavior, not every line. MQ4 has a lot of unused code, and only the path that starts at `HSIG::initSIG` matters. Since TASK 21 the live strategy is an intentional non-MQ4 design: Strategy_2's candle vote, and since 2026-12-03 Strategy_1 (`guard`, the default profile since tag `v0.2-s10-guard`), which opens on the same vote and exits on profit only. Strategy_3 remains the MQ4-parity baseline.

- **`docs/TASKS.txt`:** the user's numbered task list (TASK 1 … TASK 62 so far). Requests like "execute TASK N" refer to it. Task inputs live in `docs/inputs/`; trade screenshots and logs live in `logs/`.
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
│   ├── algo.txt                           # TASK 48: plain-language algorithms as built: peak_trough_sig_v2 (+ draft corrections), retention / Strategy_1, kinetic MQ4 / v1 / v2, thermostat, kinetic thermostat, slope retention, slope distribution, EXIT 9 failure checks touch / close / armed (TASK 53, replay only), sensor scaling (TASK 56), signal structure SIGNAL + GUARD_WINDOW (sensors) + COOLING (§12, TASK 57), sensor models (§14, TASK 65 / 66), successful sensors and profiles (§15, TASK 67), breath swing / inflection-turn heuristic models with their formulas and coefficients (§16, TASKS 109–120)
│   ├── TASKS.txt                          # user's task list (TASK 1 … 62)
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
│   └── cindicators/                       #   ma.py atr.py adx.py stddev.py rsi.py stochastic.py obv.py (TASK 106) chaikin.py (V1-T145: CLV, A/D, CMF, Chaikin oscillator) _utils.py, snapshot.py (compute_indicators)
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
│   ├── strategies/                        #   strategies.py (CStrategies Strategy_1..3: 1 guard, 2 candle, 3 MQ4 (TASK 69), ProfitTrail),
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
│   │                                      #   breath.py (TASK 117 / V1-T134: breath_swing, bars / time left in the current SD(CP) breath; inputs ADX / DI since TASK 120; not wired)
│   │                                      #   inflection.py (TASK 118 / V1-T135: inflection_turn, P(price turn soon / just past), bars to turn; inputs ADX / DI since TASK 120; not wired)
│   │                                      #   chaikin_metrics.py (TASK 125 / V1-T146: oscillator-slope and CMF scores in [-1, 1], sign = side, |value| = strength; V1-T147: range / extreme / swing divergence vs price; not wired)
│   ├── tick_volume.py                     #   tick-volume metrics: RVOL, TodRVOL, CLV pressure, VPA, quote pressure (V1-T50..T52; read by the regime "activity" lens, V1-T56)
│   └── utils.py                           #   SanUtils (pure math)
├── tools/                                 # offline: replay.py (variant replay, --resample, --fetch, --regime-er), signal_eval.py, build_dataset.py, candle_prob_eval.py, oracle_eval.py,
│                                          #   tick_volume_eval.py, regime_eval.py
├── deploy/                                # ctrader-bot.service (systemd), healthcheck.py, requirements.docker.txt
├── Dockerfile, compose.yaml, .dockerignore   # container (V1-T43); compose maps data/logs, data/state
├── code_references/                       # read-only copies: mq4/code_base_v98.txt, cBot/*.cs (+ .csproj)
├── logs/                                  # runtime output (UTC, git-ignored): trade_<day>.log, trades_<day>.csv, tickvol_<day>.csv, regime_<day>.csv,
│                                          #   datasets/std_<day>.csv (+ .meta.json; TASK 41, on by default), ml/ (if --ml-capture), bars/<sym>_M1_<from>_<to>.csv (replay data; 60-day file 4_M1_2026-10-02_2026-12-03.csv, one-year file 4_M1_2025-12-03_2026-12-04.csv; D1 / W1 / MN files 4_D1_1989-05-27_2026-12-07.csv, 4_W1_…, 4_MN1_… from TASK 78; native multi-year 4_H4_2007-01-02_2026-12-09.csv, 4_H1_2011-07-06_2026-12-10.csv, 4_M15_2018-11-12_2026-12-10.csv from TASK 87), ctrader_*.png, report_*.md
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

- The live bot runs as `python main.py` from this root (no container in use), and writes to `logs/` here. It has run from here since 2026-11-30 22:43 (UTC-5); the user last restarted it on 2026-12-03 17:23 (UTC-5) with `python main.py --profile s10_guard`. Since tag `v0.2-s10-guard` (2026-12-07) `s10_guard` (renamed `guard` in TASK 69; the old name still works) is also the code default, so plain `python main.py` runs the same thing. Earlier logs are also copied into `logs/`. Check with `for p in $(pgrep -x python); do readlink /proc/$p/cwd; done`. Don't use `pgrep -f "python main.py"`: it also matches the shell running the check. The account is an FxPro **demo** account. It trades USDJPY M1 only.
- Python does not reload code, so edits take effect **only after the user restarts it**. Before saying which version is live, compare the process start time (`ps`, `/proc/<pid>`) with file modification times. Never restart or stop it yourself.
- The host sleeps and drops the connection several times a day. Look for "host sleep / stall detected" and "Reconnected — reseeding history" in the log before judging results. `systemd-inhibit --what=sleep:idle --why="cTrader bot" python main.py` keeps it awake.

## Project docs (read before changing behavior)

- `docs/design_v1.txt`: the **authoritative blueprint**. It covers:
  - the as-built architecture (§1; §1.0 and §1.2 point to this file)
  - the signal specs (§1.7, including the exact `peak_trough_sig_v2` and swing algorithms) and the strategies (§1.8)
  - the gaps (G1–G25) and the invariants (I1–I10)
  - the task specs `V1-T01..T148` (§9; V1-T148 Chaikin as trend confirmation (no lift once the CMF buy tilt is removed) and as money flow since entry on touch trades (below the price move alone; inside price terciles adds AUC ≈ 0.55–0.60 at 3–5 bars, small samples; the no-volume check shows it is the candle CLV the Logit / Bayes sensors already read, correlation 0.93–0.99); Chaikin line closed, nothing built; V1-T147 Chaikin divergence in `capp/physics/chaikin_metrics.py` (range / extreme / swing vs the A/D line, oscillator or CMF): the range reading scores below a price-only control, the strongest A/D divergences at new n-bar extremes reverse more often (hit 0.54–0.63 vs ≈ 0.50) but not further (≈ 0 ATR), swing divergence nothing; no edge after costs, not wired; V1-T146 follow-up (user): oscillator 3/10 vs 6/20 vs 10/30, slope vs level, CMF sign: AUC ≤ 0.538, the settings differ by ≤ 0.01, volume adds nothing, CMF > 0 says BUY on 55–85 % of bars; Williams A/D, %R and the Money Flow Index the same (≈ RSI / %K); V1-T146 TASK 125: Chaikin scores `capp/physics/chaikin_metrics.py` (oscillator slope → tanh(slope / RMS), CMF raw / scaled / centered) and `capp/signals/chaikin_sig.py` `ChaikinSig` (BUY / SELL on agreement above thresholds, CLOSE on agreement against, else NOTRADE): AUC 0.47–0.52 on M1–D1, |score| does not raise the hit rate, the two agree 51–52 % (chance); stand-alone loses on M1–M30 (0–1 of 24 settings positive), H4 / D1 positive early-years only; as an entry gate on touch no consistent help (inverted oscillator best on M15–H4, fails M5 / D1, stuck trades stay); built, not wired; V1-T145 Chaikin metrics `csys/cindicators/chaikin.py` (CLV, A/D line, CMF 21, Chaikin oscillator 3 / 10 normalised by EMA10 volume), filled in `IndData.cmf` / `chaikin_osc` each bar, not read by any signal; no forward skill alone (corr with the next 5 bars ≈ 0); V1-T144 TASK 124: two signal design structures recorded (inner signal + guard window UPPER / LOWER + cooling; trend huggers, individual signals for now), no code; V1-T143 TASK 123: touch entry + exit on BreathSwing / InflectionTurn readings (breath pivot / exhale end / 90 % of an exhale, turn just past p_recent >= .1–.3 or expected p_next5 >= .10–.15, at any P/L or in profit only), M5–D1: at any P/L loses on M5–H1 (same wall; M30 latest year the only positive), profit only ≈ touch and keeps the stuck trade (H1 2011–26 −9350); leads on D1 (90 % exhale exit +29931 vs +2146, since 2017 +1417) and H4 (turn expected in profit since 2017 +3344 vs −3618), near zigzag_split / V1-T142 since 2017; not built; V1-T142 zero gap (close touch 2.8 p = retention arm) with the guard window tuned: no stuck trades anywhere, best window ≈ one week of real time on M15–H4 (N ≈ 1 week / bar: M15 672, M30 336, H1 168, H4 42), beats touch on M15–D1 (M15 2018–26 +356 vs −4944, H1 2011–26 −2198 vs −9350, H4 since 2017 +1173 … +1501 vs −3618), not on M1 / M5 (−748 / +65 vs +646 / +684); candidate opt-in profile, not built; V1-T141 TASK 122: touch passes on wicks (high / low) but retention arms on closes (≈ 2.78 p), so a wick touch never closes the gap; a close touch at 2.8 p (zero gap) removes every stuck trade on M1–D1 but the 20-candle window fails many trades on M1–H1 (M1 −16925, H1 2011–26 −6385); any gap lets the stuck trade back; best gap per sample jumps, no timeframe curve; H4 / D1 close touch +12105 … +13486 / +27053 … +27837 but early-years heavy (since 2017 +181 … +1353 / +1245, still above touch); next lever: zero gap with the window N tuned per timeframe; not built; V1-T140 TASK 121: the V1-T139 confirmed-reversal close on touch plus a 0.5–2 day pause on entries and the side lock: cuts the V1-T139 loss 50–95 %, stuck trades stay out, ≈ break-even on M15 / H1 and the long samples (M15 2018–26 +6, H1 2011–26 −604 vs touch −4944 / −9350), but never beats touch on M1 / M5 (−532 / −665 vs +646 / +684); not built; V1-T139 TASK 120 follow-up a → b → c: a second confirmation after a local 1-ATR turn: ATR depth / touch / lower-high checks hardly help (precision 0.17–0.24), momentum crosses (RSI 50, EMA50, DI) lift it to 0.35–0.48 at ¾ recall, 4–5 bars late; as an entry hit ≈ 0.50; as a close on touch trades (any depth, or confirmed + loss >= 0.5–1.5 D1 ATR, ± side lock) it removes the stuck trades but frees time that fills with lower-edge entries: loses on M1–H1 (M1 −986 … −17241 vs touch +646), long samples −70 … −97 % of touch's loss but still negative; not built; V1-T138 TASK 120: BreathSwing / InflectionTurn take ADX, DI+, DI− in place of OBV (breaking signature; `InflectionTurnSig.update` too), refit, accuracy unchanged (ADX / DI duplicate SD / RSI / pullback); the user's insight holds: ≈ 5 in 6 local 1-ATR turns and 3 in 4 breath ends are pauses in the same leg, not reversals; pause vs reversal at a turn's confirmation walk-forward AUC 0.77–0.79 on M1–D1, worth a lot in hindsight (hit 0.65–0.79) but the model's trades hit ≈ 0.50; state reading: causal 2-ATR zigzag side right 69–70 % of bars, DI sign 64–69 %; formulas `docs/algo.txt` §16.8; not wired; V1-T137 rework of the turn model (side from zigzag / EMA 50–800 / RSI / %K, timing from InflectionTurn, target = +b ATR before −b ATR, break-even hit rate 0.5 + cost / 2B, walk-forward by year): out of sample the hit rate sits at the break-even on M15–H4, small leads only on H1 b4 (+396, 9 / 12 years) and D1 b1 (+1661, 70 trades); the decoupled entry / exit thresholds (`InflectionTurnSig(p_exit=…)`) shorten trades but lose more, H1 0.4 / 0.4 is positive 11 of 15 years on 5–10 trades a year; not built; V1-T136 `InflectionTurnSig` (`capp/signals/inflection_sig.py`, TASK 119): close against the turn, else trade the turn's side, no guard window: removes the years-long stuck trades (worst −200 … −650 on M1–H1) but loses −0.5 … −4.4 USD per trade on M1–M15 and the long samples (only M30 / H1 latest year and H1 2012–26 p 0.30 positive); an ATR close caps the worst trade but adds losses; not wired; V1-T135 InflectionTurn metric `capp/physics/inflection.py` `inflection_turn` (TASK 118): P(zz4 turn in the next 5 bars) AUC 0.63–0.66, P(turn just past) AUC 0.83–0.85, bars to the next turn ±20 bars (constant ±25), the BreathSwing inputs add nothing, trading the turn side loses after costs; not wired; V1-T134 BreathSwing metric `capp/physics/breath.py` `breath_swing` (TASK 117): bars / time left in the current SD(CP) breath from a survival prior + a log-linear adjustment (SD level, lead, pullback, SD slopes, SD of SD, RSI, %K, ATR, OBV); error 2.2–2.7 bars vs 4.0 for a constant on M1–D1, mostly by spotting breaths already ended, N (20…1000) hardly matters, SD slopes / SD of SD add ≈ 0 over the base set, OBV nothing; not wired; V1-T133 `TurnZoneSig` (`capp/signals/turn_zone.py`): self-tuning P(zz4 turn in the next 5 bars) from the breath clock, RSI and price extremity (decayed naive Bayes, half-life 10000 bars), AUC 0.62–0.64, zone ≈ 2 × the base rate; as an entry gate or a profit close on touch it gives no consistent gain on M1–H1 (path effects); built, not wired; V1-T132 naive Bayes P(trend continues vs turns over 10 bars | SD(CP), SD(OP), RSI, ATR, %K) (TASK 116): likelihood ratios 0.95–1.07, AUC ≈ 0.50 on M1–D1, no help for the direction of trade or as an entry filter; not built; V1-T131 price turns vs breath ends (TASK 115): the SD peak comes ≈ 1 bar after a zz4 turn and the trough ≈ 2 before (IQR ±4 bars, every timeframe, not calculable from SD); a causal turn-probability model (breath clock + RSI / %K / ATR + price extremity) gives ≈ 2 × the base rate in its top 10 % (next 5 bars AUC 0.63–0.67), the breath clock alone almost nothing; not built; V1-T130 breath-length heuristic (TASK 114): bars left ≈ 8 × (tercile factors of SD/ATR, SD rate, |RSI − 50|, |%K − 50|, ATR / median)^α, fit on M15, holds on M1–D1 as a short / long ranking (5–6 vs 9–12 bars left, rho 0.24–0.40) but only ±3–5 bars as a count; not wired; V1-T129 RSI / ATR / %K through breaths and zz4 legs (TASK 113): inhale = directional push (RSI ≈ 63 / 38, %K peaks early), exhale = return to ≈ 50, zz4 turns at RSI ≈ 33 / 67, %K ≈ 15–20 / 85; table `docs/breath_indicators.csv`; V1-T128 run lengths vs SD(CP) / SD(OP) slopes, their difference and the SD of SD (TASK 112): in hindsight deep slow breaths run 3–4 × as long as shallow steep gasps on every timeframe; live only the SD level / SD of SD carry a little (rho ≤ 0.44), nothing at a zz4 turn tells the leg length; V1-T127 touch + a bottom-side breath exit (close a losing trade at 90 % of the estimated breath, TASK 111): once per trade or every breath, loses on M1–H1, same wall as V1-T118; V1-T126 breath length from its rate, 10 % entry / exit with a reverse leg, MQ4 scatter-plot trend side with flat / ATR / ER filters (TASK 110): the rate does not estimate an inhale's length (error = constant guess), loses on M1–M15, ≈ break-even M30 / H1, H4 / D1 small and unstable; V1-T125 breath length (SD(CP) swings ≈ 13 bars on every timeframe, ≈ 3–4 per zz4 leg) and where turns / trades fall in a breath (TASK 109): optimum turns sit at the SD climax (late inhale / start of exhale), %K turns 1–2 bars before price, no Fibonacci clustering, the ratio does not persist from turn to turn, bot entries ignore the breath and come 0.6–0.9 of a zz4 leg late; reference values `docs/breath_readings.csv`; V1-T124 breathing and RSI / %K / OBV / DI at entry and after (TASK 108): bot entries are momentum entries after the zz4 turns (exhaustion, SD expanding), stuck and winning trades look alike at entry and part within 2–5 bars (momentum lost, SD contracts); as a flag precision ≈ 0.3–0.37; follow-ups: %K + SD(CP) expansion finds turns 2–3 × more often than chance but has no edge after costs, and cutting long-turnaround losers then trading the trend (opposite / IMA240, 4–48 h) loses on M1–H1; V1-T123 review of the TASK 107 trade points for M1–H1, agreed and recorded in "Direction of effort"; stuck-trade alert parked; V1-T122 RSI (21, weighted price), Stochastic 5/3/3 and OBV (tick volume) built in `csys/cindicators/` and filled in `IndData.rsi` / `stoch_k` / `stoch_d` / `obv` each bar (TASK 106), not read by any signal yet; V1-T121 guard + cut after 4–5 bars in a loss on M15–H1 (TASK 105): loses in every cell, same pattern as V1-T118; V1-T120 gestation window + a never-expiring BOTTOM watch (loss >= k × entry ATR, k 0.1–10) on touch / zigzag_logit: removes the stuck trades but loses on M1–H1 (only M30 k 10 positive), a loss close pays only deep and rare; V1-T119 CR with a fixed take profit +0.30 / stop −1.00 USD after costs (TASK 104): loses on every timeframe, the stop sits 0.17 p from entry and the bracket needs > 77 % winners; a Kaufman ER clean-trend filter neither lifts the bracket's win rate (42–60 % vs 86 % needed) nor works as an entry gate on touch / zigzag_logit (it only changes which trade gets stuck); V1-T118 time-only bottom window for stuck trades (TASK 103, N M1 16 … H1 1 bars): loses at every N on M1–H1 (5–20 × more trades, each loses the cost; swap now modelled), a depth + time release (0.5–1.5 D1 ATR held 2–8 h) also loses on M1 / M5, so there holding losers until they recover (plus manual judgement) stays best; V1-T117 TASK 102 approach (M1–H1 touch / zigzag_logit / touch_logit, H4 / D1 zigzag_split / candle_split) and what limits the noisy frames: a few long-held trades fill 70–93 % of the year, costs take 30–40 % of the gross on M1 / M5; V1-T116 profile comparison M1–D1, latest year vs the zz4 optimum: zigzag_logit best on M1 / M5, split profiles H4 / D1 only, bots capture 1–5 % of the optimum below H4; V1-T115 CR1 entry + ATR split vs zigzag_split on H4 / D1 (TASK 101): zigzag_split leads H4 (+15136, 2017–26 +3114), candle + retention + split ties it on D1, CR1 gains are early years only; opt-in profile `candle_split` (no guard window); `candle_split`, `zigzag_split` and `touch_logit_split` take the split depth from the timeframe (H4 3 / D1 1 ATR, `split_atr=-1`); touch_logit_split ≈ candle_split on H4 / D1 (touch passes almost every trade; H4 +14168, D1 +34879); V1-T114 split depth by timeframe (TASK 100): fitted M5 8, M15 7, M30 5, H1 5 ATR with a 5-bar delay, H4 3, D1 1 with none; profitable M30 / H4 / D1, ≈ break-even M15 / H1, M5 loses; follow-ups: 8-bar delay best (M30 6 ATR +3423 2018–26, H1 9 ATR +1392 2011–26), deeper / slower stops cutting and the stuck trade returns, M15 ≈ break-even, M5 ≈ 0; best cut ≈ 1–2 daily ranges (D1 ATR) on every timeframe (ATR ∝ TF^0.55–0.6), and a cut at c × D1 ATR matches or beats the per-TF table on M15 / H1 / H4 / D1 (M15 2018–26 +1806, H1 +1888) but the delay stays per timeframe; M5 no cut helps; no profile yet; V1-T113 TASK 99: cost recovery + 6–10 bar cooling still loses on M5–H1; split cut past 3–5 ATR with a 1–5 bar delay (`split_confirm`, opt-in, default 1) brings M15–H1 near break-even and gives the best H4 (3 ATR, +15136); V1-T112 cost-recovery window (TASK 98): close a trade that has not recovered its 1.41 p cost within 1–3 bars, then retention + breakeven floor; D1 +39092 / H4 +14589 in total but almost all before 2008 / 2017 (later ≈ +200), so `zigzag_split` is the H4 / D1 pick; M1–H1 lose heavily; closing only after cost is covered brings back stuck trades; not built; V1-T111 why M15–H1 lose (TASK 97 query): one stuck trade per sample that passed touch but never armed retention, closed trades win on every timeframe; V1-T110 configurable timeframe (TASK 97): `--timeframe` / `CTRADER_TIMEFRAME` M1..D1, chunked history seed for M5+, default M1; V1-T109 zigzag OR touch / logit (TASK 96 part 2): opt-in profiles `touch_zigzag` (= guard, drop) and `zigzag_logit` (best on M1 / M5), not live; V1-T108 zigzag guard window + split exit wired into Strategy_1 (TASK 96): opt-in profiles `zigzag`, `zigzag_split` (H4 / D1), not live; V1-T107 `ZigZagSensor` / `OracleTrendSensor` in `capp/sensors` (TASK 95), primed from `EntryContext.history`: OR with touch changes nothing, alone a D1 / H4 lead, not wired; V1-T106 `zig_zag_sig` (`capp/signals/zig_zag.py` `ZigZagSig`) and oracle / zigzag trend filters in the guard window (TASK 94): replay leads M5 / H4 / D1, not wired; V1-T105 causal oracle trend signal `capp/signals/oracle_trend.py` `OracleTrendSig` (TASK 93): forward oracle programme = causal zigzag k × ATR, alone it loses the cost on M1–M15, not wired; V1-T104 hindsight profit ceilings (TASK 92): `oracle_max_profit` / `zigzag_profit` in `capp/physics/metrics.py`, `tools/oracle_eval.py` → `docs/oracle_readings.csv`, a bot efficiency scale, not wired into replay; V1-T103 H4 / D1 split exit with swap (TASK 91): swap costs it 2–5 %, hits the holding base hard, not built; V1-T102 peak_trough cut past a 0.5–2 ATR loss ± cooling (TASK 90): replay only, M5–H1 lose, H4 / D1 steadier, not built; V1-T101 retention in profit + peak_trough cut in a loss, cooling on M5–H1 (TASK 89): replay only, best exit on H4 / D1, M5–H1 lose, not built; V1-T100 D1-ATR deep cut for M15 / H1 / H4 (TASK 88): replay only, disaster brake but not rare and no edge on M15 / H1, not built; V1-T99 ATR pruner tuned per timeframe on multi-year M15 / H1 / H4 (TASK 87): replay only, H4 1-ATR pruner passes walk-forward, H1 / M15 stuck for years, not built; V1-T98 ATR-aware pruner for H4+ (TASK 86): replay only, D1 / W1 lead, off intraday, not built; V1-T97 why the pruner works on D1 only, early stuck-trade bet (TASK 85): analysis only, not built; V1-T96 bottom exhale pruner (TASK 83): replay only, loses on M5–H4, D1 lead, not built; V1-T95 early-catch rule on D1, 37 years (TASK 82): fails out of sample, not built; V1-T94 guard window UP / DOWN and stuck-trade breathing (TASK 80): analysis only, stuck trades fail at entry on an exhale, early-catch rule a lead; V1-T93 wrong-side failure sensor (TASK 79): replay only, loses on M1–M30, H4 lead only, not built; V1-T92 StdDev cycle as entry timing (TASK 78): replay only, cycle has no direction; part 4 breathing on H1–MN (D1 / W1 / MN bars in `logs/bars/`): no consistent recent gain; not built; V1-T91 ScatterPlot metric `scatter_plot` (TASK 77): slope / intercept / r² of any series over start / length, not wired; V1-T90 climax close vs profit retention (TASK 76): replay only, not better; V1-T89 StdDev at accurate trade points (TASK 75): std climax at turning points on every TF; V1-T88 StdDev lookback in time vs bars (TASK 74): replay only, keep 21; V1-T87 M1 vs M5+: exits in pips vs ATR-scaled (TASK 73, E4): replay only, keep pips; V1-T86 narrow StdDev as an entry block (TASK 72): replay only, no gain; V1-T85 StdDev CP / OP ratio as a sensor input (TASK 71): replay only, no gain, not built; V1-T84 code cleanup (TASK 69): legacy strategies and the structure / peaks modes removed, strategies renumbered 1 guard / 2 candle / 3 mq4, profiles renamed without the strategy prefix, old names still resolve; V1-T77..T83 architecture refactor roadmap, planned (TASK 68, `docs/task68_architecture_review.md`; gaps G26–G29); V1-T76 sensor parameters per timeframe, planned (TASK 65 / 66; notes only); V1-T75 logit pass in the touch window, w = min(1, 30 / TF minutes), opt-in profile `touch_logit`; V1-T74 profit / loss sensors (`ProfitRetentionSensor`, `LossDeepeningSensor`), Strategy_1 retention exit rewired onto them, opt-in profile `loss`; V1-T73 candle probability registry `capp/physics/candle_prob.py` + sensor layer `capp/sensors/` (Strategy_1 guard rewired, results unchanged); V1-T72 touch-bayes pass, opt-in profile `touch_bayes`; V1-T71 candle-body Bayesian metric `capp/physics/candle_bayes.py` (TASK 59) + time decay (TASK 60); V1-T70 Strategy_1 touch guard (loss sensor k · ATR within N candles), opt-in profile `touch`; V1-T69 loss-deepening exit `close_on_loss_percentage_sig` + `LossTracker` (TASK 52), wrapped as `LossDeepeningSensor` (V1-T74); V1-T68 `SlopeRetention` (MQ4 SlopeSingle) in `T_SIG.slope_analyzer_sig`, logged only; V1-T67 `KineticThermostat` (kinetic signal with decay hold), class only; V1-T66 slope thermostat (MQ4 tradeSlopeSIG v8) in `T_SIG.trade_slope_sig`, logged only; V1-T65 dataset builder `capp/dataset/` (swing-labelled rows → `logs/datasets/`, live capture on by default); V1-T64 IMA 5/14/30 slope-angle columns logged in the regime / ML CSVs; V1-T63 entry MA gate built as opt-in profile `guard_fm` (ima5 > ima14 for BUY); V1-T62 silent order rejections fixed; V1-T61 Strategy_1 profit guard is built as profiles `guard*`, `guard` is the default profile since 2026-12-07 (tag `v0.2-s10-guard`); V1-T60 closeOnProfitPercentageSIG is built in the signal layer, used by Strategy_1; V1-T59 PACF metric is built, not wired; V1-T58 MQ4 metrics/math import is built, not wired; V1-T57 strategy profiles are built (default was `candle` until 2026-12-07); V1-T54 market regime panel is built and logged, gate off; V1-T55 market firewall is built, default off; V1-T56 tick-volume "activity" lens + firewall volume stage is built, volume stage off by default) with a status board (§10)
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

**Names (TASK 69, 2026-12-08).** Strategies are numbered 1 guard (was 10), 2 candle (was 8), 3 MQ4 baseline (was 6); Strategy_1–5, 7 and 9 and the `structure` / `peaks` signal modes were removed. Profiles dropped the strategy prefix: `s10_<x>` → `<x>` (`s10_guard` → `guard`, `s10_touch_logit` → `touch_logit`), `s8_<x>` → `<x>` (`s8_candle` → `candle`, `s8_swing` → `swing`), `s6` → `mq4`. The old names and numbers still work (`PROFILE_ALIASES` with a ⚠️ note; `strategy_number`), so `--profile s10_guard` and `CTRADER_PROFILE=s10_guard` keep running the same thing. Older docs, task entries and replay tables use the old names. Profile fields and strategy internals lost their `s8_` / `s10_` prefixes too (`s10_touch_k` → `touch_k`, `s8_min_score` → `entry_min_score`, `s10_snapshot` → `guard_snapshot`; full table in `docs/design_v1.txt` V1-T84), and `strategy_state.json` is written under the key `guard` (`s10` is still read).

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
  - `Total Trade Profits: … Active Strategy: 8`
  - `Signals [USDJPY] Strategy_2 (active): … | Peak/Trough: … | Peak/Trough alt: …`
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
python main.py --pt-mode swing          # override: Strategy_2 signal: candle (default) | swing | structure | peaks  (env CTRADER_PT_MODE)
python main.py --profit-trail           # ATR ProfitTrail over Strategy_2 (default off; env CTRADER_PROFIT_TRAIL=1)
python main.py --firewall regime        # V1-T55/T56 market firewall: off (default) or any '+' subset of spread | regime | volume
                                        #   (env CTRADER_FIREWALL); --firewall-policy fw_dead_or_whipsaw | fw_whipsaw | fw_dead | fw_trend | fw_trend_alive;
                                        #   --firewall-volume-policy fw_quiet

# Offline replay (no orders; reads local bar CSVs)
python tools/replay.py logs/bars/4_M1_2026-10-05_2026-10-21.csv                          # M1, all variants (~2 min)
python tools/replay.py logs/bars/4_M1_*.csv --resample 5 --warm 600                       # M5 built from M1 (M15: --resample 15 --warm 520)
python tools/replay.py logs/bars/*.csv --window 2026-10-20T01:00 2026-10-20T05:30         # mark-to-market detail for a window
python tools/replay.py --fetch --symbol 4 --days 60                                       # read-only M1 download; connects with the live token, so ask first
python tools/build_dataset.py logs/bars/4_M1_2026-10-02_2026-12-03.csv [--resample 5] [--no-signals]   # offline dataset (V1-T65) → logs/datasets/offline/
python tools/signal_eval.py ...                                                            # forward-return evaluation of logged signals (V1-T37)
python tools/candle_prob_eval.py logs/bars/4_M1_*.csv [--resample 5] [--horizons 1 5 20]   # rank candle P(buy) methods by AUC + µs/candle (V1-T73)
python tools/oracle_eval.py                                                               # hindsight profit ceilings M1–D1 → docs/oracle_readings.csv (V1-T104); efficiency = replay net / zz4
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
  - `ctraderapp.py` `CTraderApp` is the orchestrator (~1100 lines). Defaults: `pt_mode="candle"`, `profit_trail=False`.
  - `signals/`: `signals.py` `SanSignals.init_sig` builds a `T_SIG` (kinetic MQ4/v1/v2, slope distribution, peak/trough). `body_vote.py` is `peak_trough_sig_v2`. `swing.py` is `SwingStructure`. `stats.py` has `slope_val`, `slope_distribution`, `compute_stencil_kinematics`, `mql_at`. `SanSignals.close_on_profit_percentage_sig` (V1-T60, MQ4 `closeOnProfitPercentageSIG`) is a stateless profit-retention exit in pips; the caller passes current and peak profit; not wired yet.
  - `strategies/strategies.py`: `CStrategies.evaluate` with Strategy_1..3 (TASK 69: 1 guard, 2 candle, 3 MQ4; old numbers 10 / 8 / 6 still map), plus `ProfitTrail`. Strategy_1 (V1-T61, TASK 36) opens like Strategy_2 and exits by profit only: `close_on_profit_percentage_sig` alone until the peak passes `guard_pips`, then also the peak_trough CLOSE / opposite; no loss close. Opt-in touch guard (V1-T70, profile `touch`): a loss sensor that closes the trade (`touch_fail`) if no closed candle's high / low reached `touch_k` × ATR pips its way within `touch_n` candles; `touch_bayes` (V1-T72) also passes the trade when the candle-body posterior reaches 0.7. It keeps per-symbol entry / peak state and gets the fill price through `evaluate(entry_price=…)` (`CTraderApp._entry_price`). The strategy does no I/O: `CTraderApp` saves `guard_snapshot()` to `strategy_state.json` after live cycles, loads it at startup, and on every history seed folds the missed bars into the peak (`guard_observe`). A state that sees a flat book is stashed, so the pre-reconcile seed cycle can't erase it.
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
- **Judging strategies:** use `tools/replay.py` over many days with costs (0.3 pip spread + 0.70 USD per round turn ≈ 1.4 pips on 10k USDJPY), not one day of live P&L. Report gross pips, trade count and net USD.
- Style: `from __future__ import annotations`, dataclasses and type hints, snake_case with camelCase aliases kept for MQ4 parity (`fastSlowSIG`, `slopeVal`). Logs use ✅/❌/⚠️ prefixes. Document any intentional deviation from MQ4/cBot in the module docstring.
