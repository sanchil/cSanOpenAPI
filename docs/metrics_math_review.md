# Metrics and math review — MQ4 → Python (TASK 32, 2026-12-02)

This is the review TASK 32 asks for "before we pull the trigger".

> **Status (2026-12-02): built as V1-T58.** Rows 1–6 of section 3 and `math.acf` are imported, and three bugs in the earlier V1-T33 ports are fixed: `dynamic_spread_limit` now returns pips, `trend_accel_strength` no longer floors ATR at a EURUSD point, and `_at` no longer wraps on short series. Nothing is wired into a signal. Checks and real-data ranges are in `docs/design_v1.txt` V1-T58.
>
> **Added later (TASK 33, V1-T59):** `math.pacf` (partial autocorrelation) and `metrics.return_pacf` (`PacfProfile`, returns in pips with a 95 % band). There is no MQ4 original, and nothing is wired. statsmodels 0.15.0 was then added to the env, and `acf` / `pacf` now wrap `statsmodels.tsa.stattools` (same results); the "statsmodels not installed" notes below describe the state at review time.

- **Source:** `code_references/mq4/code_base_v98.txt` (= `../code_base/mq4_code_base_v98.txt`)
  - `class MarketMetrics` (lines 9889–12300)
  - `class Stats` (12300–14156)
  - the metric parts of `SanUtils`, `SanSignals`, `SlopeSingle` / `SlopeDouble` and `CandleCharacter`
- **Target:**
  - `capp/physics/metrics.py`: market metrics, pure functions
  - `capp/physics/math.py`: math helpers with no library counterpart
  - `capp/signals/stats.py`: slope primitives, already there

Implementation plan: `docs/design_v1.txt` V1-T58.

**How to read the tables:**
- **Status** says whether the item is already in Python and where.
- **Verdict** is one of:
  - **import**: port it, high or medium value now
  - **later**: useful, but wait until a signal needs it
  - **library**: use NumPy/SciPy instead of porting
  - **drop**: redundant, broken or not a metric

The house rules apply to every import:
- pure functions
- series oldest → newest with `shift=1` (`mql_at`)
- all distances, slopes and thresholds in **pips**
- NumPy/SciPy only (no statsmodels or pandas in the bot's pins)
- nothing wired into a live signal until a task asks for it

## 1. Summary

1. **`MarketMetrics` is already ported, and almost none of it is used.** V1-T33 (TASK 10) brought over about 60 functions. Only four are used:
   - `efficiency_ratio`, `fractal_alignment` and `adx_kinetic` in the regime panel
   - `find_extrema` in the peaks/structure signals

   The four it skipped (`getFeatureVector`, `marketIntensity`, `marketRegime`, `getMarketActionCombinedScore`) are still not worth porting. The regime panel (V1-T54) already does their job.
2. **The useful metrics that are still missing are not in `MarketMetrics`.** They are buried in signals and structs:
   - candle anatomy (`CandleCharacter`)
   - slope exhaustion against its own peak (`SlopeSingle` / `SlopeDouble`)
   - sigma bands (`stdDevSIG`)
   - autocorrelation persistence (`acf` / `acfStdSIG`)
   - MA compression (`clusterData`)
   - channel expansion/contraction (`convDivTest`)
   - linear-regression fit (`scatterPlot`)

   Seven candidates in total. Two of them, slope exhaustion and candle anatomy, are **exit-side** truths, which is where the project's effort is now (`CLAUDE.md` "Direction of effort").
3. **The math layer has almost nothing left to port.** Every `Stats` routine has a NumPy/SciPy counterpart, except the slope stencils, which are already in `capp/signals/stats.py`. The only new helper worth writing is a 3-line lag autocorrelation, because statsmodels isn't installed.
4. **Several MQ4 sources have bugs and unit mixes** (section 5). Each import must reimplement the idea, not transcribe the code.

## 2. Metrics already in Python (V1-T33) — keep as they are

| Group | Functions in `capp/physics/metrics.py` | Used today | Verdict |
|---|---|---|---|
| Extrema | `find_extrema`, `find_extrema_scipy` | peaks / structure / swing signals | keep |
| Trend efficiency | `efficiency_ratio`, `trend_quality`, `layered_momentum_filter` | `efficiency_ratio` (regime "efficiency" lens) | keep |
| ADX | `adx_potential`, `adx_kinetic`, `adx_vector`, `overall_market_force` | `adx_kinetic` (regime) | keep |
| Volatility / energy | `atr_kinetic`, `atr_kinetic_norm`, `atr_scale`, `regime_interpolate`, `volatility_efficiency`, `volatility_anomaly` | – | keep; candidates for the firewall's "energy" stage (parked) |
| Spread | `dynamic_spread_limit` (MQ4 `getDynamicSpreadLimit`) | – | keep; **fixed in V1-T58**: returns pips (was MQ4 points). Reference for a timeframe-scaled spread width (firewall, parked) |
| Slope geometry | `expansion_compression_ratio`, `slope_acceleration_ratio`, `fmsr_norm`, `geometric_fan_score`, `fractal_alignment`, `kinematic_acceleration`, `is_trend_accelerating`, `trend_accel_strength`, `slope_range`, `histogram_magnitude` | `fractal_alignment` (regime "ma" lens) | keep; the fan / expansion scores are exit candidates (section 3, row 2) |
| Volume-weighted body | `vwcm`, `vwcm_raw` (= `Stats::vWCM_Score_v2`) | – | keep (`vWCM_Score` v1 is a buggy duplicate, so drop it) |
| Hold / retention | `linear_time_retention`, `vol_adaptive_retention`, `hybrid_retention`, `hybrid_retention_v2`, `bayesian_next_bar_prob`, `bayesian_hold_score`, `neuron_hold_score`, `hyperbolic_combined_score`, `cobb_douglas_combined_score` | – | keep; these are MQ4's exit-hold models and the first place to look when exit work starts |
| Fusion / pair scores | `analyse_history`, `fuse_sig_log_odds`, `fuse_probability`, `universal_*`, `market_*_heat`, `arc_tan_score`, `slopes_phase_score`, `probability_phase_score`, `normalized_diff`, `log_ratio_score`, `cosine_*`, `kinetic_*alignment`, `is_squeeze_reversal` | – | keep, low priority (single simple signals preferred) |
| Linear algebra | `covariance_matrix_determinant` (+ `math.py` `covariance_matrix_2x2`, `matrix_determinant`) | – | keep |
| Not ported | `getFeatureVector`, `marketIntensity`, `marketRegime`, `getMarketActionCombinedScore` | – | **drop**: they need RSI/MFI and stored hold scores, and the regime panel supersedes `marketRegime` |

## 3. New metric candidates (not in Python yet)

| # | Metric (proposed name) | MQ4 source | What it measures (atomic truth) | Python form | Value now | Verdict |
|---|---|---|---|---|---|---|
| 1 | `candle_character` | `struct CandleCharacter` (16135) | Body, range, upper/lower tail in **pips**; body ratio; colour; doji, full-body, hammer / shooting-star flags; tail vs body dominance | dataclass + pure function `(o, h, l, c, pip, limit=0.3, shift=1)` | High: peak_trough_sig_v2 votes on candle bodies. Tails show rejection, a natural "don't exit yet / exit now" input | **import** |
| 2 | `slope_peak_retention` | `SlopeSingle::analyze` (7206), `SlopeDouble::tradeSlopeSIG` (7340) | How far the current slope has decayed from its peak since entry: `s / peak_s`, with a speed-dependent hold line `0.65 + 0.25 × clip((peak − 7)/18)`; also fast/slow ratio vs its peak | pure function over the slope series from the entry index → `(retention, peak, hold_line)` | High: a trend-exhaustion **exit** measure that doesn't react to single counter-candles | **import** |
| 3 | `zscore_band` | `SanSignals::stdDevSIG` (5546) + `SanUtils::getSigVarBool` (15638) | z of `series[shift]` against its N-bar mean and σ, bucketed into ±0.1 / 0.5 / 1 / 1.6 / 2 / 2.5 / 3 / 3.5 / 4 σ bands | `(z, band)`; z via NumPy | Medium: stretch / exhaustion; MQ4 ran it on close and ima5…ima500 every bar | **import** |
| 4 | `return_autocorr` (+ `variance_ratio`) | `Stats::acf` (12611), `SanSignals::acfStdSIG` (5629) | Lag-k autocorrelation of **returns**: > 0 = moves persist (trend), < 0 = mean-reverting (chop). Variance ratio VR(q) gives the same on one scale | `math.acf(x, lag)` helper + metric on pip returns | Medium: a "trend exists" test that doesn't flicker like the EMA15 slope; candidate regime lens | **import** |
| 5 | `ma_cluster_spread` | `SanSignals::clusterData` (3382) | How tightly MAs are bunched: pairwise fast–medium–slow spreads in pips and ÷ ATR. Tight cluster = compression / sideways; widening = trend | pure function `(fast, medium, slow, pip, atr_pips)` | Medium: overlaps the regime "ma" lens (slopes, stack), but **spread** is not measured anywhere yet | **import** |
| 6 | `linreg_fit` | `Stats::scatterPlot` (13096) | OLS slope in pips/bar, intercept and **r²** over N bars; r² = how straight the move is | `scipy.stats.linregress` wrapper | Medium: r² is a clean trend-quality number, and the slope is less noisy than 2-point slopes | **import** (thin wrapper) |
| 7 | `channel_conv_div` | `Stats::convDivTest` (13409) | Whether a channel (e.g. Bollinger top/bottom) is widening or narrowing, and in which direction | width slope + mid slope in pips (not price ratios) | Low–medium | **later** (reimplement; MQ4 version is broken, section 5) |
| 8 | `dominant_cycle` | `Stats::dftTransform`, `hilbertTransform`, `extract*` (13865–14001) | Dominant cycle length, amplitude (pips) and phase of a detrended window | `np.fft.rfft`, `scipy.signal.hilbert`, `scipy.signal.detrend` | Low on M1 (8–21 samples, zero-padded): too noisy | **later** |
| 9 | `histogram_direction` | `Stats::histogram`, `histogram_v2`, `histogram_Direction` (12775–12920) | Dominant bin of a slope distribution | `np.histogram` + argmax | Low: `slope_distribution` and `histogram_magnitude` already cover it | **drop** |
| 10 | `tf_normalize` | `SanUtils::normalizeForTimeFrame` (15679) | Pips ÷ ln(timeframe minutes): one threshold that scales across M1/M5/M15 | 1-line helper | Low now; needed when thresholds (spread width, slope gates) must follow the timeframe | **later** |
| 11 | MFE tracking | `SanUtils::updateAndGetPeak` (14359) | Best excursion per ticket | – | Already in `TradeJournal` and `ProfitTrail` | **drop** |
| 12 | Bar freshness | `SanUtils::isFreshBar` (14778) | Seconds into the bar | – | Not a market metric; the app is bar-close driven | **drop** |

The order of import that fits the current direction (inner signals and exits first): rows 2 and 1, then 6, 4, 3 and 5.

## 4. Math layer (`class Stats`) — library counterparts

| MQ4 `Stats::` | Python counterpart | Verdict |
|---|---|---|
| `mean`, `stdDev`, `norm`, `arraySum`, `dotProd`, `getDataSize`, `maxVal`, `swap` | `np.mean`, `np.std(ddof=0/1)`, `np.linalg.norm`, `np.sum`, `np.dot`, `len`, `max` | library |
| `skewness`, `kurtosis`, `kurtosis_v2`, `kurtosis_v3` (three copies of one formula) | `scipy.stats.skew(bias=True)`, `scipy.stats.kurtosis(fisher=True, bias=True)` (already used by `slope_distribution`) | library |
| `cov`, `pearsonCoeff` | `np.cov`, `np.corrcoef` / `scipy.stats.pearsonr` | library |
| `zScore` | `(x − μ)/σ` or `scipy.stats.zscore` | library |
| `acf` | none in the pinned stack (statsmodels not installed) | **import**: `math.acf(x, lag)`, 3 lines via `np.corrcoef(x[:-lag], x[lag:])` |
| `det`, `det4`, `detLU`, `getElement`, `createSubmatrix` | `np.linalg.det`, already wrapped as `math.matrix_determinant` | library (done) |
| `sigmoid`, `tanh`, `logit`, `safeLog` | `scipy.special.expit`, `np.tanh`, `scipy.special.logit` + `np.clip` | library |
| `Arctan2`, `MathArctan2` | `np.arctan2` / `math.atan2` | library |
| `scatterPlot` | `scipy.stats.linregress` / `np.polyfit` | ported as `scatter_plot` (TASK 77 / V1-T91); `linreg_fit` (row 6) builds on it |
| `sigMeanDeTrend`, `sigLinearDeTrend` | `scipy.signal.detrend(type="constant" / "linear")` | library |
| `dftFormula`, `dftTransform` | `np.fft.rfft` (+ `np.abs`, `np.angle`) | library |
| `hilbertTransform` | `scipy.signal.hilbert` (MQ4 uses a 7-tap FIR approximation) | library |
| `histogram`, `histogram_v2`, `histogram_Direction` | `np.histogram` | library (`histogram_magnitude` already ported) |
| `slopeVal`, `computeStencilKinematics`, `slopeRange_v2` | no library equivalent | **already ported** (`signals/stats.py`, `metrics.slope_range`) |
| `slopeFastMediumSlow` | three `slope_val` calls | drop |
| `vWCM_Score`, `vWCM_Score_v2` | – | v2 already ported as `vwcm_raw`; drop v1 |
| `getDecimalVal` | – | drop: an integer-part trick on price ratios, with no meaning in pips |

**Math layer conclusion:** one new helper (`acf`). Everything else is either a library call or already ported.

## 5. MQ4 defects to avoid when importing

| Source | Defect | Consequence for the port |
|---|---|---|
| `SlopeSingle::analyze` | `slopeVal` already returns pips/bar; it divides by the pip value **again** | Its gates (7 / 5.6 "pips") mean ×100 on USDJPY and ×10000 on EURUSD. Re-derive gates in real pips/bar |
| `CandleCharacter` | Doji branch compares a raw price distance with `1 − limit`; tails in price, not pips; flag names `bodyUpperTail` / `bodyLowerTail` describe the **opposite** tail's dominance | Compute in pips, name flags by the dominant tail (`long_lower_tail` = hammer) |
| `acfStdSIG` | ACF of a **level** series (close or an MA), which is always ≈ 1; z-score divided by Point twice | Use returns (differences) in pips; one unit conversion |
| `stdDevSIG` | Calls `stdDev(data, shift, period)` against the signature `(data, type, n, shift)`: arguments in the wrong order | Plain z over the last N closed bars |
| `convDivTest` | Exact float equality on price ratios (the "flat" cases almost never fire); counter index → label mapping is shifted (`upflat` returns DIVDOWN, `downdive` returns CONVDOWN, …) | Reimplement from width / mid slopes in pips with a flat band |
| `clusterData` | Ratios of fractional parts after `(int)` truncation of prices: meaningless for JPY (≈159) and EURUSD (≈1) alike | Use pip spreads ÷ ATR |
| `scatterPlot` | ~~Intercept computed with the sign-flipped slope~~ (TASK 77: not a defect; negating the slope of a newest-first x is reversing x, so the intercept is the fitted value at the window's oldest point). Real defects: fits SIZE − SHIFT points (20 for SIZE 21), +1e-6 nudges (flat → −7.5e-11, one point → −1.0), no NaN / bounds checks, raw price units | `scatter_plot` (TASK 77 / V1-T91): start / length window, closed form, pips via pip_size |
| `Stats::arraySum` | `i = i++` never advances (infinite loop) | Use `np.sum` |
| `histogram` | Adaptive bin size in pips but a hard-coded `+1.0` offset | Use `np.histogram` with explicit edges |

## 6. Next step (V1-T58 built)

V1-T58 in `docs/design_v1.txt`:
- **What to import:** rows 1–6 of section 3 and `math.acf`, as pure functions with camelCase aliases for the MQ4 names.
- **Checks:** each one against a corrected literal transcription on random series, plus hand checks in pips.
- **Wiring:** none, so live behaviour is unchanged. Rows 1 and 2 then feed the exit work (a `close_when` rule or a profile) in a separate task.
