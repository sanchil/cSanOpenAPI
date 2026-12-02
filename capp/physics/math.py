"""
NumPy / SciPy linear-algebra and stats primitives for the physics layer.

Foundation for porting ``code_references`` Stats / MarketMetrics / Physics
analysis onto a scientific stack (prefer library routines over hand-rolled
linAlg). SciPy is a declared dependency for future stats/probability helpers;
this module's first surface uses NumPy only.

V1-T24: 2×2 covariance matrix + determinant.
V1-T58: acf (lag autocorrelation; the one MQ4 Stats routine with no
NumPy / SciPy counterpart in the pinned stack).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Union

import numpy as np

ArrayLike = Union[Sequence[float], np.ndarray]


def covariance_matrix_2x2(
    a: ArrayLike,
    b: ArrayLike,
    *,
    ddof: int = 1,
) -> np.ndarray:
    """
    Sample (default) 2×2 covariance matrix of paired series ``a`` and ``b``.

    Returns
    -------
    np.ndarray
        Shape ``(2, 2)``::

            [[var(a), cov(a,b)],
             [cov(a,b), var(b)]]

    Notes
    -----
    Uses ``numpy.cov(..., ddof=1)`` by default (sample covariance), matching
    mq4 ``Stats::cov`` divisor ``(SIZE - 1)``.
    """
    aa = np.asarray(a, dtype=float)
    bb = np.asarray(b, dtype=float)
    if aa.ndim != 1 or bb.ndim != 1:
        raise ValueError("a and b must be 1-D series")
    if aa.shape[0] != bb.shape[0]:
        raise ValueError(
            f"a and b length mismatch: {aa.shape[0]} != {bb.shape[0]}"
        )
    # np.cov with two 1-D args returns (2, 2)
    return np.cov(aa, bb, ddof=ddof)


def matrix_determinant(m: ArrayLike) -> float:
    """
    Determinant of a square matrix via ``numpy.linalg.det``.

    Parameters
    ----------
    m :
        Square matrix (e.g. 2×2 covariance matrix).
    """
    arr = np.asarray(m, dtype=float)
    if arr.ndim != 2 or arr.shape[0] != arr.shape[1]:
        raise ValueError(f"expected square matrix, got shape {arr.shape}")
    return float(np.linalg.det(arr))


def acf(x: ArrayLike, lag: int = 1) -> float:
    """Sample autocorrelation at ``lag`` (V1-T58; MQ4 Stats::acf, the
    Box–Jenkins form): Σ (x_t − m)(x_{t+lag} − m) / Σ (x_t − m)², m = mean of
    the whole window. NaN when there are fewer than lag + 2 values or the
    window is constant. statsmodels is not in the bot's pins, so this is the
    one Stats routine without a library call. Feed it returns, not price
    levels: the ACF of a level series is ≈ 1 by construction (the MQ4
    acfStdSIG defect)."""
    a = np.asarray(x, dtype=float)
    a = a[np.isfinite(a)]
    if lag < 1 or a.size < lag + 2:
        return float("nan")
    d = a - a.mean()
    den = float(np.dot(d, d))
    if den <= 0.0:
        return float("nan")
    return float(np.dot(d[:-lag], d[lag:]) / den)
