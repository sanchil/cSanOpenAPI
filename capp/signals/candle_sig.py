"""CandleSig, the first signal of the raider family: tradability gate + push side + clock (V1-T219; not MQ4). Read minute by minute (t0 of the M5 candle). NOT wired.

  WHEN   live_tradability (capp/physics/candle_dynamism.py, static + dynamic) >= ``gate`` (0.78 = the liveliest 5 % of USDJPY minutes)
  SIDE   push = move of the last 15 minutes over its usual size now; |push| >= ``push_min`` (3) → go WITH the push
  OUT    ``hold_min`` (60) minutes after the entry, by the clock. Sensors / the hand may leave earlier; every earlier exit tested earned less
         or did no better than a random exit (V1-T219 / V1-T220).
  No entries New York 15:00–19:00 (rollover spreads). One position; an opposite reading does not close.

Usual size: RMS one-minute move of the same quarter hour (New York time) over the last 20 days, at least 8, today left out, times the
level of the last 4 h. Feed closed M1 bars in pips, oldest → newest, starting >= 20 trading days back; NaN / NOSIG until warm.

Evidence (V1-T219), M1 bars, net of cost, clock 60: USDJPY 2021–26 573 trades, +2.9 p each (t 1.6), every year positive (2021: 2 trades),
nearby settings positive too; but the ten best trades earn more than the total and the rule was picked with these years in view. NOT
confirmed elsewhere: EURUSD 2024–26 −2.0 p a trade, and the untouched USDJPY 2018–20 M15 candles hold too few such moments. A candidate
to watch, not a proven edge.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import numpy as np

from csys.ctypes import SIG
from capp.physics.candle_dynamism import live_tradability

_NY = ZoneInfo("America/New_York")
_NAN = float("nan")
K, ATR_N, LEVEL_N, PUSH_N, DAYS, MIN_DAYS, GAP_S = 5, 21, 240, 15, 20, 8, 300


@dataclass
class CandleSigReading:
    sig: SIG            # market reading (BUY / SELL / NOSIG)
    action: SIG         # for the open side: BUY / SELL when flat, CLOSE when the clock is up, else NOSIG
    tradability: float  # P(|next 15 minutes| >= 3 × cost)
    push: float         # signed, in usual 15-minute moves
    atr: float          # ATR of closed M5 candles, pips
    zone: str           # "warmup" / "rollover" / "quiet" / "no_push" / "trade"


class CandleSig:
    """One instance per symbol; ``update`` once per closed M1 bar (``ts`` = bar start, epoch seconds UTC; prices in pips)."""

    def __init__(self, cost: float, gate: float = 0.78, push_min: float = 3.0, hold_min: int = 60) -> None:
        if cost <= 0 or not 0 < gate < 1 or push_min <= 0 or hold_min < 1:
            raise ValueError("cost > 0, 0 < gate < 1, push_min > 0, hold_min >= 1")
        self.cost, self.gate, self.push_min, self.hold_min = cost, gate, push_min, hold_min
        self._days: deque = deque(maxlen=DAYS)          # per finished day: {quarter: mean squared minute move}
        self._day, self._acc = None, {}                 # today: {quarter: [sum, n]}
        self._usual = {}
        self._r: deque = deque(maxlen=LEVEL_N)          # (r², usual²)
        self._push: deque = deque(maxlen=PUSH_N)
        self._bars: deque = deque(maxlen=K)             # (high, low)
        self._cr: deque = deque(maxlen=ATR_N)
        self._closed: deque = deque(maxlen=K + 1)       # (atr, minute range) as of each bar
        self._last = None                               # (ts, close)
        self._held = 0

    def _new_day(self, day) -> None:
        if self._day is not None:
            self._days.append({q: s / n for q, (s, n) in self._acc.items()})
        self._day, self._acc, u = day, {}, {}
        for d in self._days:
            for q, v in d.items():
                u.setdefault(q, []).append(v)
        self._usual = {q: sum(v) / len(v) for q, v in u.items() if len(v) >= MIN_DAYS}

    def update(self, ts: int, high: float, low: float, close: float, position_side: SIG = SIG.NOSIG) -> CandleSigReading:
        ny = datetime.fromtimestamp(ts, timezone.utc).astimezone(_NY)
        q, m5, m15 = ny.hour * 4 + ny.minute // 15, ts // 60 % K, ts // 60 % 15
        if ny.date() != self._day:
            self._new_day(ny.date())
        r = close - self._last[1] if self._last and ts - self._last[0] <= GAP_S else 0.0
        self._last = (ts, close)
        a = self._acc.setdefault(q, [0.0, 0])
        a[0] += r * r
        a[1] += 1
        now, nxt = self._usual.get(q, _NAN), self._usual.get((q + 1) % 96, _NAN)
        self._r.append((r * r, now))
        self._push.append(r)
        self._bars.append((high, low))
        # closed candles: the state as of the last minute before the live candle
        atr, mr = self._closed[-(m5 + 1)] if len(self._closed) >= m5 + 1 else (_NAN, _NAN)
        if m5 == K - 1 and len(self._bars) == K:
            self._cr.append(max(b[0] for b in self._bars) - min(b[1] for b in self._bars))
        self._closed.append((sum(self._cr) / ATR_N if len(self._cr) == ATR_N else _NAN,
                             sum(h - l for h, l in self._bars) / K if len(self._bars) == K else _NAN))
        p = push = _NAN
        if len(self._r) == LEVEL_N:
            x = np.asarray(self._r)
            base = x[:, 1].mean()
            if base > 0:
                level = math.sqrt(x[:, 0].mean() / base)
                usual = math.sqrt((now * (14 - m15) + nxt * (m15 + 1)) / 15)
                live = [h - l for h, l in list(self._bars)[-(m5 + 1):]]
                p = float(live_tradability(atr, mr, usual, level, sum(live) / len(live), self.cost))
                push = sum(self._push) / (max(math.sqrt(now) * level, 0.05) * math.sqrt(PUSH_N))
        sig, zone = SIG.NOSIG, "quiet"
        if not (p == p and push == push):
            zone = "warmup"
        elif ny.hour in (15, 16, 17, 18):
            zone = "rollover"
        elif p >= self.gate:
            zone = "no_push"
            if abs(push) >= self.push_min:
                sig, zone = (SIG.BUY if push > 0 else SIG.SELL), "trade"
        if position_side in (SIG.BUY, SIG.SELL):
            self._held += 1
            return CandleSigReading(sig, SIG.CLOSE if self._held >= self.hold_min else SIG.NOSIG, p, push, atr, zone)
        self._held = 0
        return CandleSigReading(sig, sig, p, push, atr, zone)


candleSIG = CandleSig     # camelCase alias (project style)
