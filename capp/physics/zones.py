"""Zones: nested price zones for the terrain view (TASK 164 / V1-T210).

The question: between which highs and lows does the recent market sway, and which level comes next if it breaks out?

Construction (closed bars, oldest → newest, causal, all distances in pips):
  U        the unit: average high-low range of one work window (EMA over ``unit_windows`` windows). The work window is a
           time, not a candle count: M1 1 day … D1 4 weeks (``ZONE_WINDOW_DAYS``).
  pivots   the maxima / minima: a zigzag on highs / lows; a turn counts once price came back by ``swing`` x U. So a pivot
           is known late, by that distance.
  ceilings the pivot highs that no close has broken since; floors the unbroken pivot lows. Going back in time each older
           ceiling is higher and each older floor lower (a lower one would have been broken on the way), so the zones are
           nested by construction: the newest is the narrowest, the oldest the broadest. No window has to be chosen.
  merge    a pivot within ``tol`` x U of a level is the same level touched again (``touches``); the level is then a band
           ``inner`` … ``outer``.
  break    a close beyond ``outer`` by ``buffer`` x U removes the level; the next older one becomes the zone's edge.
  memory   levels not touched for ``memory`` windows are forgotten. A missing edge (nan) = open air on that side.

Reading per bar: floor / ceiling of the present zone, width in U, place in it (0 floor … 1 ceiling), and the event:
  touch  +1 the ceiling band is reached, −1 the floor band (once per visit: re-armed after price left by swing / 2 x U)
  broke  +1 a ceiling was broken by this close, −1 a floor
The lists ``ceilings`` / ``floors`` hold the whole ladder, nearest first via ``ladder()``.

TurnZones (user, 2026-12-29) is the other reading: regions price came to several times and went back from, with the count of
turns as their rank, broken since or not. They advise (no BUY into a strong resistance), they never close a trade.

A zone says where to look again, not what happens there: see the V1-T210 results. Not wired.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, replace

import numpy as np

ZONE_WINDOW_DAYS = {1: 1, 2: 1, 3: 1, 4: 2, 5: 2, 15: 3, 30: 4, 60: 5, 240: 10, 1440: 20}      # timeframe in minutes → trading days


def zone_window_bars(tf_minutes: int) -> int:
    """Bars in one work window of a timeframe."""
    return max(5, int(round(ZONE_WINDOW_DAYS[tf_minutes] * 1440 / tf_minutes)))


@dataclass
class Level:
    outer: float            # the far edge of the band (highest pivot of a ceiling, lowest of a floor)
    inner: float            # the near edge
    first: int              # bar of the first pivot
    last: int               # bar of the last pivot
    touches: int = 1


@dataclass
class ZoneReading:
    floor: float = math.nan
    ceiling: float = math.nan
    unit: float = math.nan
    width: float = math.nan       # in U
    place: float = math.nan       # 0 at the floor … 1 at the ceiling
    touch: int = 0
    broke: int = 0


class Zones:
    """Streaming nested zones over closed bars. Feed prices in pips."""

    def __init__(self, window_bars: int, swing: float = 0.25, tol: float = 0.05, buffer: float = 0.05,
                 memory: float = 20.0, unit_windows: float = 5.0) -> None:
        if window_bars < 5 or swing <= 0 or tol < 0 or buffer < 0 or memory <= 0 or unit_windows <= 0:
            raise ValueError("window_bars >= 5, swing / memory / unit_windows > 0, tol / buffer >= 0")
        self.window, self.swing, self.tol, self.buffer = window_bars, swing, tol, buffer
        self.keep = int(memory * window_bars)
        self._a = 1.0 / (unit_windows * window_bars)
        self._hi: deque = deque()     # rolling max / min of the window
        self._lo: deque = deque()
        self.unit = math.nan
        self.n = 0
        self._dir, self._ext, self._ext_n = 0, math.nan, 0
        self.ceilings: list = []      # oldest and highest first; the last one is the present zone's edge
        self.floors: list = []
        self._armed_c = self._armed_f = True

    def _pivot(self, levels: list, price: float, at: int, s: int) -> None:
        """Add a pivot; s = +1 ceiling, −1 floor."""
        tol = self.tol * self.unit
        lev = None
        while levels and s * (levels[-1].outer - price) <= tol:       # same level again, or a wick went past it
            old = levels.pop()
            if s * (price - old.outer) <= tol:
                if lev is None:
                    lev = Level(price, price, old.first, at)
                lev.outer = s * max(s * lev.outer, s * old.outer)
                lev.inner = s * min(s * lev.inner, s * old.inner)
                lev.first = min(lev.first, old.first)
                lev.touches += old.touches
        levels.append(lev or Level(price, price, at, at))

    def update(self, high: float, low: float, close: float) -> ZoneReading:
        n, w = self.n, self.window
        self.n += 1
        hi, lo = self._hi, self._lo
        while hi and hi[-1][1] <= high:
            hi.pop()
        hi.append((n, high))
        if hi[0][0] <= n - w:
            hi.popleft()
        while lo and lo[-1][1] >= low:
            lo.pop()
        lo.append((n, low))
        if lo[0][0] <= n - w:
            lo.popleft()
        if n < w - 1:
            return ZoneReading()
        rng = hi[0][1] - lo[0][1]
        self.unit = u = rng if math.isnan(self.unit) else self.unit + self._a * (rng - self.unit)
        if u <= 0:
            return ZoneReading()
        sw = self.swing * u
        c, f = self.ceilings, self.floors
        r = ZoneReading(unit=u)

        # events against the zone as it stood before this bar
        if c:
            if high >= c[-1].inner:
                if self._armed_c:
                    r.touch, self._armed_c = 1, False
            elif close <= c[-1].inner - 0.5 * sw:
                self._armed_c = True
        if f:
            if low <= f[-1].inner:
                if self._armed_f:
                    r.touch, self._armed_f = -1, False
            elif close >= f[-1].inner + 0.5 * sw:
                self._armed_f = True
        buf = self.buffer * u
        while c and close > c[-1].outer + buf:
            c.pop()
            r.broke, self._armed_c = 1, True
        while f and close < f[-1].outer - buf:
            f.pop()
            r.broke, self._armed_f = -1, True
        while c and c[0].last < n - self.keep:
            c.pop(0)
        while f and f[0].last < n - self.keep:
            f.pop(0)

        # zigzag: the next confirmed maximum / minimum
        if self._dir == 0:
            self._dir, self._ext, self._ext_n = (1, high, n) if close >= 0.5 * (hi[0][1] + lo[0][1]) else (-1, low, n)
        elif self._dir > 0:
            if high > self._ext:
                self._ext, self._ext_n = high, n
            elif low <= self._ext - sw:
                self._pivot(c, self._ext, self._ext_n, 1)
                self._dir, self._ext, self._ext_n, self._armed_c = -1, low, n, True
        else:
            if low < self._ext:
                self._ext, self._ext_n = low, n
            elif high >= self._ext + sw:
                self._pivot(f, self._ext, self._ext_n, -1)
                self._dir, self._ext, self._ext_n, self._armed_f = 1, high, n, True

        if c:
            r.ceiling = c[-1].outer
        if f:
            r.floor = f[-1].outer
        if c and f:
            d = r.ceiling - r.floor
            if d > 0:
                r.width, r.place = d / u, (close - r.floor) / d
        return r

    def ladder(self) -> tuple:
        """(ceilings, floors), nearest (newest, narrowest) first."""
        return self.ceilings[::-1], self.floors[::-1]


def zone_series(high, low, close, window_bars: int, **kw) -> dict:
    """The class over whole arrays: floor, ceiling, next floor / ceiling behind them, unit, touch, broke, touches of the edges."""
    z = Zones(window_bars, **kw)
    n = len(close)
    out = np.full((n, 5), np.nan)
    ev = np.zeros((n, 4), dtype=np.int16)
    for i, (h, l, c) in enumerate(zip(np.asarray(high).tolist(), np.asarray(low).tolist(), np.asarray(close).tolist())):
        r = z.update(h, l, c)
        C, F = z.ceilings, z.floors
        out[i] = (r.floor, r.ceiling, F[-2].outer if len(F) > 1 else math.nan, C[-2].outer if len(C) > 1 else math.nan, r.unit)
        ev[i] = (r.touch, r.broke, F[-1].touches if F else 0, C[-1].touches if C else 0)
    names = ("floor", "ceiling", "floor2", "ceiling2", "unit")
    d = {k: out[:, j] for j, k in enumerate(names)}
    d.update({k: ev[:, j] for j, k in enumerate(("touch", "broke", "floor_touches", "ceiling_touches"))})
    return d


def zone_legs(high, low, unit, swing: float = 0.125) -> np.ndarray:
    """Swings of a zigzag (reversal swing x U): rows of (start price, end price, +1 up / -1 down, bar that confirmed the end)."""
    d, ext, prev, out = 1, 0.0, None, []
    for i, (h, l, u) in enumerate(zip(np.asarray(high).tolist(), np.asarray(low).tolist(), np.asarray(unit).tolist())):
        if u != u:
            continue
        if prev is None:
            prev, ext = l, h
        elif d > 0:
            if h > ext:
                ext = h
            elif l <= ext - swing * u:
                out.append((prev, ext, 1, i)); prev, ext, d = ext, l, -1
        elif l < ext:
            ext = l
        elif h >= ext + swing * u:
            out.append((prev, ext, -1, i)); prev, ext, d = ext, h, 1
    return np.array(out, dtype=float).reshape(-1, 4)


@dataclass(frozen=True)
class TurnZone:
    side: int               # +1 resistance (price turned down from it), -1 support
    low: float
    high: float
    turns: int              # swings that ended inside: price came and went back
    runs: int               # swings of the same direction that ran through it
    strong: bool = False    # 4+ turns, at least as many as runs, and no fewer than the median zone of the moment


class TurnZones:
    """Regions ranked by how often price turned back there over the last ``memory`` work windows. Prices in pips.

    A zone is the band (at most ``width`` x U) that holds the most turns; the next one is sought outside it and ``gap`` x U
    around it, down to ``least`` turns. ``at(row)`` uses closed bars up to that row only."""

    def __init__(self, high, low, close, window_bars: int, memory: float = 20.0, width: float = 0.10, gap: float = 0.10,
                 least: int = 3) -> None:
        self.unit = zone_series(high, low, close, window_bars)["unit"]
        self.legs = zone_legs(high, low, self.unit)
        self.keep = int(memory * window_bars)
        self.width, self.gap, self.least = width, gap, least
        self._key, self._zones = None, []

    def at(self, row: int) -> list:
        """All zones known at the close of a bar."""
        a, b = np.searchsorted(self.legs[:, 3], [row - self.keep, row + 1])
        if (a, b) != self._key:
            self._key, self._zones = (a, b), []
            if b > a:
                g, u = self.legs[a:b], self.unit[int(self.legs[b - 1, 3])]
                z = self._rank(g[g[:, 2] > 0], 1, u) + self._rank(g[g[:, 2] < 0], -1, u)
                mid = np.median([q.turns for q in z]) if z else 0
                self._zones = [replace(q, strong=bool(q.turns >= max(4, q.runs, mid))) for q in z]
        return self._zones

    def _rank(self, legs, side, u) -> list:
        out, x = [], np.sort(legs[:, 1])
        begin, end = side * legs[:, 0], side * legs[:, 1]
        while x.size:
            count = np.searchsorted(x, x + self.width * u, side="right") - np.arange(x.size)
            k = int(count.argmax())
            if count[k] < self.least:
                break
            lo, hi = x[k], x[k + count[k] - 1]
            near, far = min(side * lo, side * hi), max(side * lo, side * hi)
            out.append(TurnZone(side, float(lo), float(hi), int(count[k]), int(((begin < near) & (end > far)).sum())))
            x = x[(x < lo - self.gap * u) | (x > hi + self.gap * u)]
        return out

    def near(self, row: int, price: float, reach: float = 1.0, top: int = 3) -> list:
        """The ``top`` highest-ranked resistances not below the price and supports not above it, within reach x U."""
        out = []
        for side in (1, -1):
            z = [q for q in self.at(row) if q.side == side and side * ((q.high if side > 0 else q.low) - price) >= 0
                 and side * ((q.low if side > 0 else q.high) - price) <= reach * self.unit[row]]
            out += sorted(z, key=lambda q: -q.turns)[:top]
        return out

    def ahead(self, row: int, price: float, side: int, reach: float = 0.05):
        """The strongest zone a trade of this side runs into at once (price inside it or within reach x U), or None."""
        z = [q for q in self.near(row, price) if q.side == side and side * ((q.low if side > 0 else q.high) - price) <= reach * self.unit[row]]
        return max(z, key=lambda q: (q.strong, q.turns), default=None)
