"""
Slope heartbeat (TASK 126 / V1-T149; not MQ4). L2: pure, stateless, numbers only.

"Which way is the market's heart beating?" A statistic of the recent slopes of
a fast MA (IMA5 by default), in pips per bar, closed bars oldest → newest.

Slopes with a gap G (user: G = 2):  s_i = (ma[t−i] − ma[t−i−G]) / G,
i = 0 … N−1, so N slopes span N + G + 1 bars (N 20, G 2 → t1 … t23).

Literal algorithm (TASK 126):
  base       mean of the N slopes
  samples    B random samples of m = 10 slopes (without replacement); the mean
             of each sample; the "CLT mean" = the mean of those sample means
  compare    CLT mean vs base
  Review: the mean of sample means is an unbiased estimate of the mean of the
  population it is drawn from, and here that population IS the N slopes, so
  E[CLT mean] = base exactly; the difference is resampling noise that shrinks
  as 1 / √B (0 with every possible sample). The comparison carries no
  information. What the sampling distribution does give is its spread:
  Var(sample mean) = σ² / m · (N − m) / (N − 1) (finite population), so the
  share of sample means on one side of zero is ≈ Φ(base / SE). That share is
  the probability-like reading the task asks for ("below a certain
  probability threshold look to exit"); it is computed in closed form here,
  so live and replay agree bar for bar (no random numbers).

Outputs (per call, the newest bar):
  base        mean slope, pips/bar
  sd          SD of the N slopes
  se_m        SE of a size-m sample mean (finite-population CLT)
  p_up        Φ(base / se_m): share of size-m sample means above 0 (≈ the
              random-sampling share; P(the heart beats up))
  recent      mean of the last k slopes (k = 5)
  z_recent    (recent − base) / (sd / √k): + = the beat strengthening against
              the window, − = weakening (the task's "below mean = weakening")
  p_up_eff    Φ(base / SE_eff) with an effective sample size from the lag-1
              autocorrelation of the slopes, N_eff = N (1 − ρ) / (1 + ρ):
              overlapping gap slopes of a smoothed MA are strongly
              autocorrelated (ρ ≈ 0.8–0.9), so p_up overstates confidence.
  step        take every step-th slope (step = gap: no overlap; step 5 on IMA5: ρ ≈ 0).
              Follow-up (V1-T149): decorrelating makes the probabilities honest
              (bars at p >= 0.9 or <= 0.1: 67–75 % → 17–47 %) but does not change the
              ranking or the forecast (AUC vs the close ahead unchanged, 0.455–0.523).
Evaluation and review: docs/design_v1.txt V1-T149.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional, Sequence

import numpy as np

HB_GAP = 2
HB_N = (20, 50, 100)
HB_M = 10
HB_RECENT = 5

_NAN = float("nan")


def _phi(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


@dataclass(frozen=True)
class HeartbeatReading:
    base: float
    sd: float
    se_m: float
    p_up: float
    recent: float
    z_recent: float
    p_up_eff: float
    rho: float
    n: int

    def p_side(self, side: int) -> float:
        """P(the beat is on ``side``): +1 BUY → p_up, −1 SELL → 1 − p_up."""
        return self.p_up if side > 0 else 1.0 - self.p_up


_EMPTY = HeartbeatReading(_NAN, _NAN, _NAN, _NAN, _NAN, _NAN, _NAN, _NAN, 0)


def gap_slopes(ma: Sequence[float], gap: int = HB_GAP) -> np.ndarray:
    """s[t] = (ma[t] − ma[t−gap]) / gap per bar (NaN for the first ``gap`` bars)."""
    x = np.asarray(ma, float)
    s = np.full(len(x), np.nan)
    if len(x) > gap:
        s[gap:] = (x[gap:] - x[:-gap]) / gap
    return s


def heartbeat(ma: Sequence[float], n: int = 20, gap: int = HB_GAP, m: int = HB_M,
              k: int = HB_RECENT, step: int = 1) -> HeartbeatReading:
    """Heartbeat of the last ``n`` gap slopes of ``ma`` (pips); see the module docstring.
    ``step`` > 1 keeps every step-th slope counted back from the newest (step = gap: no
    overlapping slopes; V1-T149 follow-up: honest probabilities, same ranking)."""
    x = np.asarray(ma, float)[-(n + gap):]
    if len(x) < n + gap:
        return _EMPTY
    s = (x[gap:] - x[:-gap]) / gap                     # n slopes, oldest → newest
    if step > 1:
        s = s[::-1][::step][::-1]
        n = len(s)
        if n < 3:
            return _EMPTY
    if not np.isfinite(s).all():
        return _EMPTY
    base = float(s.mean()); sd = float(s.std(ddof=1)) if n > 1 else 0.0
    mm = min(m, n)
    se_m = sd / math.sqrt(mm) * math.sqrt((n - mm) / (n - 1)) if n > 1 else 0.0
    p_up = _phi(base / se_m) if se_m > 0 else (1.0 if base > 0 else 0.0 if base < 0 else 0.5)
    kk = min(k, n)
    recent = float(s[-kk:].mean())
    z_recent = (recent - base) / (sd / math.sqrt(kk)) if sd > 0 else 0.0
    d = s - base
    rho = float((d[1:] * d[:-1]).sum() / (d * d).sum()) if (d * d).sum() > 0 else 0.0
    rho = max(-0.99, min(0.99, rho))
    n_eff = max(2.0, n * (1 - rho) / (1 + rho))
    se_eff = sd / math.sqrt(n_eff)
    p_eff = _phi(base / se_eff) if se_eff > 0 else p_up
    return HeartbeatReading(base, sd, se_m, p_up, recent, z_recent, p_eff, rho, n)


def heartbeat_clt_sampling(ma: Sequence[float], n: int = 20, gap: int = HB_GAP, m: int = HB_M,
                           b: int = 200, seed: Optional[int] = None):
    """The literal TASK 126 procedure, for review: B random size-m samples of the n slopes.
    Returns (base, clt_mean, share of sample means > 0)."""
    x = np.asarray(ma, float)[-(n + gap):]
    s = (x[gap:] - x[:-gap]) / gap
    rng = np.random.default_rng(seed)
    means = np.array([rng.choice(s, size=min(m, n), replace=False).mean() for _ in range(b)])
    return float(s.mean()), float(means.mean()), float((means > 0).mean())


slopeHeartbeat = heartbeat


# --------------------------------------------------------------------------------------------
# TASK 133 (V1-T158): heartbeat as the shape of the slope distribution
# --------------------------------------------------------------------------------------------
# User: "check the distribution of the slopes. If it is skewed towards large values (more +ve) it
# is a BUY; if skewed towards lower +ve values it represents a weakening of the BUY trend; likewise
# for SELL." Read as the mass of the last n slopes: in a strong up-beat most slopes sit at large
# positive values with a tail toward small ones (negative skew, median > mean); in a weakening one
# most slopes have dropped to small values and the earlier large ones form a right tail (positive
# skew, median < mean). Side-signed: side · skew > 0 = weakening for that side.

@dataclass(frozen=True)
class HeartbeatSkew:
    skew: float          # adjusted Fisher–Pearson skewness of the n slopes
    mean: float          # pips / bar
    median: float        # pips / bar
    mm_gap: float        # (median − mean) / sd: + = mass at the high end
    q_latest: float      # percentile rank (0..1) of the newest slope inside the window
    n: int

    def weakening(self, side: int, threshold: float = 0.0) -> bool:
        """True if the beat weakens for ``side`` (+1 BUY / −1 SELL): side · skew > threshold."""
        return self.skew == self.skew and side * self.skew > threshold


_EMPTY_SKEW = HeartbeatSkew(_NAN, _NAN, _NAN, _NAN, _NAN, 0)


def heartbeat_skew(ma: Sequence[float], n: int = 20, gap: int = HB_GAP, step: int = 1) -> HeartbeatSkew:
    """Shape of the last ``n`` gap slopes of ``ma`` (TASK 133); ``step`` thins overlapping slopes."""
    x = np.asarray(ma, float)[-(n + gap):]
    if len(x) < n + gap:
        return _EMPTY_SKEW
    s = (x[gap:] - x[:-gap]) / gap
    if step > 1:
        s = s[::-1][::step][::-1]
    m = len(s)
    if m < 5 or not np.isfinite(s).all():
        return _EMPTY_SKEW
    mu = float(s.mean()); med = float(np.median(s)); d = s - mu
    m2 = float((d * d).mean()); m3 = float((d ** 3).mean())
    sd = math.sqrt(m2 * m / (m - 1)) if m > 1 else 0.0
    if m2 <= 0:
        return HeartbeatSkew(0.0, mu, med, 0.0, 0.5, m)
    g1 = m3 / m2 ** 1.5
    skew = g1 * math.sqrt(m * (m - 1)) / (m - 2)
    q = float((s < s[-1]).mean() + 0.5 * (s == s[-1]).mean())
    return HeartbeatSkew(skew, mu, med, (med - mu) / sd if sd > 0 else 0.0, q, m)
