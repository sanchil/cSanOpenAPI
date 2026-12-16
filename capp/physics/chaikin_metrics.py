"""
Chaikin direction scores (TASK 125 / V1-T146; not MQ4). L2: pure, numbers only.

Two scores in [−1, 1]: the sign is the side (+ BUY, − SELL), the absolute value
a strength used as a proxy for probability (0 = neutral). Inputs come from
IndData (csys/cindicators/chaikin.py, V1-T145), oldest → newest, closed bars.

Oscillator score (user algo): the slope of the Chaikin oscillator.
    slope_t = (osc_t − osc_{t−k}) / k
    score   = tanh(slope_t / scale_t)
  The oscillator is in ticks or (IndData) divided by average volume, so the
  slope has no fixed range; scale_t = the RMS of the slope over the last
  ``n`` bars (causal, self-tuning per timeframe and market). One RMS → 0.76.

CMF score (user algo): CMF is already in [−1, 1]; ``mode``:
    "raw"     the CMF itself (the task's literal reading). In practice |CMF|
              rarely exceeds 0.3 and its median sits above 0 on USDJPY
              (closes above mid-range, V1-T145), so raw leans BUY.
    "scaled"  tanh(CMF / RMS(CMF, n)): same sign, strength comparable to the
              oscillator score.
    "centered" tanh((CMF − mean(CMF, n)) / SD(CMF, n)): removes the tilt; the
              side is "more buying than usual", not "buying".

Divergence (V1-T147, Chaikin's intended reading: price against the flow line). ``flow`` is any
Chaikin series (A/D line, oscillator, CMF); prices in pips or price (only ranks matter).
Score sign = the side of the expected reversal (+ BUY, − SELL), |score| = divergence size.
    range_divergence   every bar: pos(flow) − pos(price), pos = position in its own n-bar
                       high–low range (0..1). Price at the top of its range with the flow
                       low → strongly negative (bearish).
    extreme_divergence only on a bar whose close is a new n-bar high / low: at a high
                       −(1 − pos(flow)), at a low +pos(flow); 0 = the flow confirms.
    swing_divergence   at each confirmed zigzag pivot (k × ATR on closes): price beyond the
                       previous pivot of the same kind while the flow is not →
                       ∓ min(1, flow gap / flow range between the two pivots); else 0.
                       Event on the confirmation bar (the reversal has run k ATR by then).

Series functions return one value per bar (NaN in warm-up) for evaluation;
``*_last`` return the newest value for a live cycle.
Evaluation and review: docs/design_v1.txt V1-T146.
"""

from __future__ import annotations

import math
from typing import Sequence

import numpy as np

OSC_SLOPE_K = 3
SCALE_N = 250
CMF_MODES = ("raw", "scaled", "centered")

_NAN = float("nan")


def _rolling(x: np.ndarray, n: int, fn) -> np.ndarray:
    out = np.full(len(x), np.nan)
    for t in range(n - 1, len(x)):
        w = x[t - n + 1:t + 1]
        w = w[np.isfinite(w)]
        if len(w) >= max(10, n // 4):
            out[t] = fn(w)
    return out


def _rms(w: np.ndarray) -> float:
    return float(np.sqrt(np.mean(w * w)))


def osc_score_series(osc: Sequence[float], k: int = OSC_SLOPE_K, n: int = SCALE_N) -> np.ndarray:
    """tanh(k-bar slope of the oscillator / its RMS over n bars), −1..1 per bar."""
    o = np.asarray(osc, float)
    s = np.full(len(o), np.nan)
    if len(o) > k:
        s[k:] = (o[k:] - o[:-k]) / k
    sc = _rolling(s, n, _rms)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.tanh(np.where(sc > 0, s / sc, np.nan))


def cmf_score_series(cmf: Sequence[float], mode: str = "raw", n: int = SCALE_N) -> np.ndarray:
    """CMF → −1..1 per bar; mode raw / scaled / centered (see module docstring)."""
    c = np.asarray(cmf, float)
    if mode == "raw":
        return np.clip(c, -1.0, 1.0)
    if mode == "scaled":
        sc = _rolling(c, n, _rms)
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.tanh(np.where(sc > 0, c / sc, np.nan))
    if mode == "centered":
        mu = _rolling(c, n, np.mean); sd = _rolling(c, n, np.std)
        with np.errstate(invalid="ignore", divide="ignore"):
            return np.tanh(np.where(sd > 0, (c - mu) / sd, np.nan))
    raise ValueError(f"mode must be one of {CMF_MODES}")


def osc_score_last(osc: Sequence[float], k: int = OSC_SLOPE_K, n: int = SCALE_N) -> float:
    """Newest oscillator score (reads the last n + k bars)."""
    o = list(osc)[-(n + k):]
    v = osc_score_series(o, k, min(n, max(1, len(o) - k)))[-1] if len(o) > k else _NAN
    return float(v)


def cmf_score_last(cmf: Sequence[float], mode: str = "raw", n: int = SCALE_N) -> float:
    """Newest CMF score (reads the last n bars)."""
    c = list(cmf)[-n:]
    if not c:
        return _NAN
    if mode == "raw":
        v = c[-1]
        return float(max(-1.0, min(1.0, v))) if v == v else _NAN
    return float(cmf_score_series(c, mode, len(c))[-1])


def _range_pos(x: np.ndarray, n: int) -> np.ndarray:
    out = np.full(len(x), np.nan)
    for t in range(n - 1, len(x)):
        w = x[t - n + 1:t + 1]
        if not np.isfinite(w).all():
            continue
        lo, hi = w.min(), w.max()
        out[t] = (x[t] - lo) / (hi - lo) if hi > lo else 0.5
    return out


def range_divergence_series(price: Sequence[float], flow: Sequence[float], n: int = 20) -> np.ndarray:
    """pos(flow) − pos(price) in their n-bar ranges, −1..1 per bar (− = bearish divergence)."""
    p, f = np.asarray(price, float), np.asarray(flow, float)
    return _range_pos(f, n) - _range_pos(p, n)


def extreme_divergence_series(price: Sequence[float], flow: Sequence[float], n: int = 20) -> np.ndarray:
    """At a new n-bar closing high: −(1 − pos(flow)); at a new low: +pos(flow); else 0 (NaN in warm-up)."""
    p, f = np.asarray(price, float), np.asarray(flow, float)
    pf = _range_pos(f, n); out = np.full(len(p), np.nan)
    for t in range(n - 1, len(p)):
        if pf[t] != pf[t]:
            continue
        w = p[t - n + 1:t + 1]
        if p[t] >= w.max():
            out[t] = -(1.0 - pf[t])
        elif p[t] <= w.min():
            out[t] = pf[t]
        else:
            out[t] = 0.0
    return out


def zigzag_pivots(price: Sequence[float], atr: Sequence[float], k: float = 2.0):
    """Causal zigzag on closes: [(pivot index, kind +1 high / −1 low, confirmation index)]."""
    p, a = np.asarray(price, float), np.asarray(atr, float)
    out = []
    hi = lo = p[0]; hi_i = lo_i = 0; up = None
    for t in range(1, len(p)):
        x = p[t]
        if x > hi:
            hi, hi_i = x, t
        if x < lo:
            lo, lo_i = x, t
        if up is not False and a[hi_i] == a[hi_i] and hi - x >= k * a[hi_i]:
            out.append((hi_i, 1, t)); up, lo, lo_i = False, x, t
        elif up is not True and a[lo_i] == a[lo_i] and x - lo >= k * a[lo_i]:
            out.append((lo_i, -1, t)); up, hi, hi_i = True, x, t
    return out


def swing_divergence_series(price: Sequence[float], flow: Sequence[float], atr: Sequence[float],
                            k: float = 2.0) -> np.ndarray:
    """Divergence between the last two pivots of the same kind, on the confirmation bar; else 0."""
    p, f = np.asarray(price, float), np.asarray(flow, float)
    out = np.zeros(len(p))
    piv = zigzag_pivots(p, atr, k); last = {}
    for i, kind, conf in piv:
        prev = last.get(kind); last[kind] = i
        if prev is None or not (f[i] == f[i] and f[prev] == f[prev]):
            continue
        seg = f[prev:i + 1]; seg = seg[np.isfinite(seg)]
        rng = seg.max() - seg.min() if len(seg) else 0.0
        if rng <= 0:
            continue
        if kind == 1 and p[i] > p[prev] and f[i] < f[prev]:
            out[conf] = -min(1.0, (f[prev] - f[i]) / rng)
        elif kind == -1 and p[i] < p[prev] and f[i] > f[prev]:
            out[conf] = min(1.0, (f[i] - f[prev]) / rng)
    return out


chaikinOscScore = osc_score_last
chaikinMfiScore = cmf_score_last
