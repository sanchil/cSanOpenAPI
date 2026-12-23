"""Correlation metric (TASK 128 / V1-T151): rolling correlation of a set of indicators.

After breath (SD swings) and heartbeat (slope side), this metric reads how a set of
indicator values move together over the last N bars.

Panel (all distances in pips, user rule; correlations are scale free anyway):
  slope3   scatter-plot (OLS) slope of the last 3 closes, pips / bar. For 3 equally
           spaced points the OLS slope equals the end-point slope (c[t] − c[t−2]) / 2 (gap 2).
  slope5   OLS slope of the last 5 closes (t1 … t5, gap 4), pips / bar:
           (−2 c0 − c1 + c3 + 2 c4) / 10.
  std_cp   StdDev of the close, 21 bars, EMA centre (as IndData.std_cp)
  std_op   StdDev of the open, 21 bars, EMA centre (as IndData.std_op)
  atr      ATR 21 (SMA of TR, as IndData.atr)
  rsi      RSI 21 on the weighted price (as IndData.rsi)
  stoch_k  Stochastic %K 5 / 3 / 3 (as IndData.stoch_k)

Readings over a rolling window of N bars:
  pair correlations     Pearson r of every pair of panel columns (21 pairs)
  coherence             mean |r| over the pairs: how much the panel moves as one
  absorption            largest eigenvalue of the correlation matrix / k (1/k … 1):
                        the share of the panel's variation one common factor explains

Caveat (V1-T151): std / atr / rsi are smoothed levels. Over short windows two smoothed
levels correlate strongly by chance (spurious correlation of trending series), so a
large |r| between them says little. ``diff=True`` correlates bar-to-bar changes instead.

Not wired: no signal or sensor reads it.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional, Sequence, Tuple

import numpy as np

from csys.cindicators import atr, rsi, stddev, stochastic
from csys.cindicators.rsi import applied_price

CORR_COLUMNS: Tuple[str, ...] = ("slope3", "slope5", "std_cp", "std_op", "atr", "rsi", "stoch_k")
CORR_N: int = 50          # default window (bars)


def ols_slope_series(y: Sequence[float], length: int) -> np.ndarray:
    """Rolling OLS (scatter-plot) slope over ``length`` points, oldest → newest; NaN warm-up.
    Same as capp.physics.metrics.scatter_plot(...).slope on each window, vectorised."""
    v = np.asarray(y, float)
    x = np.arange(length) - (length - 1) / 2.0
    w = x / (x * x).sum()
    out = np.full(v.size, np.nan)
    if v.size >= length:
        out[length - 1:] = np.convolve(v, w[::-1], "valid")
    return out


def indicator_panel(opens: Sequence[float], highs: Sequence[float], lows: Sequence[float],
                    closes: Sequence[float], pip: float, *, period: int = 21,
                    stoch: Tuple[int, int, int] = (5, 3, 3)) -> Dict[str, np.ndarray]:
    """The TASK 128 panel as arrays aligned with the bars (oldest → newest), pips where a distance."""
    if pip <= 0:
        raise ValueError("pip must be > 0")
    o, h, l, c = (list(map(float, s)) for s in (opens, highs, lows, closes))
    n = len(c)
    cp = np.asarray(c) / pip
    return {
        "slope3": ols_slope_series(cp, 3),
        "slope5": ols_slope_series(cp, 5),
        "std_cp": np.asarray(stddev(c, period, size=n, ma_method="ema"), float) / pip,
        "std_op": np.asarray(stddev(o, period, size=n, ma_method="ema"), float) / pip,
        "atr": np.asarray(atr(h, l, c, period, size=n, method="sma"), float) / pip,
        "rsi": np.asarray(rsi(applied_price(c, h, l, o, "weighted"), period, size=n), float),
        "stoch_k": np.asarray(stochastic(h, l, c, *stoch, size=n)[0], float),
    }


def _rsum(v: np.ndarray, n: int) -> np.ndarray:
    cs = np.concatenate(([0.0], np.cumsum(v)))
    out = np.full(v.size, np.nan)
    out[n - 1:] = cs[n:] - cs[:-n]
    return out


def rolling_corr(x: Sequence[float], y: Sequence[float], n: int = CORR_N) -> np.ndarray:
    """Rolling Pearson r over n bars (NaN while either window holds a NaN or a flat series)."""
    a, b = np.asarray(x, float), np.asarray(y, float)
    bad = ~(np.isfinite(a) & np.isfinite(b))
    a0, b0 = np.where(bad, 0.0, a), np.where(bad, 0.0, b)
    # centre on a global mean for numerical stability (r is shift invariant)
    a0 = np.where(bad, 0.0, a0 - np.nanmean(a)); b0 = np.where(bad, 0.0, b0 - np.nanmean(b))
    sa, sb = _rsum(a0, n), _rsum(b0, n)
    saa, sbb, sab = _rsum(a0 * a0, n), _rsum(b0 * b0, n), _rsum(a0 * b0, n)
    cov = sab - sa * sb / n
    va, vb = saa - sa * sa / n, sbb - sb * sb / n
    with np.errstate(invalid="ignore", divide="ignore"):
        r = cov / np.sqrt(va * vb)
    r[(_rsum(bad.astype(float), n) > 0) | ~(va > 1e-12) | ~(vb > 1e-12)] = np.nan
    return np.clip(r, -1.0, 1.0)


def correlation_pairs(panel: Dict[str, np.ndarray], n: int = CORR_N, *, diff: bool = False,
                      columns: Optional[Sequence[str]] = None) -> Dict[Tuple[str, str], np.ndarray]:
    """Rolling r for every pair of ``columns`` (default CORR_COLUMNS); ``diff`` = bar-to-bar changes."""
    cols = list(columns or CORR_COLUMNS)
    data = {k: (np.diff(panel[k], prepend=np.nan) if diff else np.asarray(panel[k], float)) for k in cols}
    return {(a, b): rolling_corr(data[a], data[b], n) for i, a in enumerate(cols) for b in cols[i + 1:]}


def coherence_series(pairs: Dict[Tuple[str, str], np.ndarray]) -> np.ndarray:
    """Mean |r| over the pairs, per bar."""
    return np.mean(np.abs(np.vstack(list(pairs.values()))), axis=0)


def absorption_series(pairs: Dict[Tuple[str, str], np.ndarray], chunk: int = 50000) -> np.ndarray:
    """Largest eigenvalue of the rolling correlation matrix / k, per bar (NaN if any pair is NaN)."""
    cols = sorted({c for p in pairs for c in p}, key=lambda c: (CORR_COLUMNS + (c,)).index(c))
    k = len(cols); idx = {c: i for i, c in enumerate(cols)}
    t = next(iter(pairs.values())).size
    out = np.full(t, np.nan)
    for s in range(0, t, chunk):
        e = min(t, s + chunk)
        m = np.broadcast_to(np.eye(k), (e - s, k, k)).copy()
        for (a, b), r in pairs.items():
            m[:, idx[a], idx[b]] = m[:, idx[b], idx[a]] = r[s:e]
        ok = np.isfinite(m).all(axis=(1, 2))
        if ok.any():
            out[s:e][ok] = np.linalg.eigvalsh(m[ok])[:, -1] / k
    return out


@dataclass
class CorrelationReading:
    columns: Tuple[str, ...]
    matrix: np.ndarray          # k × k Pearson r over the last n bars
    coherence: float            # mean |r| off the diagonal
    absorption: float           # largest eigenvalue / k
    n: int

    def r(self, a: str, b: str) -> float:
        return float(self.matrix[self.columns.index(a), self.columns.index(b)])


def correlation_reading(panel: Dict[str, np.ndarray], n: int = CORR_N, *, diff: bool = False,
                        columns: Optional[Sequence[str]] = None) -> CorrelationReading:
    """Correlation matrix of the panel over its last n bars (one bar; O(k² n))."""
    cols = tuple(columns or CORR_COLUMNS)
    X = np.vstack([(np.diff(np.asarray(panel[c], float)) if diff else np.asarray(panel[c], float))[-n:] for c in cols])
    k = len(cols)
    if X.shape[1] < n or not np.isfinite(X).all():
        return CorrelationReading(cols, np.full((k, k), np.nan), float("nan"), float("nan"), n)
    with np.errstate(invalid="ignore", divide="ignore"):
        m = np.corrcoef(X)
    m = np.where(np.isfinite(m), m, 0.0); np.fill_diagonal(m, 1.0)
    off = np.abs(m[np.triu_indices(k, 1)])
    return CorrelationReading(cols, m, float(off.mean()), float(np.linalg.eigvalsh(m)[-1] / k), n)


correlationMetric = correlation_reading      # camelCase alias (project style)
