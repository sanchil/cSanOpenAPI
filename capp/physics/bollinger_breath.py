"""Bollinger Breath (TASK 165 / V1-T212). L2: pure, stateless, numbers only.

Is the market's breath nearly full (bands wide, a strong move) or nearly empty (bands narrow, consolidation), and is its turning
point at hand? Those are the moments to stop and think about holding or leaving; the metric does not say which.

Bands: SMA 20 of the closes ± 2 StdDev; width = 4 x StdDev, in the unit of the prices (feed pips). Oldest → newest, closed bars only.
  kind      +1 inhale (width rising), -1 exhale; a turn counts once the width came back by ``rev`` (10 %), as in breath.py
  age       bars since the last confirmed turning point
  full      place of the width among the last ``rank_bars`` (500) widths: 1 = widest, 0 = narrowest
  b         where the close sits in the band: -1 lower … +1 upper band
  p_turn    P(the breath's extreme is at most ``AHEAD`` = 3 bars ahead, or already behind and not yet confirmed). Logistic on the readings in
            ``FEATURES``; the strongest are arithmetic: what the width does over the next bars if the price stands still.
  agree     how many of the three breaths (band width, StdDev CP, StdDev OP; both 21 bars, EMA-centred as in the app) are of the same kind: 1 … 3
Overlay: the width IS the StdDev of the closes, and StdDev OP is StdDev CP one bar later (an open is the last close), so the three lines
are one witness seen three times; agreement is a confirmation in time, not extra evidence (V1-T212).

``bollinger_breath_series`` returns arrays, ``bollinger_breath`` the last bar's reading. Not wired.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Tuple

import numpy as np

PERIOD, K, REV, RANK_BARS, AHEAD = 20, 2.0, 0.10, 500, 3
FEATURES: Tuple[str, ...] = ("back", "flat1", "flat3", "step1", "step3", "age", "full", "stretch", "edge")
# kind → (intercept, one coefficient per feature)
# fit on USDJPY 2021-23 + EURUSD 2024, M1-H1 pooled, equal rows per market (V1-T212)
COEF: Dict[int, Tuple[float, ...]] = {
    1: (-1.0594, 9.0051, 7.6186, -14.8539, 2.1534, -3.9441, 0.1054, 1.6102, 0.1586, 1.176),
    -1: (-1.2227, 16.6483, 3.5096, -2.2352, 0.0851, 1.9901, 0.0681, 1.9913, 0.1742, 1.2171),
}


@dataclass(frozen=True)
class BollingerBreathReading:
    kind: int = 0
    age: int = 0
    width: float = math.nan
    full: float = math.nan
    b: float = math.nan
    p_turn: float = math.nan
    agree: int = 0


def _roll_sd(x: np.ndarray, n: int, flat: int = 0) -> np.ndarray:
    """StdDev of the last n values; with ``flat`` = k the value k bars ahead if the last price stood still."""
    out = np.full(x.size, np.nan)
    m = n - flat
    if x.size < m:
        return out
    v = np.lib.stride_tricks.sliding_window_view(x, m)
    d = v - v[:, -1:]                                      # relative to the last close: the k flat bars add zeros
    s, q = d.sum(1), (d * d).sum(1)
    out[m - 1:] = np.sqrt(np.maximum(q / n - (s / n) ** 2, 0.0))
    return out


def ema_sd(x: np.ndarray, n: int = 21) -> np.ndarray:
    """StdDev around the EMA (MQ4 iStdDev with an EMA centre), the app's StdDev CP / OP."""
    a, e = 2.0 / (n + 1), np.empty(x.size)
    if x.size:
        e[0] = x[0]
    for i in range(1, x.size):
        e[i] = e[i - 1] + a * (x[i] - e[i - 1])
    out = np.full(x.size, np.nan)
    if x.size >= n:
        v = np.lib.stride_tricks.sliding_window_view(x, n)
        out[n - 1:] = np.sqrt(((v - e[n - 1:, None]) ** 2).mean(1))
    return out


def breath_state(w: np.ndarray, rev: float = REV) -> tuple:
    """Per bar: kind of the running breath, bar of its start, its extreme width so far (causal)."""
    kind, start, best = np.zeros(w.size, np.int8), np.zeros(w.size, np.int64), np.full(w.size, np.nan)
    hi = lo = math.nan
    hi_i = lo_i = 0
    k = s = 0
    for t, v in enumerate(w.tolist()):
        if v == v and v > 0:
            if hi != hi:
                hi = lo = v; hi_i = lo_i = t
            if v > hi:
                hi, hi_i = v, t
            if v < lo:
                lo, lo_i = v, t
            if k >= 0 and hi - v >= rev * hi:
                k, s, lo, lo_i = -1, hi_i, v, t
            elif k <= 0 and v - lo >= rev * lo:
                k, s, hi, hi_i = 1, lo_i, v, t
        kind[t], start[t], best[t] = k, s, (hi if k > 0 else lo if k < 0 else math.nan)
    return kind, start, best


def _rank(w: np.ndarray, n: int) -> np.ndarray:
    out = np.full(w.size, np.nan)
    for a in range(n - 1, w.size, 20000):
        b = min(a + 20000, w.size)
        v = np.lib.stride_tricks.sliding_window_view(w[a - n + 1:b], n)
        out[a:b] = (v <= v[:, -1:]).mean(1)
    return out


def bollinger_breath_series(opens, closes, rank_bars: int = RANK_BARS, coef: Dict[int, Tuple[float, ...]] | None = None) -> dict:
    """All readings per bar plus the feature matrix ``x`` (columns = FEATURES)."""
    o, c = np.asarray(opens, float), np.asarray(closes, float)
    n = c.size
    prev = lambda v, k: np.r_[np.full(min(k, n), np.nan), v[:max(n - k, 0)]]
    sd = _roll_sd(c, PERIOD)
    sd[~(sd > 0)] = np.nan
    w = 2 * K * sd
    kind, start, best = breath_state(w)
    age = np.arange(n) - start
    csum = np.cumsum(np.r_[0.0, c - (c[0] if n else 0.0)])
    mid = np.full(n, np.nan)
    mid[PERIOD - 1:] = (csum[PERIOD:] - csum[:-PERIOD]) / PERIOD + (c[0] if n else 0.0)
    cp, op = ema_sd(c), ema_sd(o)
    full = _rank(w, rank_bars)
    s = kind.astype(float)
    with np.errstate(divide="ignore", invalid="ignore"):
        b = (c - mid) / (K * sd)
        lw = np.log(w)
        x = np.c_[s * np.log(best / w), s * np.log(_roll_sd(c, PERIOD, 1) / sd), s * np.log(_roll_sd(c, PERIOD, 3) / sd), s * (lw - prev(lw, 1)),
                  s * (lw - prev(lw, 3)) / 3, np.log1p(age), s * (full - 0.5), s * (lw - lw[start]), np.abs(b)]
    x[~np.isfinite(x)] = np.nan
    coef = COEF if coef is None else coef
    p = np.full(n, np.nan)
    for k, q in coef.items():
        m = kind == k
        z = q[0] + np.clip(np.nan_to_num(x[m]), -5, 5) @ np.asarray(q[1:])
        p[m] = 1 / (1 + np.exp(-z))
    p[~np.isfinite(full)] = np.nan
    agree = (kind != 0) * (1 + (breath_state(cp)[0] == kind) + (breath_state(op)[0] == kind))
    return dict(kind=kind, start=start, age=age, width=w, full=full, b=b, p_turn=p, agree=agree, sd_close=cp, sd_open=op, x=x)


def breath_points(r: dict, p_min: float = 0.7, wide: float = 0.8, narrow: float = 0.2) -> np.ndarray:
    """+1 where a breath is first read as full (inhale, turn at hand, wide), -1 first read as empty (exhale, turn at hand, narrow), else 0."""
    k = r["kind"]
    out = np.zeros(k.size, np.int8)
    with np.errstate(invalid="ignore"):
        for s, hit in ((1, (k == 1) & (r["p_turn"] >= p_min) & (r["full"] >= wide)), (-1, (k == -1) & (r["p_turn"] >= p_min) & (r["full"] <= narrow))):
            q = np.flatnonzero(hit)
            if q.size:
                run = np.cumsum(np.r_[True, k[1:] != k[:-1]])[q]
                out[q[np.r_[True, run[1:] != run[:-1]]]] = s
    return out


def bollinger_breath(opens, closes, rank_bars: int = RANK_BARS) -> BollingerBreathReading:
    """Reading at the last closed bar (needs ``rank_bars`` + 20 bars for ``full`` and ``p_turn``; 600 or more are advised)."""
    if len(closes) < PERIOD + 1:
        return BollingerBreathReading()
    r = bollinger_breath_series(opens, closes, rank_bars)
    return BollingerBreathReading(*(int(r["kind"][-1]), int(r["age"][-1])), *(float(r[k][-1]) for k in ("width", "full", "b", "p_turn")), int(r["agree"][-1]))
