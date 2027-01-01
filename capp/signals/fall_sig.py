"""FallSig: SELL after a very large red M15 candle, out by the clock (V1-T237; not MQ4). Sell only, yen pairs. NOT wired.

  WHEN   the closed candle is red, its body >= ``body_atr`` (2.5) x the mean range of the 21 candles before it
         and >= ``body_cost`` (15) x the round-turn cost: small moves only pay the cost
  SIDE   SELL. Yen pairs fall harder than they rise (bigger red bodies, not longer red runs); after a large green candle a buy earns nothing,
         and betting against a very long candle loses (V1-T228, V1-T235), so there is no BUY
  OUT    ``hold`` (4) candles = 1 h after the entry, by the clock. No exit on feeble candles or an early bad start: neither helped (V1-T230, V1-T233)
  No entry on candles that start New York 15:00–19:00 (rollover spreads), nor within ``wait`` (6) candles of the last entry signal. An opposite reading
  does not exist, so an open position is only ever closed by the clock. There is no loss cut: single losses can be large (see V1-T237).

Feed closed M15 candles in pips, oldest → newest.

Evidence (V1-T235 … V1-T237), net pips a trade: USDJPY 2018–20 +3.0, 2021–26 +2.2, EURJPY +2.3 (settings chosen here); unseen GBPJPY +0.4,
AUDJPY +3.2, pooled t 0.6 and nothing left without the five best days. The sign is right everywhere, the size is NOT confirmed. Worst single
trades −58 … −196 p. A candidate to watch, not a proven edge.
V1-T239: the gain sits in a few panic days (five sets together: nothing left without the five best days) and no loss rule passed; a stop at
one usual range bounds a trade near −40 p for about 1 p a trade.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from csys.ctypes import SIG

_NY = ZoneInfo("America/New_York")
RANGE_N, TF_S = 21, 900


@dataclass
class FallSigReading:
    sig: SIG          # market reading: SELL / NOSIG
    action: SIG       # for the open side: SELL when flat, CLOSE when the clock is up, else NOSIG
    size: float       # signed body over the mean range before it (−3 = a red body of three usual ranges)
    atr: float        # mean range of the 21 candles before, pips
    zone: str         # "warmup" / "rollover" / "small" / "cheap" (big for its size, small against the cost) / "wait" / "trade"


class FallSig:
    """One instance per symbol; ``update`` once per closed M15 candle (``ts`` = candle start, epoch seconds UTC; prices and cost in pips)."""

    def __init__(self, cost: float, body_atr: float = 2.5, body_cost: float = 15.0, hold: int = 4, wait: int = 6) -> None:
        if cost <= 0 or body_atr <= 0 or body_cost < 0 or hold < 1 or wait < 0:
            raise ValueError("cost > 0, body_atr > 0, body_cost >= 0, hold >= 1, wait >= 0")
        self.cost, self.body_atr, self.body_cost, self.hold, self.wait = cost, body_atr, body_cost, hold, wait
        self._rng: deque = deque(maxlen=RANGE_N)      # (ts, range) of the candles before
        self._since = 10 ** 9                         # candles since the last SELL reading
        self._held = 0

    def update(self, ts: int, open_: float, high: float, low: float, close: float, position_side: SIG = SIG.NOSIG,
               cost: float | None = None) -> FallSigReading:
        """``cost``: this moment's round-turn cost in pips when it is known (live spread); default the constructor's."""
        cost = self.cost if cost is None else cost
        body, self._since = close - open_, self._since + 1
        warm = len(self._rng) == RANGE_N and ts - self._rng[0][0] <= (RANGE_N + 4) * TF_S     # a weekend gap starts the ruler anew
        atr = sum(r for _, r in self._rng) / RANGE_N if warm else float("nan")
        self._rng.append((ts, high - low))
        sig, zone = SIG.NOSIG, "small"
        if not warm:
            zone = "warmup"
        elif datetime.fromtimestamp(ts, timezone.utc).astimezone(_NY).hour in (15, 16, 17, 18):
            zone = "rollover"
        elif -body >= self.body_atr * atr:
            if -body < self.body_cost * cost:
                zone = "cheap"
            elif self._since <= self.wait:
                zone = "wait"
            else:
                sig, zone, self._since = SIG.SELL, "trade", 0
        size = body / atr if warm and atr > 0 else float("nan")
        if position_side in (SIG.BUY, SIG.SELL):
            self._held += 1
            return FallSigReading(sig, SIG.CLOSE if self._held >= self.hold else SIG.NOSIG, size, atr, zone)
        self._held = 0
        return FallSigReading(sig, sig, size, atr, zone)


fallSIG = FallSig     # camelCase alias (project style)
