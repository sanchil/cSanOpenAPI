"""
BreathSwing metric (TASK 117 / V1-T134; not MQ4). L2: pure, stateless, numbers only.

"How much of the current breath is left?" A breath is a swing of SD(CP)
(the 21-bar standard deviation of closes): an inhale while SD rises, an
exhale while it falls, cut by a relative hysteresis (default 10 %, as in
V1-T125). Patterns and decisions belong to a signal or sensor above this
layer; this function only returns numbers.

Inputs (oldest → newest, closed bars only; distances in pips):
  sd_close, sd_open   SD(CP), SD(OP) in pips
  atr                 ATR in pips
  stoch_k             Stochastic %K (0..100)
  rsi                 RSI (0..100)
  adx, di_plus, di_minus   ADX, +DI, −DI (0..100; TASK 120 replaced OBV with them)
  n                   previous candles to read (BREATH_N = 1000 … 20)
  period_seconds      bar length, for the remaining time (optional)

Method:
  1. Breath pivots on SD(CP) over the last n bars (causal hysteresis). The
     current breath starts at the last confirmed SD extreme; age = bars since.
  2. Bayes / survival: the lengths of the completed breaths of the same kind
     in the window, plus a prior of pseudo-breaths (M15 2018–26 length
     quantiles, weight ``prior_weight``), conditioned on L > age, give the
     distribution of the bars left (median, quartiles, P(ends next bar),
     P(>= 5 more)). Short windows lean on the prior, long ones on the market's
     own recent breathing (the time-tunable part).
  3. Indicator adjustment (log-linear, coefficients fit on M15 2018–23 by
     least squares on log(true bars left / survival median), V1-T134):
     SD / ATR, SD(CP) − SD(OP) lead, the SD pullback from the breath's
     extreme, |RSI − 50|, |%K − 50|, ATR / window median, the 5-bar slopes of SD(CP) and SD(OP) and their
     difference, the SD of SD (21 bars), the breath's rate since its start, and
     (TASK 120, in place of OBV) the ADX level, its 5-bar slope and the DI spread
     |DI+ − DI−| / (DI+ + DI−) (was the OBV flow over the breath; both add
     ≈ 0, V1-T134 / V1-T138). remaining = survival median × exp(β · z), at
     least 1 bar.

Model v2 (V1-T193, the default; ``model="v1"`` keeps the V1-T134 adjustment):
  the 14 readings + log(1 + age) + log(survival median), one coefficient set for
  every timeframe and both pairs (fit on USDJPY M1–H1 2021–23 + EURUSD M1–H1
  2024, ≈ 196 000 rows, NaN readings as 0):
  a. p_ended = P(the breath has already ended | now): its SD extreme is behind
     and the 10 % reversal is not yet in (27 % of bars). Logistic.
  b. kind_now = the breath read now: −kind when p_ended > 0.5, else kind.
  c. bars left if still running: log-linear median ra = surv · exp(β · x), log
     residual σ; remaining = the median of the mixture (mass p_ended at 0, the
     rest lognormal(ra, σ)), so it is 0 when the breath most likely ended.
     Quartiles the same way; p_end_next = P(bars left <= 1) (own logistic),
     p_more5 = (1 − p_ended) · P(lognormal >= 5).
  Walk-forward (test UJ 2024–26, EU 2025–26, M1–H1): p_ended AUC 0.85–0.88,
  kind read right 82–84 % (v1 72–75 %), p_end_next calibrated (mean 0.33–0.35 vs
  observed 0.32–0.36; v1 0.10–0.11), median |error| 2.3–2.6 bars (v1 2.3–2.8,
  constant 3–5), rank correlation 0.52–0.59 (v1 0.44–0.52).

Evaluation and review (V1-T134, V1-T193): the remaining length is predictable only
roughly (as V1-T130); see design_v1 for the numbers by n and timeframe.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

BREATH_N: Tuple[int, ...] = (1000, 500, 250, 100, 50, 20)

# completed-breath lengths (bars), quantiles 5 … 95 %, M15 2018-11 … 2026-12 (8072 per kind)
PRIOR_LEN: Dict[int, Tuple[int, ...]] = {
    1: (3, 4, 5, 5, 6, 7, 8, 8, 9, 10, 11, 11, 12, 13, 14, 16, 17, 20, 23),       # inhale
    -1: (3, 4, 6, 7, 7, 8, 9, 10, 11, 12, 13, 14, 16, 17, 19, 21, 23, 26, 30),   # exhale
}

FEATURES: Tuple[str, ...] = ("log_sd_atr", "sd_lead", "sd_pullback", "rsi_dist", "k_dist", "log_atr_rel", "adx_level",
                             "sdc_slope", "sdo_slope", "slope_diff", "sd_of_sd", "breath_rate", "adx_slope", "di_spread")

# log-linear adjustment per breath kind (fit: V1-T134)
COEF: Dict[int, Tuple[float, ...]] = {   # 14 features (FEATURES order) + intercept; OLS on M15 2018-11 … 2023-06, n = 250 (TASK 120 refit)
    1: (-1.3372, +2.3255, +10.5300, +0.1414, +0.2239, -0.1405, +0.0011, +2.7372, +2.0680, +0.6693, +0.7449, -0.1317, -0.0952, +0.2178, -1.2070),
    -1: (+1.0705, +1.2106, +16.2526, -0.0140, -0.1484, +0.4921, -0.0338, -0.2360, +0.6908, -0.9268, +0.4266, -8.1133, +0.0684, -0.0907, -0.0865),
}

# model v2 (V1-T193): 16 inputs = FEATURES + (log(1 + age), log(survival median)), + intercept
V2_INPUTS: Tuple[str, ...] = FEATURES + ("log_age", "log_surv")
V2_ENDED: Dict[int, Tuple[float, ...]] = {   # logistic P(the breath has already ended)
    1: (+2.0527, -12.2998, -24.0208, -0.2594, -0.3877, +0.2240, +0.3618, -11.0291, -2.6214, -8.4077, -0.2407, -1.4091, +0.6797, -1.4625, +0.3583, -0.0494, -0.5137),
    -1: (-2.1236, -4.6449, -30.8482, +0.0472, +0.5132, -0.3573, -0.1100, -1.0477, +1.0807, -2.1284, -0.3421, -0.7222, -0.3540, +0.7260, -0.0921, -0.0098, -2.0304),
}
V2_END1: Dict[int, Tuple[float, ...]] = {    # logistic P(bars left <= 1)
    1: (+2.1773, -9.7699, -18.1022, -0.1760, -0.3908, +0.2148, +0.1250, -8.9786, -2.1342, -6.8443, -0.3251, -1.2725, +0.2968, -0.6838, +0.2880, -0.0334, -0.2126),
    -1: (-2.2650, -2.4916, -25.6379, +0.0482, +0.4794, -0.4207, -0.0281, -0.0852, +0.6414, -0.7266, -0.3411, +0.0630, -0.1932, +0.2269, -0.1084, -0.0213, -1.3846),
}
V2_ALIVE: Dict[int, Tuple[float, ...]] = {   # OLS log(bars left / survival median), breaths still running
    1: (-0.9949, +0.8399, -10.7425, -0.0101, +0.1608, -0.1516, +0.0325, +1.2715, +0.3577, +0.9139, +0.2778, +0.2239, +0.0971, +0.0136, -0.0729, -0.9964, +1.5662),
    -1: (+0.8455, -0.2878, -4.8119, +0.0264, -0.0482, +0.3366, +0.0492, -0.0796, +0.3999, -0.4795, +0.0286, -0.6604, +0.0367, -0.1081, +0.0009, -0.9729, +1.7825),
}
V2_SIGMA: Dict[int, float] = {1: 0.7903, -1: 0.8596}   # log residual SD of V2_ALIVE

_NAN = float("nan")


def _lin(b: Sequence[float], x: Sequence[float]) -> float:
    return b[-1] + sum(bi * xi for bi, xi in zip(b, x))


def _sigmoid(v: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, v))))


def _ndtri(p: float) -> float:
    """Inverse standard normal CDF (Acklam), enough for quantiles."""
    p = min(max(p, 1e-9), 1 - 1e-9)
    a = (-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02, 1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00)
    b = (-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02, 6.680131188771972e+01, -1.328068155288572e+01)
    c = (-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00, -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00)
    d = (7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00, 3.754408661907416e+00)
    if p < 0.02425:
        q = math.sqrt(-2 * math.log(p))
        return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1)
    if p > 1 - 0.02425:
        return -_ndtri(1 - p)
    q = p - 0.5; r = q * q
    return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1)


def _mix_q(q: float, pe: float, ra: float, sg: float) -> float:
    """Quantile q of the mixture: mass pe at 0, the rest lognormal(median ra, σ)."""
    if q <= pe:
        return 0.0
    return ra * math.exp(sg * _ndtri((q - pe) / (1.0 - pe)))


@dataclass(frozen=True)
class BreathSwingReading:
    kind: int                  # +1 inhale (SD rising), -1 exhale (SD falling), 0 unknown
    age: int                   # bars since the breath's start (its SD extreme)
    remaining: float           # estimated bars left (median, adjusted)
    remaining_q25: float       # quartiles of the bars left (survival distribution × adjustment)
    remaining_q75: float
    remaining_seconds: float   # remaining × period_seconds (NaN without a period)
    total: float               # age + remaining
    energy_left: float         # remaining / total (1 = fresh breath, → 0 at its end)
    p_end_next: float          # P(the breath ends within the next bar | age)
    p_more5: float             # P(at least 5 more bars | age)
    survival_median: float     # bars left before the indicator adjustment
    adjust: float              # exp(β · z) applied
    n_breaths: int             # completed breaths of this kind in the window
    z: Tuple[float, ...]       # feature values (FEATURES order)
    p_ended: float = _NAN      # v2: P(the breath has already ended, not yet confirmed)
    kind_now: int = 0          # v2: the breath read now (−kind when p_ended > 0.5); v1: = kind
    model: str = "v2"


_EMPTY = BreathSwingReading(0, 0, _NAN, _NAN, _NAN, _NAN, _NAN, _NAN, _NAN, _NAN, _NAN, _NAN, 0,
                            tuple([_NAN] * len(FEATURES)))


def breath_pivots(sd: Sequence[float], rev: float = 0.10) -> List[Tuple[int, int, int]]:
    """Causal SD swings: [(extreme index, kind of the breath it starts, confirmation index)].
    kind +1 = a trough (an inhale starts), -1 = a peak (an exhale starts)."""
    out: List[Tuple[int, int, int]] = []
    i0 = next((i for i, v in enumerate(sd) if v == v and v > 0), None)
    if i0 is None:
        return out
    hi = lo = float(sd[i0]); hi_i = lo_i = i0; up: Optional[bool] = None
    for t in range(i0 + 1, len(sd)):
        v = float(sd[t])
        if v != v or v <= 0:
            continue
        if v > hi:
            hi, hi_i = v, t
        if v < lo:
            lo, lo_i = v, t
        if up is not False and hi - v >= rev * hi:
            out.append((hi_i, -1, t)); up, lo, lo_i = False, v, t
        elif up is not True and v - lo >= rev * lo:
            out.append((lo_i, 1, t)); up, hi, hi_i = True, v, t
    return out


def _wquant(x: np.ndarray, w: np.ndarray, q: float) -> float:
    o = np.argsort(x); x, w = x[o], w[o]
    c = np.cumsum(w) / w.sum()
    return float(x[min(np.searchsorted(c, q), len(x) - 1)])


def _slope(x: np.ndarray, t: int, k: int = 5) -> float:
    """Relative k-bar slope per bar: (x[t] - x[t-k]) / k / x[t]."""
    if t < k or not (x[t] > 0) or x[t - k] != x[t - k]:
        return _NAN
    return float((x[t] - x[t - k]) / k / x[t])


def _sd_of_sd(x: np.ndarray, t: int, k: int = 21) -> float:
    """Standard deviation of the last k SD values over their mean (the breathing's own volatility)."""
    if t + 1 < k:
        return _NAN
    w = x[t + 1 - k:t + 1]
    mu = float(np.nanmean(w))
    return float(np.nanstd(w) / mu) if mu > 0 else _NAN


def breath_swing(sd_close: Sequence[float], sd_open: Sequence[float], atr: Sequence[float],
                 stoch_k: Sequence[float], rsi: Sequence[float], adx: Sequence[float],
                 di_plus: Sequence[float], di_minus: Sequence[float],
                 n: int = 250, period_seconds: Optional[float] = None, rev: float = 0.10,
                 prior_weight: float = 5.0, coef: Optional[Dict[int, Sequence[float]]] = None,
                 model: str = "v2") -> BreathSwingReading:
    """Bars (and seconds) left in the current breath; see the module docstring.
    model "v2" (default, V1-T193) or "v1" (V1-T134; also used when ``coef`` is given)."""
    m = min(len(sd_close), len(sd_open), len(atr), len(stoch_k), len(rsi), len(adx), len(di_plus), len(di_minus))
    n = int(min(n, m))
    if n < 5:
        return _EMPTY
    sl = slice(m - n, m)
    sc = np.asarray(sd_close[sl], float); so = np.asarray(sd_open[sl], float)
    a_ = np.asarray(atr[sl], float); k_ = np.asarray(stoch_k[sl], float)
    r_ = np.asarray(rsi[sl], float); ax = np.asarray(adx[sl], float)
    dp, dm = float(di_plus[m - 1]), float(di_minus[m - 1])
    piv = breath_pivots(sc, rev)
    if not piv:
        return _EMPTY
    start, kind, _ = piv[-1]
    t = n - 1
    age = t - start
    # 2. survival over window breaths + prior
    lens = [piv[i + 1][0] - piv[i][0] for i in range(len(piv) - 1) if piv[i][1] == kind]
    prior = PRIOR_LEN[kind]
    L = np.array(list(lens) + list(prior), float)
    W = np.array([1.0] * len(lens) + [prior_weight / len(prior)] * len(prior))
    alive = L > age
    if alive.any():
        res = L[alive] - age; w = W[alive]
    else:                                            # older than every breath seen: a long tail
        res = np.array([max(1.0, 0.25 * age), max(1.0, 0.5 * age)]); w = np.ones(2)
    med = _wquant(res, w, 0.5)
    # 3. indicator adjustment
    sct, sot, at = sc[t], so[t], a_[t]
    ext = np.nanmax(sc[start:]) if kind == 1 else np.nanmin(sc[start:])
    am = float(np.nanmedian(a_)) if np.isfinite(a_).any() else _NAN
    z = (
        math.log(sct / at) if sct > 0 and at > 0 else _NAN,
        kind * (sct - sot) / sct if sct > 0 else _NAN,
        kind * (sct / ext - 1.0) if ext and ext == ext else _NAN,
        abs(r_[t] - 50.0) / 10.0,
        abs(k_[t] - 50.0) / 25.0,
        math.log(at / am) if at > 0 and am and am > 0 else _NAN,
        math.log(ax[t] / 25.0) if ax[t] > 0 else _NAN,               # ADX level (25 = trend threshold)
        kind * _slope(sc, t),                                        # SD(CP) slope, relative per bar, + = with the breath
        kind * _slope(so, t),                                        # SD(OP) slope
        kind * (_slope(sc, t) - _slope(so, t)),                      # slope difference (CP leads OP)
        _sd_of_sd(sc, t),                                            # SD of SD(CP) over 21 bars / its mean
        kind * (sct / sc[start] - 1.0) / max(age, 1) if sc[start] > 0 else _NAN,   # breath rate since its start
        (ax[t] - ax[t - 5]) / 10.0 if t >= 5 else _NAN,              # ADX 5-bar slope
        abs(dp - dm) / (dp + dm) if dp + dm > 0 else _NAN,           # DI spread (trend clarity, no side)
    )
    if model == "v2" and coef is None:
        x = tuple(zi if zi == zi and math.isfinite(zi) else 0.0 for zi in z) + (math.log1p(age), math.log(med))
        pe = _sigmoid(_lin(V2_ENDED[kind], x))
        p1 = _sigmoid(_lin(V2_END1[kind], x))
        sg = V2_SIGMA[kind]
        ra = max(1.0, med * math.exp(max(-2.0, min(2.0, _lin(V2_ALIVE[kind], x)))))
        rem, q25, q75 = (_mix_q(q, pe, ra, sg) for q in (0.5, 0.25, 0.75))
        p5 = (1.0 - pe) * (1.0 - 0.5 * math.erfc(-(math.log(5.0 / ra) / sg) / math.sqrt(2.0)))
        sec = rem * period_seconds if period_seconds else _NAN
        tot = age + rem
        return BreathSwingReading(kind, int(age), rem, q25, q75, sec, tot, rem / tot if tot > 0 else 0.0,
                                  p1, p5, med, ra / med, len(lens), z, pe, -kind if pe > 0.5 else kind, "v2")
    b = (coef or COEF)[kind]
    s = b[-1] + sum(bi * zi for bi, zi in zip(b, z) if zi == zi)
    adj = math.exp(max(-2.0, min(2.0, s)))
    rem = max(1.0, med * adj)
    ra = res * adj                                   # adjusted residual distribution
    q25, q75 = _wquant(ra, w, 0.25), _wquant(ra, w, 0.75)
    p_end = float(w[ra <= 1].sum() / w.sum()); p5 = float(w[ra >= 5].sum() / w.sum())
    sec = rem * period_seconds if period_seconds else _NAN
    return BreathSwingReading(kind, int(age), rem, q25, q75, sec, age + rem, rem / (age + rem),
                              p_end, p5, med, adj, len(lens), z, _NAN, kind, "v1")


breathSwing = breath_swing
