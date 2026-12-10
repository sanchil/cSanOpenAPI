"""
Causal oracle trend signal (TASK 93 / V1-T105; not MQ4).

Idea (user, TASK 93): the hindsight ceiling ``oracle_max_profit`` (V1-T104)
trades every move larger than the cost. A bot cannot see the future, but it
can run the same dynamic programme *forward* on the bars it has seen and ask:
"if the series ended now, would the best trader be long or short?". That
answer uses only closed bars, so it is a live signal.

Forward programme, per closed bar t (closes and ATR in pips):
    d = close[t] − close[t−1]
    L += d ; S −= d                 best value of a path ending long / short
    F  = max(F, L, S)               best value ending flat (close now)
    L  = max(L, F − h) ; S = max(S, F − h)    open now, paying h
with h = k × ATR pips (k = "prominence", as in ``zigzag_profit``). L − S
lies in [−h, +h]: it moves with the price and saturates at ±h. The side is
BUY once L − S >= θ·h, SELL once S − L >= θ·h, otherwise the previous side
is kept (hysteresis). With θ = 1 the side flips when price has reversed
about h from the running extreme: the signal is a causal zigzag of threshold
k × ATR (V1-T105 measured trade counts equal to the hindsight zigzag legs).

What it is not: it is not the oracle. The oracle earns by knowing the
future turning point; the causal version learns about a turn only h pips
after it, so each leg loses ~h on entry and ~h on exit. On a random walk
that gap equals the whole profit (V1-T105: gross ≈ 0 on M1–H1).

Stateful, O(1) per bar, market-bound: rebuild it from the history seed
(no persistence needed). Not wired into T_SIG or a strategy yet.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, List

from csys.ctypes import SIG


@dataclass(frozen=True)
class OracleTrendReading:
    side: SIG          # BUY / SELL, NOSIG until the first side is confirmed
    edge: float        # (L − S) / h in [−1, +1]: +1 = long fully confirmed
    h: float           # threshold used on this bar, pips


class OracleTrendSig:
    """Forward oracle side with prominence h = k × ATR (pips)."""

    def __init__(self, k: float = 2.0, theta: float = 1.0) -> None:
        if k <= 0 or not 0 < theta <= 1:
            raise ValueError("k must be > 0 and 0 < theta <= 1")
        self.k = float(k)
        self.theta = float(theta)
        self.reset()

    def reset(self) -> None:
        self._prev = None
        self._l = self._s = 0.0          # relative to F (F kept at 0)
        self.side = SIG.NOSIG

    def update(self, close_pips: float, atr_pips: float) -> OracleTrendReading:
        """Feed one closed bar (close and ATR in pips); returns the reading."""
        h = self.k * float(atr_pips)
        if self._prev is None or h <= 0:
            self._prev = float(close_pips)
            return OracleTrendReading(self.side, 0.0, h)
        d = float(close_pips) - self._prev
        self._prev = float(close_pips)
        l, s = self._l + d, self._s - d
        f = max(0.0, l, s)
        l, s = max(l, f - h), max(s, f - h)
        self._l, self._s = l - f, s - f
        gap = self._l - self._s
        if gap >= self.theta * h:
            self.side = SIG.BUY
        elif -gap >= self.theta * h:
            self.side = SIG.SELL
        return OracleTrendReading(self.side, max(-1.0, min(1.0, gap / h)), h)


def oracle_trend_sides(closes_pips: Iterable[float], atr_pips: Iterable[float],
                       k: float = 2.0, theta: float = 1.0) -> List[SIG]:
    """Batch form: the side after each bar (oldest → newest)."""
    sig = OracleTrendSig(k, theta)
    return [sig.update(c, a).side for c, a in zip(closes_pips, atr_pips)]


oracleTrendSIG = OracleTrendSig
