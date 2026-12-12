"""
On-Balance Volume (MT4 iOBV(PRICE_CLOSE) / cTrader OnBalanceVolume(close)).

OBV[0] = 0 at the first bar of the window (MT4 starts at the first bar of
history, so only changes / slopes of OBV are comparable across windows, never
its level); OBV[i] = OBV[i−1] ± volume[i] when close rises / falls, unchanged
when equal. Volume here is the bar's tick volume (FX has no real volume).
Unit: ticks, not price, so the pips rule does not apply.
"""

from __future__ import annotations

from typing import Optional

from ._utils import SeriesIn, SeriesOut, finalize, to_floats


def obv(close: SeriesIn, volume: SeriesIn, size: Optional[int] = None) -> SeriesOut:
    c, v = to_floats(close), to_floats(volume)
    n = min(len(c), len(v))
    c, v = c[-n:], v[-n:]
    if n == 0:
        return finalize([], size)
    out = [0.0] * n
    for i in range(1, n):
        if c[i] > c[i - 1]:
            out[i] = out[i - 1] + v[i]
        elif c[i] < c[i - 1]:
            out[i] = out[i - 1] - v[i]
        else:
            out[i] = out[i - 1]
    return finalize(out, size)


# Alias
on_balance_volume = obv
