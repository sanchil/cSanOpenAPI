"""RVOL and tick pressure from a spot stream (bid/ask updates).

Per closed bar it produces:
  ticks     number of price updates in the bar (tick volume)
  rvol      ticks / mean ticks for the same time-of-day slot over past days
  pressure  (up - down) / (up + down) of mid-price changes, in [-1, +1]
  eff       bar range in ATR units per 100 ticks (effort vs result), optional

Feed it with on_spot(ts_ms, bid, ask). cTrader spot events can carry only one
side (bid OR ask) and prices as integers scaled by 1e5, so pass real prices
(raw / 100000) and use None for a missing side.
"""
from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Callable, Optional


@dataclass
class BarStats:
    start_ms: int
    ticks: int
    up: int
    down: int
    high: float
    low: float
    rvol: float          # nan until enough history for this slot
    pressure: float      # nan if no up/down ticks
    pressure_ema: float  # smoothed across bars


class TickVolumeTracker:
    def __init__(
        self,
        bar_ms: int = 60_000,
        slot_ms: int = 5 * 60_000,   # time-of-day bucket for RVOL baseline
        days: int = 10,              # history depth per slot
        min_days: int = 3,           # need this many days before RVOL is valid
        ema_bars: int = 5,
        on_bar: Optional[Callable[[BarStats], None]] = None,
    ):
        self.bar_ms, self.slot_ms = bar_ms, slot_ms
        self.min_days = min_days
        self.alpha = 2.0 / (ema_bars + 1)
        self.on_bar = on_bar
        # slot index -> last N days of per-bar tick counts (averaged per bar)
        self._hist = defaultdict(lambda: deque(maxlen=days))
        self._bar_start = None
        self._bid = self._ask = None
        self._last_mid = None
        self._reset_bar()
        self._ema = float("nan")
        self._slot_acc = {}  # (day, slot) -> [ticks_sum, bars]

    def _reset_bar(self):
        self._ticks = self._up = self._down = 0
        self._hi, self._lo = float("-inf"), float("inf")

    def _slot(self, ts_ms: int) -> int:
        return (ts_ms % 86_400_000) // self.slot_ms

    def on_spot(self, ts_ms: int, bid: Optional[float], ask: Optional[float]):
        if bid is not None:
            self._bid = bid
        if ask is not None:
            self._ask = ask
        if self._bid is None or self._ask is None:
            return
        start = ts_ms - ts_ms % self.bar_ms
        if self._bar_start is None:
            self._bar_start = start
        while start > self._bar_start:          # close bar(s), incl. empty gaps
            self._close_bar()
            self._bar_start += self.bar_ms
        mid = 0.5 * (self._bid + self._ask)
        self._ticks += 1
        self._hi, self._lo = max(self._hi, mid), min(self._lo, mid)
        if self._last_mid is not None:          # tick rule on the mid price
            if mid > self._last_mid:
                self._up += 1
            elif mid < self._last_mid:
                self._down += 1                 # unchanged mid: no direction
        self._last_mid = mid

    def _close_bar(self):
        t = self._ticks
        slot = self._slot(self._bar_start)
        day = self._bar_start // 86_400_000
        hist = self._hist[slot]

        rvol = float("nan")
        if len(hist) >= self.min_days:
            base = sum(m for _, m in hist) / len(hist)
            if base > 0:
                rvol = t / base

        # accumulate today's mean ticks-per-bar for this slot, store at rollover
        acc = self._slot_acc.setdefault((day, slot), [0, 0])
        acc[0] += t
        acc[1] += 1
        for (d, s), (tot, n) in list(self._slot_acc.items()):
            if d < day or (d == day and s < slot):   # slot finished
                self._hist[s].append((d, tot / n))
                del self._slot_acc[(d, s)]

        d = self._up + self._down
        pressure = (self._up - self._down) / d if d else float("nan")
        if pressure == pressure:
            self._ema = pressure if self._ema != self._ema else (
                self.alpha * pressure + (1 - self.alpha) * self._ema)

        if self.on_bar:
            self.on_bar(BarStats(self._bar_start, t, self._up, self._down,
                                 self._hi if t else float("nan"),
                                 self._lo if t else float("nan"),
                                 rvol, pressure, self._ema))
        self._reset_bar()


if __name__ == "__main__":      # synthetic self-test
    import random
    random.seed(1)
    out = []
    tr = TickVolumeTracker(days=5, min_days=2, on_bar=out.append)
    price, ts = 160.0, 0
    for day in range(4):
        for minute in range(24 * 60):
            busy = 3 if 13 * 60 <= minute < 14 * 60 else 1     # busy hour
            if day == 3 and minute == 13 * 60 + 30:
                busy = 10                                       # spike
            for _ in range(random.randint(5, 10) * busy):
                drift = 0.0002 if (day == 3 and minute == 600) else 0.0
                price += random.gauss(drift, 0.002)
                ts += 60_000 // (8 * busy)
                tr.on_spot(day * 86_400_000 + minute * 60_000
                           + random.randint(0, 59_999), price - .001, price + .001)
    last = [b for b in out if b.start_ms // 86_400_000 == 3 and b.rvol == b.rvol]
    print("bars with rvol on day 4:", len(last))
    print("max rvol:", round(max(b.rvol for b in last), 2))
    print("median rvol:", round(sorted(b.rvol for b in last)[len(last) // 2], 2))