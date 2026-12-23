"""
Double-slope trend strength (TASK 157 / V1-T189; not MQ4). L2: pure numbers, pips or ATR units.

Two SMMAs of close periods (5/8, 8/10, 10/12, 10/15), each with an N-bar slope
(N = 5: d = (ma[t] − ma[t−4]) / 4, the KineticV3 / V4 convention). The fast
slope d_f against the slow slope d_s says how the trend is changing, not its
direction:

  same sign, |d_f| > |d_s|   strengthening
  same sign, |d_f| ≈ |d_s|   steady (ratio within 1 ± tol)
  same sign, |d_f| < |d_s|   weakening
  opposite signs             reversal or chop (the fast MA has turned first)

Strength (bounded, no division blow-up near d_s = 0):

  S = (d_f · sign(d_s) − |d_s|) / (|d_f| + |d_s|)            ∈ [−1, +1]

  Same sign: S = (|d_f| − |d_s|) / (|d_f| + |d_s|), a monotone map of the ratio
  r = |d_f| / |d_s| (S = (r − 1) / (r + 1)); opposite signs: S = −1 exactly,
  the end of the weakening side. The ratio band 1 ± tol is S in
  [−tol / (2 − tol), tol / (2 + tol)] (tol 0.1: −0.053 … +0.048).

Theory (V1-T189 checks; SMMA period N = EMA α = 1/N, lag N − 1 bars on a ramp):
  * Steady ramp: both slopes equal the ramp speed, r = 1, S = 0.
  * Constant acceleration a: d_f − d_s = a · (N_s − N_f) exactly, so S is the
    acceleration of the smoothed price over its speed, a second derivative
    read through two lags (the MQ4 kinetic acceleration family). Close pairs
    give a small difference: 8/10 and 10/12 (ΔN 2) carry the same signal,
    10/15 (ΔN 5) 2.5 × as much.
  * Onset from rest: r peaks at N_s / N_f, so on clean shapes the strengthening
    side never passes S_max = (N_s − N_f) / (N_s + N_f) (5/8 0.23, 8/10 0.11,
    10/12 0.09, 10/15 0.20); S → +1 only when d_s ≈ 0 (fresh start or noise).
    ``strength_n`` = clip(S / S_max) rescales it to the pair's own range.
  * After a trend stops, r = ((1 − 1/N_f) / (1 − 1/N_s))^k and S → −1; with
    5-bar slopes r < 0.9 after 3 / 6 / 8 / 5 bars (5/8, 8/10, 10/12, 10/15),
    where both slopes go flat (< 0.05 of the speed) only after 25–45 bars.
  * Reversal: the opposite-sign state lasts ≈ 0.7 · (N_s − N_f) bars
    (1–3 bars on these pairs); on real bars it is mostly noise around zero.

A minimum slope (``min_slope``, same units as the slopes) marks FLAT
(no trend, strength 0) when |d_s| is below it, as the task asks.

Outputs: d_fast, d_slow, ratio, strength S, strength_n, state
(STRENGTHENING +1, STEADY 0, WEAKENING −1, REVERSAL −2, FLAT 9) and the
direction sign(d_s) separately. ``double_slope`` works on whole arrays,
``DoubleSlope`` updates one closed bar at a time (O(1)) and matches it.
Evaluation: docs/design_v1.txt V1-T189. Not wired into any signal.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from typing import Optional, Sequence

import numpy as np

DS_PAIRS = ((5, 8), (8, 10), (10, 12), (10, 15))
DS_SLOPE_BARS = 5
DS_TOL = 0.1

STRENGTHENING, STEADY, WEAKENING, REVERSAL, FLAT = 1, 0, -1, -2, 9
STATE_NAMES = {STRENGTHENING: "strengthening", STEADY: "steady", WEAKENING: "weakening",
               REVERSAL: "reversal", FLAT: "flat"}


def s_band(tol: float = DS_TOL) -> tuple:
    """The ratio band 1 ± tol as S limits (low, high)."""
    return (-tol / (2.0 - tol), tol / (2.0 + tol))


def s_max(fast: int, slow: int) -> float:
    """Largest strengthening S on a clean onset: (N_s − N_f) / (N_s + N_f)."""
    return (slow - fast) / float(slow + fast)


def _smma(x: np.ndarray, p: int) -> np.ndarray:
    out = np.empty_like(x)
    a = 1.0 / p
    v = x[0]
    for i, xi in enumerate(x):
        v = v + a * (xi - v) if i else xi
        out[i] = v
    return out


def _slope(ma: np.ndarray, bars: int) -> np.ndarray:
    g = bars - 1
    out = np.full(ma.size, np.nan)
    out[g:] = (ma[g:] - ma[:-g]) / g
    return out


def classify(d_f, d_s, tol: float = DS_TOL, min_slope: float = 0.0):
    """Strength S and state from the two slopes (arrays or scalars)."""
    d_f = np.asarray(d_f, float)
    d_s = np.asarray(d_s, float)
    den = np.abs(d_f) + np.abs(d_s)
    with np.errstate(invalid="ignore", divide="ignore"):
        S = np.where(den > 0, (d_f * np.sign(d_s) - np.abs(d_s)) / den, 0.0)
        ratio = np.where(d_s != 0, np.abs(d_f) / np.abs(d_s), np.nan)
    lo, hi = s_band(tol)
    state = np.where(S > hi, STRENGTHENING, np.where(S < lo, WEAKENING, STEADY))
    state = np.where(d_f * d_s < 0, REVERSAL, state)
    flat = ~(np.abs(d_s) >= min_slope) | (d_s == 0)
    state = np.where(flat, FLAT, state)
    S = np.where(flat, 0.0, S)
    bad = ~(np.isfinite(d_f) & np.isfinite(d_s))
    S = np.where(bad, np.nan, S)
    return S, ratio, state


@dataclass
class DoubleSlopeResult:
    d_fast: np.ndarray
    d_slow: np.ndarray
    ratio: np.ndarray
    strength: np.ndarray      # S in [-1, 1]
    strength_n: np.ndarray    # clip(S / S_max, -1, 1)
    state: np.ndarray         # STRENGTHENING / STEADY / WEAKENING / REVERSAL / FLAT
    direction: np.ndarray     # sign(d_slow)


def double_slope(closes: Sequence[float], fast: int = 10, slow: int = 15, slope_bars: int = DS_SLOPE_BARS,
                 scale: Optional[Sequence[float]] = None, tol: float = DS_TOL,
                 min_slope: float = 0.0) -> DoubleSlopeResult:
    """Whole-array double slope, oldest → newest. ``scale`` (e.g. ATR in pips, or the
    pip size) divides the slopes so that ``min_slope`` is in those units per bar."""
    if not (1 <= fast < slow):
        raise ValueError("need 1 <= fast < slow")
    if slope_bars < 2:
        raise ValueError("slope_bars must be >= 2")
    c = np.asarray(closes, float)
    d_f = _slope(_smma(c, fast), slope_bars)
    d_s = _slope(_smma(c, slow), slope_bars)
    if scale is not None:
        sc = np.asarray(scale, float)
        sc = np.where(sc > 0, sc, np.nan)
        d_f, d_s = d_f / sc, d_s / sc
    S, ratio, state = classify(d_f, d_s, tol, min_slope)
    sn = np.clip(S / s_max(fast, slow), -1.0, 1.0)
    return DoubleSlopeResult(d_f, d_s, ratio, S, sn, state, np.sign(d_s))


@dataclass
class DoubleSlopeReading:
    d_fast: float
    d_slow: float
    ratio: float
    strength: float
    strength_n: float
    state: int
    direction: int

    @property
    def state_name(self) -> str:
        return STATE_NAMES.get(self.state, "warmup")


class DoubleSlope:
    """Streaming version: ``update(close, scale=1.0)`` once per closed bar."""

    def __init__(self, fast: int = 10, slow: int = 15, slope_bars: int = DS_SLOPE_BARS,
                 tol: float = DS_TOL, min_slope: float = 0.0):
        if not (1 <= fast < slow):
            raise ValueError("need 1 <= fast < slow")
        if slope_bars < 2:
            raise ValueError("slope_bars must be >= 2")
        self.fast, self.slow, self.slope_bars = fast, slow, slope_bars
        self.tol, self.min_slope = tol, min_slope
        self._mf = self._ms = None
        self._hf: deque = deque(maxlen=slope_bars)
        self._hs: deque = deque(maxlen=slope_bars)

    def reset(self) -> None:
        self._mf = self._ms = None
        self._hf.clear()
        self._hs.clear()

    def update(self, close: float, scale: float = 1.0) -> DoubleSlopeReading:
        if self._mf is None:
            self._mf = self._ms = float(close)
        else:
            self._mf += (close - self._mf) / self.fast
            self._ms += (close - self._ms) / self.slow
        self._hf.append(self._mf)
        self._hs.append(self._ms)
        nan = math.nan
        if len(self._hf) < self.slope_bars or not (scale > 0):
            return DoubleSlopeReading(nan, nan, nan, nan, nan, FLAT, 0)
        g = self.slope_bars - 1
        d_f = (self._hf[-1] - self._hf[0]) / g / scale
        d_s = (self._hs[-1] - self._hs[0]) / g / scale
        S, ratio, state = classify(d_f, d_s, self.tol, self.min_slope)
        S = float(S)
        sn = max(-1.0, min(1.0, S / s_max(self.fast, self.slow)))
        return DoubleSlopeReading(d_f, d_s, float(ratio), S, sn, int(state), int(np.sign(d_s)))
