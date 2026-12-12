"""
Relative Strength Index (RSI), Wilder smoothing (MT4 iRSI / cTrader RSI).

Takes a price series and returns RSI values in 0..100 (oldest → newest), length
`size`. MQ4 parity (RefreshPhysicsData): iRSI(noOfCandles = 21, PRICE_WEIGHTED),
so `applied_price` builds the weighted price (H + L + 2C) / 4 by default when
high / low are given; the cBot used RSI(close, 14). RSI is unitless, so the
pips rule does not apply.

RSI[i] = 100 − 100 / (1 + avg_gain / avg_loss); seed = mean of the first
`period` changes, then avg = (avg·(p−1) + x) / p. avg_loss = 0 → 100,
both 0 → 50. Bars before the first full window are NaN.
"""

from __future__ import annotations

from typing import Optional

from ._utils import NAN, SeriesIn, SeriesOut, finalize, to_floats


def applied_price(
    close: SeriesIn,
    high: Optional[SeriesIn] = None,
    low: Optional[SeriesIn] = None,
    open_: Optional[SeriesIn] = None,
    mode: str = "close",
) -> list[float]:
    """MT4 applied prices: close | open | median (H+L)/2 | typical (H+L+C)/3 | weighted (H+L+2C)/4."""
    c = to_floats(close)
    m = (mode or "close").strip().lower()
    if m == "close":
        return c
    if m == "open":
        return to_floats(open_)
    h, l = to_floats(high), to_floats(low)
    n = min(len(c), len(h), len(l))
    c, h, l = c[-n:], h[-n:], l[-n:]
    if m == "median":
        return [(h[i] + l[i]) / 2.0 for i in range(n)]
    if m == "typical":
        return [(h[i] + l[i] + c[i]) / 3.0 for i in range(n)]
    if m == "weighted":
        return [(h[i] + l[i] + 2.0 * c[i]) / 4.0 for i in range(n)]
    raise ValueError(f"Unknown applied price: {mode!r}")


def rsi(prices: SeriesIn, period: int = 14, size: Optional[int] = None) -> SeriesOut:
    """Wilder RSI of `prices` (already the applied price)."""
    if period <= 0:
        raise ValueError("period must be >= 1")
    p = to_floats(prices)
    n = len(p)
    out = [NAN] * n
    if n <= period:
        return finalize(out, size)

    def _val(g: float, l: float) -> float:
        if l == 0.0:
            return 50.0 if g == 0.0 else 100.0
        return 100.0 - 100.0 / (1.0 + g / l)

    gain = loss = 0.0
    for i in range(1, period + 1):
        d = p[i] - p[i - 1]
        if d > 0:
            gain += d
        else:
            loss -= d
    gain /= period
    loss /= period
    out[period] = _val(gain, loss)
    k = period - 1
    for i in range(period + 1, n):
        d = p[i] - p[i - 1]
        gain = (gain * k + (d if d > 0 else 0.0)) / period
        loss = (loss * k + (-d if d < 0 else 0.0)) / period
        out[i] = _val(gain, loss)
    return finalize(out, size)


# Alias
relative_strength_index = rsi
