"""
NumPy / SciPy / statsmodels linear-algebra and stats primitives for the physics layer.

Foundation for porting ``code_references`` Stats / MarketMetrics / Physics
analysis onto a scientific stack (prefer library routines over hand-rolled
linAlg). SciPy is a declared dependency for future stats/probability helpers;
this module's first surface uses NumPy only.

V1-T24: 2×2 covariance matrix + determinant.
V1-T58: acf (lag autocorrelation, MQ4 Stats::acf).
V1-T59 (TASK 33): pacf (partial autocorrelation).
Both are thin wrappers over statsmodels.tsa.stattools (added to the env
2026-12-02), kept for the project's NaN / short-window conventions.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Union

import numpy as np
from statsmodels.tsa.stattools import acf as sm_acf, pacf as sm_pacf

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


def _finite(x: ArrayLike) -> np.ndarray:
    a = np.asarray(x, dtype=float)
    return a[np.isfinite(a)]


def acf(x: ArrayLike, lag: int = 1) -> float:
    """Sample autocorrelation at ``lag`` (V1-T58; MQ4 Stats::acf).

    statsmodels ``tsa.stattools.acf`` (``adjusted=False``, the Box–Jenkins
    form): Σ (x_t − m)(x_{t+lag} − m) / Σ (x_t − m)², m = mean of the whole
    window. Non-finite values are dropped first. NaN when there are fewer
    than lag + 2 values or the window is constant. Feed it returns, not
    price levels: the ACF of a level series is ≈ 1 by construction (the MQ4
    acfStdSIG defect)."""
    a = _finite(x)
    if lag < 1 or a.size < lag + 2 or float(np.ptp(a)) == 0.0:
        return float("nan")
    return float(sm_acf(a, adjusted=False, nlags=lag, fft=False, result_object=False)[lag])


def pacf(x: ArrayLike, nlags: int = 5) -> np.ndarray:
    """Partial autocorrelation at lags 0..``nlags`` (TASK 33 / V1-T59).

    statsmodels ``tsa.stattools.pacf(method="ywm")``: Yule–Walker without
    adjustment, i.e. the order-k AR fit on the same Box–Jenkins ACF as
    ``acf``. ``out[0] = 1``; ``out[k]`` is the correlation of x_t with
    x_{t−k} once lags 1..k−1 are accounted for. Non-finite values are
    dropped first. A lag k needs k + 2 values and, for statsmodels,
    k ≤ n // 2; lags beyond that, and every lag of a constant window,
    are NaN. Feed it returns, not price levels."""
    if nlags < 1:
        raise ValueError("nlags must be >= 1")
    out = np.full(nlags + 1, np.nan)
    out[0] = 1.0
    a = _finite(x)
    kmax = min(nlags, a.size - 2, a.size // 2)
    if kmax < 1 or float(np.ptp(a)) == 0.0:
        return out
    out[: kmax + 1] = sm_pacf(a, nlags=kmax, method="ywm", result_object=False)
    return out
