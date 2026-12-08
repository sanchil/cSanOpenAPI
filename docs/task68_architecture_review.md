# TASK 68: Architecture review (2026-12-08)

Review only: nothing in the code changes here. The findings become planned tasks
V1-T77 … V1-T83 in `docs/design_v1.txt` §9.

## 1. The user's criteria

1. Don't repeat calculations.
2. Don't keep duplicate functionality: shared logic becomes one function unit.
3. Keep concerns separate. `csys` (system) changes rarely and never knows `capp`.
4. `capp` uses `csys`, never the other way round.
5. Keep the math and metric layers clean.
6. Test ideas in a few layers only: math, metrics, physics, signals, strategies.
7. Idea: one class file per signal, because signals hold state.
8. Give object and class state a proper persistence structure for restarts.

## 2. Findings (code as of v0.6-touch-logit, measured / grepped 2026-12-08)

### 2.1 Layers (criteria 3, 4)

- **Good: `csys` never imports `capp`** (grep finds none).
- Inside `capp` the imports mostly point downward. Smells:
  - `sensors/sensors.py` imports `signals/signals.py` for the exit rules. `close_on_profit_percentage_sig`, `close_on_loss_percentage_sig` and `LossTracker` live inside `SanSignals`, but they are metric rules, not signals.
  - `strategies/strategies.py` takes `atr_pips_of` from `strategies/firewall.py`, a helper in the wrong home.
  - `dataset/writer.py` imports `tradelog/agent.py` (file rotation helpers).
  - The candle-p heuristic (`candle_pressure`) lives in `physics/candle_bayes.py`. `physics/candle_prob.py`, the registry, imports it from there.
- **Main coupling: `T_SIG` lives in `csys/ctrader_api/ctypes.py`, with 76 fields.** Every new signal adds a field there. So each idea touches `csys`, which breaks criteria 3 and 6.

### 2.2 Repeated calculations (criterion 1)

| # | where | cost / effect |
|---|---|---|
| R1 | `csys/cindicators/snapshot.compute_indicators` recomputes 8 MAs (SMMA), ATR, ADX/DI and StdDev on close and on open over all 2000 bars, every bar | **6.1 ms per bar, about 88 % of a bar's signal cost**. This is why a one-year M1 replay takes about 40 min. |
| R2 | `SanSignals.init_sig` computes every signal family every bar, whether or not the profile uses it: kinetic MQ4 / v1 / v2 (+ confirm slopes), thermostat, retention, slope distribution, candle vote, peak_trough + alt mode, 10 regime lenses, 7 fsigs | 0.8 ms per bar; mostly logging value |
| R3 | ATR in pips recomputed per consumer: `firewall.atr_pips_of`, `dataset/columns._atr_pips`, inline in `init_sig` | small, but these can drift apart |
| R4 | pip size resolved per consumer: `stats.resolve_pip`, `dataset/columns.pip_of`, inline `resolve_pip(pip, point)` calls | small |
| R5 | `regime.TrendLens` re-runs EMA15 with `lfilter` over the tail every bar; `ActivityLens` recomputes its bar metrics over 300 bars every bar | O(300) per bar where O(1) would do |

Timing (2000-bar `IndData`, 20 runs, genai env): `compute_indicators` 6.1 ms/bar, `init_sig` 0.8 ms/bar.

### 2.3 Duplicate functionality (criterion 2)

| function | copies |
|---|---|
| MA / close slope in pips | `signals/stats.slope_val`, `signals/regime._slope_pips`, `SlopeThermostat._slope`, `CStrategies._close_slope`, `stats.ma_slope_angles` |
| CLV / candle pressure | `tick_volume.clv_share`, `physics/candle_prob._clv`, `physics/candle_bayes.candle_pressure` |
| EMA | `csys/cindicators/ma.ma`, `tick_volume.ema`, the `lfilter` in `TrendLens` |
| execution policy | `OrderExecutor.handle_signal` (live) vs `tools/replay._execute` |
| per-bar pipeline | `CTraderApp._finish_signal_cycle` vs the `tools/replay.replay` loop (ProfitTrail handling included) |
| guard composition | code in `CStrategies._s10_make_guard`, so every replay harness (`logs/scratch/t63.py`, `t66.py`, `t67.py`) subclasses `CStrategies` to inject sensors |

### 2.4 Separation of concerns (criteria 3, 5)

- **`SanSignals` (1147 lines):** parameters for every family, per-symbol state dicts (`_swing`, `_kin_v1_flat`, `_kin_v2_flip_run`, `_tod`), the exit rules, the regime tracker and TodRVOL.
- **`CStrategies` (1154 lines):**
  - Strategy_1..10 and the S10 per-position state machine
  - the sensor factory and the persistence hooks (`s10_snapshot` / `s10_load` / `s10_observe`)
  - the regime gate, the MA gate and the firewall hand-off
  - ProfitTrail
- **`CTraderApp` (1328 lines):**
  - network I/O and PnL
  - the state file (`strategy_state.json`)
  - the TodRVOL 7-day seed and tick pressure
  - the logging calls
- **Legacy weight:**
  - Strategy_1–5, `micro_wave_proxy` and the structure / peaks modes are still in the main path.
  - `physics/metrics.py` (1484 lines) is mostly unwired MQ4 ports.

### 2.5 Persistence (criterion 8)

- **Saved today: only Strategy_10's per-position state** (peak, entry, sensors) in `strategy_state.json`.
  - The write is atomic (tmp + `os.replace`).
  - Restored states are stashed and adopted by a heuristic: same side and fill price within 0.1 pip.
  - Bars missed while stopped are folded in by `s10_observe`.
- **Rebuilt by the 2000-bar history seed** (deterministic, self-healing): swing structure, thermostats, kinetic flags, regime.
- **Lost on restart:** ProfitTrail's best price and the Strategy_6 HSig sticky state (`_HSigState`). Both are position-bound.
- **Fetched separately:** TodRVOL needs 7 days, more than the seed holds, so `CTraderApp._seed_tod_history` fetches them at startup.
- **Unused key:** `OrderExecutor` already parses the cTrader `position_id`, but the state matching ignores it.

## 3. Target architecture

### 3.1 Layers (a layer may import only layers below it)

| layer | package | contents | idea work? |
|---|---|---|---|
| L0 | `csys` | API client, execution, config, indicator math, core types | rare, additive only |
| L1 | `capp/math` | pure numeric code on arrays: linreg, acf / pacf, det, ema / sma helpers | yes |
| L2 | `capp/metrics` | pure market metrics in pips, the single home for: pip, ATR pips, MA slope, efficiency ratio, CLV / candle p, tick-volume metrics, exit rules (`profit_retention`, `loss_deepening`, `LossTracker`) | yes |
| L3 | `capp/signals`, `capp/sensors` | stateful objects. Signals are market-bound, one per symbol. Sensors are trade-bound, one per position. | yes |
| L4 | `capp/strategies` | Strategy_N as small classes, profiles as data (including window / sensor specs), firewall | yes |
| L5 | `capp/engine` | `BarContext`, `BarPipeline`, `Broker` interface, `StateStore`; no network | rare |
| L6 | edges | `CTraderApp` (live broker + I/O), `tools/replay.py` (SimBroker), `tradelog`, `dataset` (observers) | rare |

`capp/physics` splits into L1 (`math.py`) and L2 (metrics, candle models). Unused MQ4 ports move to `capp/legacy/`.

### 3.2 BarContext (fixes R2–R5)

Built once per closed bar per symbol and passed to signals, sensors, strategies, the firewall and the loggers. It holds:
- the pip size
- the closed candle (O, H, L, C, V, time)
- ATR in pips
- the closed-bar indicator values
- a per-bar memo: `ctx.slope(series, span)`, `ctx.ema(period)`, `ctx.efficiency(n)` …, computed on first use

Everything recomputed today by several consumers moves behind it.

### 3.3 Incremental indicators (fixes R1)

Add an `IndicatorState` in `csys/cindicators` with an O(1) update per bar for SMMA / EMA / SMA, ATR (SMA of TR), ADX / DI (Wilder) and StdDev(21, EMA centre; O(21)). The batch functions stay and serve as the parity reference:
- every value equal to 1e-9 over the one-year file
- reseeds still run in batch

This is the one justified `csys` change, and it is additive. Since indicators are 88 % of the per-bar cost, replays should run several times faster.

### 3.4 One class per signal (criterion 7): recommended

Signals hold state, so give them the same contract the sensors already have:

```python
class Signal(ABC):              # capp/signals/base.py
    name: str                   # registry key
    needs: tuple                # inputs it reads (e.g. "ima14", "atr", "tick_volume")
    def params(self) -> dict    # constructor parameters (for the state hash and logs)
    def update(self, ctx: BarContext) -> SignalReading   # (sig, value, data), once per closed bar
    def reset(self) -> None
    def to_dict(self) -> dict ; def load(self, d: dict) -> None
    last_time: datetime | None  # last bar folded in (persistence)
```

- One file per stateful signal: `candle_vote.py` (peak_trough_sig_v2), `swing.py`, `kinetic_mq4.py`, `kinetic_v1.py`, `kinetic_v2.py`, `slope_thermostat.py`, `slope_retention.py`, `slope_distribution.py`, and `regime/` (one lens per file plus `consensus.py`).
- Tiny stateless signals (the fsigs) share one file, to avoid micro-files.
- One instance per symbol, which replaces the `Dict[sid, …]` state inside `SanSignals`.
- `register_signal` fills a `SIGNALS` registry, like `SENSORS` and `CANDLE_PROBS`.
- **`SignalSet`** builds only the signals a profile needs plus the configured logging set (fixes R2).
- `SanSignals.init_sig` stays during the migration as a facade that fills `T_SIG`. New signals write to a capp-owned `t.ext: Dict[str, SignalReading]` instead of new `T_SIG` fields. After that, `T_SIG` in `csys` is frozen.

What it buys:
- a new idea is one new file plus a registry entry
- state, parameters and persistence sit next to the logic
- replay harnesses pick signals by name

### 3.5 Strategies and profiles

- `Strategy10` becomes its own class owning its per-position state.
- `CStrategies` becomes a thin dispatcher.
- Profiles describe windows and sensors as data, for example:
  `guard = {"n": 20, "sensor": {"any": [{"touch": {"k": 0.1}}, {"logit": {"w": "auto"}}]}}`, built by `sensor_from_spec`.
- Harnesses then only add profile entries, with no subclassing.

### 3.6 One engine for live and replay

- `BarPipeline.step(ctx)` runs, in order:
  1. signals
  2. strategy
  3. firewall (entries)
  4. `close_when`
  5. ProfitTrail
  6. `Broker.handle(sig)`
- `OrderExecutor` (live) and `SimBroker` (replay: open-price fills, costs, MFE / MAE) both implement `Broker`.
- `CTraderApp` and `tools/replay.py` then only feed bars and quotes. The pipeline can no longer differ between live and replay.

### 3.7 Persistence: StateStore (criterion 8)

- **Contract.** Each stateful component implements `Stateful`:
  - `state_key`
  - `STATE_VERSION`
  - `to_dict()` and `load(d)`
  - `last_time`
- **File.** One `state.json` next to the token store:
  `{schema, saved_at, git_tag, profile, profile_hash, symbols: {sid: {key: {v, last_time, data}}}}`.
  - Writes are atomic: tmp, fsync, `os.replace`.
  - It is written only after a live cycle that changed something, and one `.bak` is kept.
  - `StateStore` lives in `capp/engine/state.py`; `CTraderApp` only gives it the path.
- **Position-bound state must persist:** Strategy_10 and its sensors, ProfitTrail, Strategy_6 HSig, and the journal's open trade.
  - It is keyed by the cTrader `position_id` (already parsed by `OrderExecutor`). This replaces the side / fill-price heuristic.
  - It is adopted only by the same position id.
  - Bars missed while stopped are folded in through `observe()`, as `s10_observe` does today.
- **Market-bound state is rebuilt by default** from the history seed, which is deterministic and heals itself. It is persisted only when its memory is longer than the seed: TodRVOL (7 days) would save, load and fold forward from `last_time`, removing the separate fetch.
- **Safety.** A version or `profile_hash` mismatch discards that component's state with a ⚠️ log line. A legacy `strategy_state.json` is read once and migrated.

## 4. Roadmap (PLANNED; behaviour-preserving, one step at a time)

| task | content | verification |
|---|---|---|
| V1-T77 | `BarContext` + metrics consolidation: one home each for pip, ATR pips, slope, EMA, CLV and the exit rules (re-exports kept) | s10_guard / s10_touch_logit replays give identical numbers |
| V1-T78 | Incremental indicators (`IndicatorState`) | parity with batch to 1e-9 on the one-year file; replay results identical; timing |
| V1-T79 | Engine: `BarPipeline` + `Broker` (`OrderExecutor`, `SimBroker`) | CLAUDE.md acceptance totals; dry-run startup unchanged |
| V1-T80 | `StateStore` + `position_id` keying (S10 and ProfitTrail first, then S6 HSig, TodRVOL) | dry-run restart test; synthetic stash / adopt test; legacy file migration |
| V1-T81 | `Signal` contract + `SignalSet`; migrate one signal at a time (candle vote first); `init_sig` facade kept; `T_SIG` frozen | per-signal outputs identical on the one-year replay |
| V1-T82 | Profiles as data for windows and sensors (`sensor_from_spec`) | harnesses t63 / t66 / t67 reproduce without subclassing |
| V1-T83 | Legacy quarantine (`capp/legacy/`: Strategy_1–5, unused MQ4 metrics) | only on the user's decision; nothing deleted |

Rules:
- Each step lands only when the replay numbers are identical.
- The live bot changes only when the user restarts it.
- Idea work can continue in parallel in L1–L4.
