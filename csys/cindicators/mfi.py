"""
Money Flow Index (MFI), the volume-weighted RSI (TASK 136).

TP = (H + L + C) / 3, raw flow = TP · volume. A bar's flow counts as positive
when TP rises from the previous bar, negative when it falls (unchanged: neither).
MFI = 100 − 100 / (1 + Σpos / Σneg) over `period` bars; Σneg = 0 → 100,
both 0 → 50. Unitless (0..100), so the pips rule does not apply. On FX the
volume is tick volume. Output oldest → newest; bars before the first full
window are NaN.
"""

from __future__ import annotations

from typing import Optional

from ._utils import NAN, SeriesIn, SeriesOut, finalize, to_floats


def mfi(high: SeriesIn, low: SeriesIn, close: SeriesIn, volume: SeriesIn,
        period: int = 14, size: Optional[int] = None) -> SeriesOut:
    if period <= 0:
        raise ValueError("period must be >= 1")
    h, l, c, v = to_floats(high), to_floats(low), to_floats(close), to_floats(volume)
    n = min(len(h), len(l), len(c), len(v))
    h, l, c, v = h[-n:], l[-n:], c[-n:], v[-n:]
    out = [NAN] * n
    if n <= period:
        return finalize(out, size)
    tp = [(a + b + d) / 3.0 for a, b, d in zip(h, l, c)]
    pos = [0.0] * n
    neg = [0.0] * n
    for i in range(1, n):
        f = tp[i] * (v[i] if v[i] == v[i] else 0.0)
        if tp[i] > tp[i - 1]:
            pos[i] = f
        elif tp[i] < tp[i - 1]:
            neg[i] = f
    sp = sum(pos[1:period + 1])
    sn = sum(neg[1:period + 1])
    for i in range(period, n):
        if i > period:
            sp += pos[i] - pos[i - period]
            sn += neg[i] - neg[i - period]
        if sn <= 1e-12:
            out[i] = 50.0 if sp <= 1e-12 else 100.0
        else:
            out[i] = min(100.0, max(0.0, 100.0 - 100.0 / (1.0 + max(sp, 0.0) / sn)))  # running sums drift ~1e-12
    return finalize(out, size)


money_flow_index = mfi
