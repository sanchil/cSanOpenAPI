"""
Chaikin volume indicators (V1-T145): Accumulation / Distribution line,
Chaikin Money Flow (CMF) and the Chaikin oscillator.

Close location value (Chaikin's money-flow multiplier), per bar:
    CLV = ((C − L) − (H − C)) / (H − L) = (2C − H − L) / (H − L),  −1..1
    (+1 close at the high, −1 at the low; 0 when H == L)
Money-flow volume: MFV = CLV × volume (here the bar's tick volume; FX has no
real volume).

A/D line:      AD[i] = AD[i−1] + MFV[i], AD = 0 before the first bar of the
               window. Like OBV only its changes are comparable across
               windows, never its level. Unit: ticks.
CMF(n):        Σ MFV / Σ volume over the last n bars, −1..1 (n = 21 here,
               the project's noOfCandles; Chaikin's book uses 20 / 21).
               > 0 = closes sit in the upper part of the ranges on the
               volume (buying pressure), < 0 = selling pressure. Unitless,
               so comparable across timeframes and windows.
Oscillator:    EMA(AD, fast) − EMA(AD, slow), fast 3 / slow 10 (Chaikin's
               defaults). A constant shift of AD cancels, so the window start
               does not matter after warm-up. Unit: ticks; with
               ``normalize=True`` it is divided by EMA(volume, slow), which
               makes it unitless (≈ net money flow per bar of average volume).

The per-candle CLV is also the ``clv`` method of capp/physics/candle_prob.py
(P(buy) = 0.5 + 0.5 · CLV); this module adds the volume-weighted, multi-bar
versions. Not MQ4 (MT4 has no built-in CMF; iAD exists as the A/D line).
Prices only enter as the ratio (2C − H − L) / (H − L), so the pips rule does
not apply.
"""

from __future__ import annotations

from typing import Optional, Tuple

from ._utils import NAN, SeriesIn, SeriesOut, finalize, to_floats
from .ma import ema

DEFAULT_CMF_PERIOD = 21
DEFAULT_CHAIKIN_FAST = 3
DEFAULT_CHAIKIN_SLOW = 10


def _align(*series: SeriesIn) -> Tuple[list, ...]:
    xs = [to_floats(s) for s in series]
    n = min(len(x) for x in xs)
    return tuple(x[len(x) - n:] for x in xs)


def close_location_value(high: SeriesIn, low: SeriesIn, close: SeriesIn,
                         size: Optional[int] = None) -> SeriesOut:
    """CLV per bar, −1..1 (0 when the bar has no range)."""
    h, l, c = _align(high, low, close)
    out = [((2.0 * ci - hi - lo) / (hi - lo)) if hi > lo else 0.0 for hi, lo, ci in zip(h, l, c)]
    return finalize(out, size)


def ad_line(high: SeriesIn, low: SeriesIn, close: SeriesIn, volume: SeriesIn,
            size: Optional[int] = None) -> SeriesOut:
    """Accumulation / Distribution line (cumulative CLV × volume, ticks)."""
    h, l, c, v = _align(high, low, close, volume)
    out, acc = [], 0.0
    for hi, lo, ci, vi in zip(h, l, c, v):
        if hi > lo and vi == vi:
            acc += (2.0 * ci - hi - lo) / (hi - lo) * vi
        out.append(acc)
    return finalize(out, size)


def chaikin_money_flow(high: SeriesIn, low: SeriesIn, close: SeriesIn, volume: SeriesIn,
                       period: int = DEFAULT_CMF_PERIOD, size: Optional[int] = None) -> SeriesOut:
    """CMF(period) = Σ CLV·V / Σ V over the last ``period`` bars, −1..1 (NaN in warm-up or with no volume)."""
    if period <= 0:
        raise ValueError("period must be >= 1")
    h, l, c, v = _align(high, low, close, volume)
    n = len(c)
    mfv = [((2.0 * ci - hi - lo) / (hi - lo) * vi) if hi > lo and vi == vi else 0.0
           for hi, lo, ci, vi in zip(h, l, c, v)]
    vol = [vi if vi == vi else 0.0 for vi in v]
    out = [NAN] * n
    s_m = s_v = 0.0
    for i in range(n):
        s_m += mfv[i]; s_v += vol[i]
        if i >= period:
            s_m -= mfv[i - period]; s_v -= vol[i - period]
        if i >= period - 1 and s_v > 0:
            out[i] = s_m / s_v
    return finalize(out, size)


def chaikin_oscillator(high: SeriesIn, low: SeriesIn, close: SeriesIn, volume: SeriesIn,
                       fast: int = DEFAULT_CHAIKIN_FAST, slow: int = DEFAULT_CHAIKIN_SLOW,
                       normalize: bool = False, size: Optional[int] = None) -> SeriesOut:
    """EMA(AD, fast) − EMA(AD, slow); ``normalize`` divides by EMA(volume, slow)."""
    if not 0 < fast < slow:
        raise ValueError("need 0 < fast < slow")
    h, l, c, v = _align(high, low, close, volume)
    ad = ad_line(h, l, c, v, size=len(c))
    ef, es = ema(ad, fast, size=len(ad)), ema(ad, slow, size=len(ad))
    out = [a - b for a, b in zip(ef, es)]
    if normalize:
        ev = ema([x if x == x else 0.0 for x in v], slow, size=len(v))
        out = [o / e if e == e and e > 0 else NAN for o, e in zip(out, ev)]
    return finalize(out, size)


# Aliases
cmf = chaikin_money_flow
accumulation_distribution = ad_line
