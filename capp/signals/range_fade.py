"""RangeFadeSig: buy the floor and sell the ceiling of a proven sideways range (V1-T200, not MQ4).

The user's manual reading (2026-12-26): on short noisy frames there is mostly no trend, price sways sideways between
support and resistance, and catching that repeat motion keeps the trade on the right side. What each part becomes:

  floor / ceiling  mean of the last ``touches`` troughs / peaks of a causal zigzag (extremes on high / low, confirmed by
                   a close ``zz_k`` × ATR away); W = ceiling − floor
  repeats          the peaks agree within ``tol`` × W, and so do the troughs; the oldest is <= ``max_age`` bars back
  width            W >= ``min_width`` pips (the test used 5 × the round-turn cost)
  sideways now     SMMA(50) moved <= ``flat`` × W over 50 bars (0 = off)
  intact           no close beyond floor / ceiling by more than ``brk`` × W since the oldest pivot
  entry            the bar's low is within ``edge`` × W of the floor and it closes in the lower 40 % of the range → BUY;
                   mirror at the ceiling → SELL
  rejection        the shadow at the edge is >= 40 % of the candle and the close is in the half away from the edge
  exit             a close at ``target`` × W from the edge, or a close beyond the edge by ``brk`` × W (the break).
                   Levels are frozen at entry. The break exit is a LOSS CLOSE.

``update`` takes one closed bar in pips (price / pip size) and returns BUY / SELL / CLOSE / NOSIG. The class assumes its
signals are filled and keeps that side in ``position``; call ``flat_book()`` if the trade was closed elsewhere.

Result (V1-T200): loses after costs on USDJPY and EURUSD M1 / M5 / M15; touches of a proven edge turn no more often than
a coin would. Not wired into a strategy or profile.
"""
from __future__ import annotations

from collections import deque
from typing import Deque, Tuple

from csys.ctypes import SIG


class RangeFadeSig:
    SLOW, FLAT_BARS, ATR = 50, 50, 21

    def __init__(self, min_width: float, zz_k: float = 3.0, touches: int = 2, tol: float = 0.25, flat: float = 0.25,
                 rejection: bool = True, edge: float = 0.15, target: float = 0.8, brk: float = 0.15,
                 max_age: int = 600, warmup: int = 600) -> None:
        self.min_width, self.zz_k, self.touches, self.tol, self.flat = min_width, zz_k, touches, tol, flat
        self.rejection, self.edge, self.target, self.brk = rejection, edge, target, brk
        self.max_age, self.warmup = max_age, warmup
        self.n = 0                                               # closed bars seen
        self.position = 0                                        # +1 / −1 / 0
        self.floor = self.ceiling = self.width = 0.0             # levels of the open trade
        self._tr: Deque[float] = deque(maxlen=self.ATR)
        self._slow: Deque[float] = deque(maxlen=self.FLAT_BARS + 1)
        self._bars: Deque[Tuple[float, float, float]] = deque(maxlen=max_age + 2)   # high, low, close
        self._peaks: Deque[Tuple[float, int]] = deque(maxlen=touches)
        self._troughs: Deque[Tuple[float, int]] = deque(maxlen=touches)
        self._dir = 0                                            # +1 leg up, −1 leg down, 0 unknown
        self._hi, self._hi_t, self._lo, self._lo_t = float("-inf"), 0, float("inf"), 0
        self._pc = None

    def flat_book(self) -> None:
        self.position = 0

    # ------------------------------------------------------------------ one closed bar
    def update(self, o: float, h: float, l: float, c: float) -> SIG:
        t = self.n
        self.n += 1
        self._tr.append(h - l if self._pc is None else max(h - l, abs(h - self._pc), abs(l - self._pc)))
        self._pc = c
        self._slow.append(c if not self._slow else self._slow[-1] + (c - self._slow[-1]) / self.SLOW)
        self._bars.append((h, l, c))
        atr = sum(self._tr) / self.ATR if len(self._tr) == self.ATR else 0.0
        if atr <= 0:                                             # warm-up or a frozen feed
            return SIG.NOSIG
        self._zigzag(t, h, l, c, self.zz_k * atr)
        if t < self.warmup:
            return SIG.NOSIG
        if self.position:
            return self._exit(c)
        return self._entry(t, o, h, l, c)

    def _since(self, t0: int, t: int, col: int) -> list:
        """Column of the kept bars t0 … t."""
        b, k = self._bars, len(self._bars)
        return [b[i][col] for i in range(max(0, k - 1 - (t - t0)), k)]

    def _zigzag(self, t: int, h: float, l: float, c: float, rev: float) -> None:
        if self._dir >= 0 and h > self._hi:
            self._hi, self._hi_t = h, t
        if self._dir <= 0 and l < self._lo:
            self._lo, self._lo_t = l, t
        if self._dir >= 0 and self._hi - c >= rev:
            self._peaks.appendleft((self._hi, self._hi_t))
            lows = self._since(min(self._hi_t + 1, t), t, 1)
            self._lo = min(lows)
            self._lo_t = t - len(lows) + 1 + lows.index(self._lo)
            self._dir = -1
        elif self._dir <= 0 and c - self._lo >= rev:
            self._troughs.appendleft((self._lo, self._lo_t))
            highs = self._since(min(self._lo_t + 1, t), t, 0)
            self._hi = max(highs)
            self._hi_t = t - len(highs) + 1 + highs.index(self._hi)
            self._dir = 1

    def _exit(self, c: float) -> SIG:
        depth = c - self.floor if self.position > 0 else self.ceiling - c    # distance from the entry edge
        if depth >= self.target * self.width or depth < -self.brk * self.width:
            self.position = 0
            return SIG.CLOSE
        return SIG.NOSIG

    def _entry(self, t: int, o: float, h: float, l: float, c: float) -> SIG:
        m = self.touches
        if len(self._peaks) < m or len(self._troughs) < m:
            return SIG.NOSIG
        pk, tr = [p for p, _ in self._peaks], [p for p, _ in self._troughs]
        ceil, floor = sum(pk) / m, sum(tr) / m
        w = ceil - floor
        old = min(b for _, b in (*self._peaks, *self._troughs))
        if w < self.min_width or w <= 0 or t - old > self.max_age:
            return SIG.NOSIG
        if max(pk) - min(pk) > self.tol * w or max(tr) - min(tr) > self.tol * w:
            return SIG.NOSIG
        if l <= floor + self.edge * w and floor - self.brk * w <= c < floor + 0.4 * w:
            side, shadow, away = 1, min(o, c) - l, c - l
        elif h >= ceil - self.edge * w and ceil - 0.4 * w < c <= ceil + self.brk * w:
            side, shadow, away = -1, h - max(o, c), h - c
        else:
            return SIG.NOSIG
        if self.flat > 0 and (len(self._slow) <= self.FLAT_BARS or abs(self._slow[-1] - self._slow[0]) > self.flat * w):
            return SIG.NOSIG
        if self.rejection and (h <= l or shadow < 0.4 * (h - l) or away < 0.5 * (h - l)):
            return SIG.NOSIG
        closes = self._since(old, t, 2)
        if max(closes) > ceil + self.brk * w or min(closes) < floor - self.brk * w:
            return SIG.NOSIG
        self.position, self.floor, self.ceiling, self.width = side, floor, ceil, w
        return SIG.BUY if side > 0 else SIG.SELL
