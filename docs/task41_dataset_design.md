# TASK 41 — Dataset builder module: evaluation and proposed design

Date: 2026-12-03. Status: **design for review, nothing written yet** (TASK 41: "evaluate and share findings before pulling the trigger").

## 1. What is asked

- **Output:** CSV datasets of feature columns plus a `y` column, rotated per period (default one day), with an easy on/off switch.
- **Configuration:** a config object chooses the columns. `IndData` holds everything derived columns are computed from.
- **Standard columns:** `time, o, h, l, c, v, spread, ima5, ima14, ima30, ima60, ima120, slopeFast, slopeMedium, slopeSlow, angleFast, angleMedium, angleSlow, y`.
- **Suggested architecture:** a common `DataSetGenerator` (writes and rotates files) plus one `DataSetBuilder` per kind of feature vector. Builders reuse library functions (slopes, angles) and may add their own.

## 2. What already exists

| Piece | Where | Reusable? |
|---|---|---|
| Rotating CSV writer with header-change safety (new header → `<name>_<n>.csv`) | `capp/tradelog/ml.py` `MLRecorder` (V1-T35) | Yes, but it rotates by **wall-clock time**. A dataset must rotate by **bar time**, or an offline build of 60 days would land in today's file. |
| Period helpers (`day` / `hour` / seconds) | `capp/tradelog/agent.py` `period_start`, `period_label` | Yes |
| Slopes and ATR-normalised angles of IMA 5/14/30 | `capp/signals/stats.py` `ma_slope_angles` (V1-T64) | Yes; it already gives slopeFast/Medium/Slow and angleFast/Medium/Slow |
| ATR in pips, pip size, `mql_at` / shift handling | `firewall.atr_pips_of`, `stats.resolve_pip`, `stats.mql_at` | Yes |
| `IndData`: OHLCV, time, ima5…ima500, atr, adx, `spread_pips` (live only), `quote_bar` (live only) | `csys/ctrader_api/ctypes.py` | Source of every column |
| Offline bar stream with the live indicator code | `tools/replay.py` (`load_bars`, `_make_ind`, `compute_indicators`, `resample`) | Yes: an offline build can feed the same builder bar by bar |
| `--ml-capture` (dumps every T_SIG / indicator field, no labels) | `TradeLogAgent` → `MLRecorder` | Keep for now; TASK 41 is the curated, labelled successor |

## 3. Findings

1. **`y` is the hard part.** It needs bars *after* the row's bar, which aren't known when the row is written live. Options:
   - **(a) Delayed labelling (recommended):** the builder keeps each new row in a small pending buffer and writes it, with `y`, once its horizon of H bars has closed. The same code works live and offline. A restart or a long disconnect loses at most the H pending rows, and those can be marked rather than mislabelled.
   - (b) Write features only and label later with a separate tool. Simpler live, but every dataset then needs a second pass.
   - (c) Offline only. Fast and complete, but no live-only columns (spread, quote counts).
2. **Which `y` is undecided, and it decides what a model can learn.** Candidates, all in pips (user rule) and computed from bars after the row:
   - `y_ret`: the forward move over H bars (regression). Simple, but noisy.
   - **Triple-barrier label (recommended as `y`):** +1 if price reaches +k·ATR before −k·ATR within H bars, −1 for the reverse, 0 if neither. It is the standard label for "would a trade here have worked", it scales with volatility, and it doesn't depend on any exit rule.
   - Swing / ZigZag label: is this bar a hindsight turning point (N-pip threshold)? It needs an open-ended look-ahead, so it is offline only. It is closest to "pinning optimal trades on the chart" (TASK 40).
   - Trade-outcome labels (for entry quality / exit-now-vs-hold) need a strategy and position context: a later, separate builder.

   Writing `y` plus `y_ret` and the MFE / MAE over the horizon costs nothing and keeps the choice open.
3. **Live and offline must produce identical rows.** If the live capture and the offline build compute columns differently, a model trained on one won't match the other. So one builder, one column registry, two drivers: the live per-bar cycle, and an offline tool over bar CSVs that uses the same `IndData` path as `replay.py`.
4. **No look-ahead in features.** Every feature is read at shift 1 (the closed bar), as signals do. `y` only uses bars after it. A row's `time` is the closed bar's time.
5. **Spread exists only live.** `IndData.spread_pips` comes from the quote stream; bar CSVs have no spread. Offline rows would have `spread` = NaN unless a constant (e.g. 0.3 p) is assumed. A model trained offline shouldn't use `spread` as a feature; it's still worth logging live.
6. **Units and definitions to pin down:**
   - fast / medium / slow = IMA 5 / 14 / 30 (TASK 40); `ima*` are SMMA.
   - Slope = pips per bar over 5 bars; angle = atan(slope / ATR pips) in degrees.
   - Prices stay as prices; distances are in pips. The angle needs ATR, so an `atr_pips` column should be standard.
   - The angle dynamics from TASK 40 §8 (dA over 1/3/5 bars, gap, dgap) are natural optional columns. A per-row model sees motion only through them.
7. **Gaps.** Weekends, host sleep and reseeds break the bar sequence. Mark rows whose look-back or horizon spans a gap (`gap` flag, `y` empty) instead of labelling across it. Reseeds replay bars already written, so the builder writes each (symbol, bar time) once.
8. **Rows for all bars, not only entries.** A dataset of every closed bar is independent of the strategy. Signal columns (e.g. `pt_sig`, `pt_score`) can be added so the rows can be filtered to entry bars later.

## 4. Proposed design

The user's two-level split, slightly reshaped: most "builders" differ only in their column list, so columns are registered functions and builders are named column sets. A builder subclass is needed only when it keeps state (e.g. position context for an exit dataset).

```
capp/dataset/                      # business layer (reads capp.signals.stats); csys stays untouched
├── writer.py     DatasetWriter    # the "DataSetGenerator": CSV append, rotation by BAR time (day default,
│                                  #   hour / N seconds), header-change → <name>_<n>.csv, flush, close
├── columns.py    COLUMNS registry # name → fn(ind, shift) -> value; std columns built on mql_at,
│                                  #   ma_slope_angles, atr_pips_of; custom columns register here
├── labels.py     Labeler          # pending buffer of H rows; y (triple barrier), y_ret, mfe, mae; gap-aware
├── builder.py    DatasetBuilder   # columns + labeler + writer; on_bar(ind, symbol) → 0..1 rows written;
│                                  #   dedupe by (symbol, bar time); subclass hook for stateful builders
└── config.py     DatasetConfig    # enabled, name, out_dir=logs/datasets, rotation="day", columns=[...],
                                   #   label=LabelSpec(kind="barrier", horizon=30, k_atr=1.0), symbols
                                   #   + PRESETS: "std" (the task's columns + atr_pips), "std_dyn" (+ dA / gap)
tools/build_dataset.py             # offline driver: bar CSV(s) [--resample N] → same builder, bar by bar
```

- **Switch:** `--dataset <preset>|off` and env `CTRADER_DATASET`, off by default (same pattern as `--profile`).
- **Live hook:** one call in `CTraderApp._finish_signal_cycle` after the signals are computed. It runs on live cycles; seed cycles are skipped or deduplicated by bar time.
- **Output:** `logs/datasets/<preset>_<day>.csv` (git-ignored with `logs/`).
- **`--ml-capture`** stays as is for now. Once the dataset module covers its use, it can become a preset (`full`) and the old recorder can go.
- **Cost:** a dozen columns per closed bar, negligible next to `init_sig`. The offline build of 60 M1 days should take minutes.

## 5. Decisions for the user

1. **`y`:** triple barrier (±k·ATR within H bars) as `y`, with `y_ret` / MFE / MAE alongside? Which H and k (e.g. M1: H = 30 bars, k = 1 ATR)? Or another definition (forward return, swing points)?
2. **Live delayed labelling plus an offline builder over bar CSVs, sharing one builder** (recommended), or only one of the two?
3. **Offline `spread`:** leave it NaN, or assume a constant?
4. **Fast / medium / slow = IMA 5 / 14 / 30, slope over 5 bars, ATR-normalised angle:** confirm. Should the angle dynamics (preset `std_dyn`) be included from the start?
5. **Registry plus presets instead of one subclass per builder** (subclass only for stateful builders): OK?
6. **All bars plus signal columns** (filter to entries later), or entry bars only?

## 6. User decisions (2026-12-03) and as-built (V1-T65)

Decisions:
- **Rows:** every bar, with signal columns.
- **`y`:** from the swing rule (ZigZag, 10 pips): `BUY` / `SELL` from the entry bar until the trade's close, `CLOSE` on the closing bar, empty when there is no trade. It is independent of the bot's signal.
- **Columns:** IMA 5 / 14 / 30 slopes and angles; empty cell = NULL (ignore). `bid` / `ask` replace `spread`.
- **Capture:** one shared builder, live by default; the offline driver is a tool.
- **Extra columns:** keep `y_ret` / `mfe` / `mae` with H (horizon); k (ATR multiple) is an option for the swing threshold.
- **Builders:** column registry plus presets; keep the code lean.

As built:
- **Package `capp/dataset/`:**
  - `columns.py`: the registry (`@column`), preset `std`.
  - `labels.py`: `SwingLabeler`.
  - `writer.py`: `DatasetWriter`, rotating by bar day, `_n` file on header change, `.meta.json` sidecar.
  - `builder.py`: `DatasetBuilder`, `DatasetConfig`.
- **Tool:** `tools/build_dataset.py` (offline).
- **Hook:** `CTraderApp._finish_signal_cycle` (live bars only; seed bars skipped; `position` = side before this bar's order).
- **Switch:** `--dataset std|off` / `CTRADER_DATASET`. Default **std** in `main.py`; `CTraderApp` without a config = off. Output: `logs/datasets/std_<day>.csv`.
- **Columns:** `time, symbol, o, h, l, c, v, bid, ask, ima5, ima14, ima30, ima60, ima120, slopeFast, slopeMedium, slopeSlow, angleFast, angleMedium, angleSlow, atr_pips, pt_sig, sig, position, y, y_ret, mfe, mae`.
- **Label rule:** ZigZag on closes. A pivot is confirmed when the close moves 10 p (or k·ATR) back from the leg's extreme. The bars after pivot P_j up to the bar before P_j+1 get the leg's side; P_j+1 gets `CLOSE`; the next leg starts on the following bar (an opposite signal only closes). Empty: before the first pivot, and the unfinished leg at a gap, restart or shutdown. `y_ret` = close[t+H] − close[t] (pips, + = up); `mfe` / `mae` from highs / lows, in the `y` side, only on `BUY` / `SELL` rows. H = 30.
- **Late rows:** a row is written once its label is final and H bars have passed. Live rows therefore reach the file minutes to hours late. Pending rows are written with an empty `y` on shutdown or at a gap of more than 1.5 bars.

Check, offline, 2026-10-07..21 M1: 15,194 rows in ~1.5 min.
- `y`: BUY 7425, SELL 5398, CLOSE 186, empty 2185 (weekend / data gaps, unfinished legs).
- 186 swing trades (95 BUY / 91 SELL). Move from entry to CLOSE: min 5.4 p, median 16.2 p, max 80.3 p (the entry is the bar after the pivot, so it can be under 10 p). Median length 45 bars.
- Note: with a ZigZag, almost every bar belongs to a swing, so empty `y` is rare. If no-trade periods in chop are wanted, a minimum leg size above the threshold (smaller legs → empty) is a one-parameter extension.
