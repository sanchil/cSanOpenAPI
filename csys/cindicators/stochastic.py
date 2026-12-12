"""
Stochastic oscillator (MT4 iStochastic, STO_LOWHIGH, MODE_SMA).

%K_raw[i] = 100 · (C − LL_k) / (HH_k − LL_k) over `k_period` bars; MT4's
"slowing" smooths it as Σ(C − LL) / Σ(HH − LL) over `slowing` bars (not a mean
of ratios); %D = SMA(%K, d_period). Flat range (HH = LL) → 50. Defaults are the
MT4 / cTrader defaults 5 / 3 / 3 (MQ4 code base never called iStochastic).
Values 0..100, oldest → newest, NaN before the first full window. Unitless.
"""

from __future__ import annotations

from collections import deque
from typing import Optional, Tuple

from ._utils import NAN, SeriesIn, SeriesOut, finalize, to_floats


def _rolling_extreme(x: list[float], w: int, take_max: bool) -> list[float]:
    """O(n) sliding max / min (monotonic deque); NaN before index w − 1."""
    out = [NAN] * len(x)
    dq: deque = deque()
    for i, v in enumerate(x):
        while dq and ((x[dq[-1]] <= v) if take_max else (x[dq[-1]] >= v)):
            dq.pop()
        dq.append(i)
        if dq[0] <= i - w:
            dq.popleft()
        if i >= w - 1:
            out[i] = x[dq[0]]
    return out


def stochastic(
    high: SeriesIn,
    low: SeriesIn,
    close: SeriesIn,
    k_period: int = 5,
    d_period: int = 3,
    slowing: int = 3,
    size: Optional[int] = None,
) -> Tuple[SeriesOut, SeriesOut]:
    """Return (%K, %D)."""
    if min(k_period, d_period, slowing) <= 0:
        raise ValueError("periods must be >= 1")
    h, l, c = to_floats(high), to_floats(low), to_floats(close)
    n = min(len(h), len(l), len(c))
    h, l, c = h[-n:], l[-n:], c[-n:]
    hh = _rolling_extreme(h, k_period, True)
    ll = _rolling_extreme(l, k_period, False)
    num = [c[i] - ll[i] for i in range(n)]
    den = [hh[i] - ll[i] for i in range(n)]

    k = [NAN] * n
    first = k_period - 1 + slowing - 1
    sn = sd = 0.0
    for i in range(k_period - 1, n):
        sn += num[i]
        sd += den[i]
        j = i - slowing
        if j >= k_period - 1:
            sn -= num[j]
            sd -= den[j]
        if i >= first:
            k[i] = 50.0 if sd <= 0.0 else 100.0 * sn / sd

    d = [NAN] * n
    s = 0.0
    start = first
    for i in range(start, n):
        s += k[i]
        if i - d_period >= start:
            s -= k[i - d_period]
        if i >= start + d_period - 1:
            d[i] = s / d_period
    return finalize(k, size), finalize(d, size)


# Alias
stochastic_oscillator = stochastic
