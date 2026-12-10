"""
Causal zigzag signal ``zig_zag_sig`` (TASK 94 / V1-T106; not MQ4).

Streaming form of the hindsight metric ``zigzag_profit`` (V1-T104): a
pivot is confirmed once price reverses from the running extreme by at
least k × ATR (ATR in pips at the extreme's bar). After a confirmed trough
the leg in progress is up (side BUY); after a confirmed peak it is down
(SELL). The pivots are the ones ``zigzag_profit`` uses, but known only at
confirmation, k × ATR after the turn (the causal lag; V1-T105).

Besides the side it reports where price is in the leg, so it can act as a
filter or sensor input (TASK 94):
  pivot       price of the last confirmed pivot (pips)
  bars        closed bars since the pivot's own bar (confirmation comes later)
  ext_atr     signed move from the pivot in ATR, + = in the leg's direction
  legs        confirmed pivots so far

Same turns as OracleTrendSig (capp/signals/oracle_trend.py, the forward
oracle programme with θ = 1): the two flip within a few % of each other.
ZigZagSig adds the leg position; OracleTrendSig adds a graded edge.
Stateful, O(1) per bar, market-bound (rebuild from the history seed).
The loop mirrors capp.physics.metrics.zigzag_profit (L2 cannot import L3,
so the batch metric keeps its own copy; keep the two in step).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List, Optional

from csys.ctypes import SIG

_NAN = float("nan")


@dataclass(frozen=True)
class ZigZagReading:
    side: SIG          # BUY (leg up) / SELL (leg down) / NOSIG before the first pivot
    pivot: float       # last confirmed pivot, pips (NaN before the first)
    bars: int          # closed bars since the pivot's own bar
    ext_atr: float     # signed move from the pivot / ATR (+ = with the leg)
    legs: int          # pivots confirmed so far


class ZigZagSig:
    """Causal zigzag with prominence k × ATR (closes and ATR in pips)."""

    def __init__(self, k: float = 2.0) -> None:
        if k <= 0:
            raise ValueError("k must be > 0")
        self.k = float(k)
        self.reset()

    def reset(self) -> None:
        self._n = 0
        self._hi = self._lo = _NAN
        self._hi_a = self._lo_a = _NAN      # ATR at the extremes' bars
        self._hi_n = self._lo_n = 0         # bar numbers of the extremes
        self._up: Optional[bool] = None
        self.pivot, self._pivot_n, self.legs = _NAN, 0, 0
        self.side = SIG.NOSIG

    def update(self, close_pips: float, atr_pips: float) -> ZigZagReading:
        """Feed one closed bar; returns the reading after it."""
        x, a = float(close_pips), float(atr_pips)
        self._n += 1
        if self._hi != self._hi:                  # first bar
            self._hi = self._lo = x
            self._hi_a = self._lo_a = a
            self._hi_n = self._lo_n = self._n
            return self._reading(x, a)
        if x > self._hi:
            self._hi, self._hi_a, self._hi_n = x, a, self._n
        if x < self._lo:
            self._lo, self._lo_a, self._lo_n = x, a, self._n
        if self._up is not False and self._hi - x >= self.k * self._hi_a:      # peak confirmed
            self._confirm(self._hi, self._hi_n, SIG.SELL)
            self._up, self._lo, self._lo_a, self._lo_n = False, x, a, self._n
        elif self._up is not True and x - self._lo >= self.k * self._lo_a:     # trough confirmed
            self._confirm(self._lo, self._lo_n, SIG.BUY)
            self._up, self._hi, self._hi_a, self._hi_n = True, x, a, self._n
        return self._reading(x, a)

    def _confirm(self, price: float, n: int, side: SIG) -> None:
        self.pivot, self._pivot_n, self.side = price, n, side
        self.legs += 1

    def _reading(self, x: float, a: float) -> ZigZagReading:
        if self.pivot != self.pivot:
            return ZigZagReading(self.side, _NAN, 0, _NAN, self.legs)
        d = 1.0 if self.side == SIG.BUY else -1.0
        ext = d * (x - self.pivot) / a if a > 0 else _NAN
        return ZigZagReading(self.side, self.pivot, self._n - self._pivot_n, ext, self.legs)


def zig_zag_sides(closes_pips: Iterable[float], atr_pips: Iterable[float],
                  k: float = 2.0) -> List[SIG]:
    """Batch form: the side after each bar (oldest → newest)."""
    z = ZigZagSig(k)
    return [z.update(c, a).side for c, a in zip(closes_pips, atr_pips)]


zig_zag_sig = ZigZagSig
zigZagSIG = ZigZagSig
