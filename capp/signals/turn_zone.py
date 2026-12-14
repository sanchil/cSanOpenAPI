"""
Turn-zone signal ``TurnZoneSig`` (TASK 115 follow-up / V1-T133; not MQ4).

Answers TRADE / CLOSE timing, never a direction: "is a price inflection
point (a 4-ATR zigzag turn) likely within the next few bars?" Direction is
left to other signals (user, 2026-12-12: "Trade/Close is enough, direction
can come from many other indicators").

Inputs per closed bar, all in pips except RSI: close, ATR, SD(CP) and RSI.

Pieces (all causal, O(1) per bar):
  breath   SD(CP) swings with a 10 % relative hysteresis (V1-T125): an
           inhale (SD rising) or exhale (SD falling) is known from its
           confirmation bar on. Its length is estimated as (bars to
           confirmation) + bars left, the bars left a decayed mean per breath
           kind × SD/ATR tercile (V1-T130 cuts; SD level is its strongest
           input). progress = bars since the breath's start / estimate.
  label    a causal zigzag k × ATR (``ZigZagSig``, k = 4). A bar t is labelled
           ``label_lag`` bars later: 1 if a zigzag pivot confirmed by then lies
           in (t, t + horizon]. Pivots confirmed later count as 0 (small bias).
  model    naive Bayes with exponentially decayed counts (half-life
           ``half_life`` bars, so the tables follow the market's current
           breathing; V1-T131 follow-up found little drift, so a long
           half-life is fine). Features: breath kind × progress bin,
           |RSI − 50| bin, bars since the 20-bar close extreme bin.
  output   p = P(turn in the next ``horizon`` bars), base = decayed base rate,
           lift = p / base; zone = lift >= ``zone_lift`` once ``warm``.

V1-T131: the information is real but weak (≈ 2 × the base rate in the top
10 % of bars, AUC ≈ 0.65 for the next 5 bars) and carries no direction.
Market-bound state: rebuild it from the history seed (replay feeds every bar).
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from typing import Deque, List, Optional, Tuple

from .zig_zag import ZigZagSig

_NAN = float("nan")

PROGRESS_BINS = (0.25, 0.5, 0.75, 1.0, 1.5)          # 6 bins
RSI_BINS = (5.0, 10.0, 15.0, 20.0)                     # |RSI - 50|, 5 bins
EXT_BINS = (1, 2, 4, 8)                                # bars since the 20-bar extreme, 5 bins
LEVEL_CUTS = {1: (0.78, 0.985), -1: (1.03, 1.43)}      # SD/ATR terciles (V1-T130)


def _bin(x: float, cuts) -> int:
    for i, c in enumerate(cuts):
        if x < c:
            return i
    return len(cuts)


@dataclass(frozen=True)
class TurnZoneReading:
    p: float           # P(zigzag turn in the next `horizon` bars)
    base: float        # decayed base rate
    lift: float        # p / base
    zone: bool         # lift >= zone_lift and warm
    kind: int          # +1 inhale, -1 exhale, 0 before the first breath
    progress: float    # bars since the breath's start / estimated length
    est_len: float     # estimated breath length, bars
    warm: bool         # enough labelled bars to trust p


class TurnZoneSig:
    """Causal P(price turn soon) from the breath clock, RSI and price extremity."""

    def __init__(self, zz_k: float = 4.0, horizon: int = 5, half_life: float = 10000.0,
                 zone_lift: float = 1.8, breath_rev: float = 0.10, label_lag: int = 60,
                 ext_len: int = 20, warm_bars: int = 2000) -> None:
        if horizon < 1 or label_lag <= horizon:
            raise ValueError("need 1 <= horizon < label_lag")
        self.horizon, self.label_lag, self.ext_len = int(horizon), int(label_lag), int(ext_len)
        self.zone_lift, self.breath_rev, self.warm_bars = float(zone_lift), float(breath_rev), int(warm_bars)
        self.decay = 0.5 ** (1.0 / float(half_life))
        self.zz = ZigZagSig(zz_k)
        self.reset()

    def reset(self) -> None:
        self.zz.reset()
        self._n = 0
        # breath tracker
        self._hi = self._lo = _NAN
        self._hi_n = self._lo_n = 0
        self._up: Optional[bool] = None
        self._b_start, self._b_kind, self._b_conf, self._b_lvl = 0, 0, 0, 0
        self._left = {(k, t): [0.0, 0.0] for k in (1, -1) for t in range(3)}   # decayed sum, weight
        # price extremity
        self._closes: Deque[float] = deque(maxlen=self.ext_len)
        # labels
        self._pivots: Deque[int] = deque(maxlen=64)                            # bar numbers of zz pivots
        self._pending: Deque[Tuple[int, Tuple[int, int, int]]] = deque()
        # naive Bayes decayed counts [class][feature][bin]
        nb = (12, 5, 5)
        self._cnt: List[List[List[float]]] = [[[0.0] * m for m in nb] for _ in range(2)]
        self._cls = [0.0, 0.0]
        self._labelled = 0

    # ------------------------------------------------------------------ breath
    def _breath(self, sd: float, atr: float) -> None:
        n = self._n
        if self._hi != self._hi:
            self._hi = self._lo = sd
            self._hi_n = self._lo_n = n
            return
        if sd > self._hi:
            self._hi, self._hi_n = sd, n
        if sd < self._lo:
            self._lo, self._lo_n = sd, n
        new = None
        if self._up is not False and self._hi - sd >= self.breath_rev * self._hi:
            new = (self._hi_n, -1)                    # SD peak → exhale starts
            self._up, self._lo, self._lo_n = False, sd, n
        elif self._up is not True and sd - self._lo >= self.breath_rev * self._lo:
            new = (self._lo_n, 1)                     # SD trough → inhale starts
            self._up, self._hi, self._hi_n = True, sd, n
        if new is None:
            return
        start, kind = new
        if self._b_kind:                              # the previous breath ended at `start`
            left = start - self._b_conf
            for v in self._left.values():
                v[0] *= self.decay; v[1] *= self.decay
            s = self._left[(self._b_kind, self._b_lvl)]
            s[0] += left; s[1] += 1.0
        self._b_start, self._b_kind, self._b_conf = start, kind, n
        self._b_lvl = _bin(sd / atr if atr > 0 else 1.0, LEVEL_CUTS[kind])

    def _est_len(self) -> float:
        s, w = self._left[(self._b_kind, self._b_lvl)]
        left = s / w if w > 0.5 else 8.0              # V1-T130 base before data
        return (self._b_conf - self._b_start) + max(left, 1.0)

    # ------------------------------------------------------------------ model
    def _post(self, f: Tuple[int, int, int]) -> float:
        tot = self._cls[0] + self._cls[1]
        if tot <= 0:
            return _NAN
        lp = []
        for c in (0, 1):
            v = math.log((self._cls[c] + 1.0) / (tot + 2.0))
            for i, b in enumerate(f):
                row = self._cnt[c][i]
                v += math.log((row[b] + 1.0) / (self._cls[c] + len(row)))
            lp.append(v)
        m = max(lp)
        e0, e1 = math.exp(lp[0] - m), math.exp(lp[1] - m)
        return e1 / (e0 + e1)

    def _learn(self, f: Tuple[int, int, int], y: int) -> None:
        d = self.decay
        for c in (0, 1):
            self._cls[c] *= d
            for row in self._cnt[c]:
                for i in range(len(row)):
                    row[i] *= d
        self._cls[y] += 1.0
        for i, b in enumerate(f):
            self._cnt[y][i][b] += 1.0
        self._labelled += 1

    # ------------------------------------------------------------------ update
    def update(self, close_pips: float, atr_pips: float, sd_close_pips: float, rsi: float) -> TurnZoneReading:
        """Feed one closed bar; returns the reading after it."""
        self._n += 1
        n = self._n
        x, a, sd = float(close_pips), float(atr_pips), float(sd_close_pips)
        legs = self.zz.legs
        if a == a and a > 0:
            self.zz.update(x, a)
            if self.zz.legs > legs:
                r = self.zz._reading(x, a)                        # r.bars = bars since the pivot's own bar
                self._pivots.append(n - r.bars)
        if sd == sd and sd > 0 and a == a and a > 0:
            self._breath(sd, a)
        self._closes.append(x)
        # label bars that are old enough
        while self._pending and self._pending[0][0] <= n - self.label_lag:
            t, f = self._pending.popleft()
            y = int(any(t < p <= t + self.horizon for p in self._pivots))
            self._learn(f, y)
        if not self._b_kind or rsi != rsi or len(self._closes) < self.ext_len:
            return TurnZoneReading(_NAN, _NAN, _NAN, False, self._b_kind, _NAN, _NAN, False)
        est = self._est_len()
        prog = (n - self._b_start) / est
        cl = list(self._closes)
        since = min(len(cl) - 1 - max(range(len(cl)), key=cl.__getitem__),
                    len(cl) - 1 - min(range(len(cl)), key=cl.__getitem__))
        f = ((0 if self._b_kind == 1 else 6) + _bin(prog, PROGRESS_BINS),
             _bin(abs(rsi - 50.0), RSI_BINS), _bin(since, EXT_BINS))
        self._pending.append((n, f))
        p = self._post(f)
        tot = self._cls[0] + self._cls[1]
        base = self._cls[1] / tot if tot > 0 else _NAN
        lift = p / base if base and base == base and p == p else _NAN
        warm = self._labelled >= self.warm_bars
        return TurnZoneReading(p, base, lift, bool(warm and lift == lift and lift >= self.zone_lift),
                               self._b_kind, prog, est, warm)


turn_zone_sig = TurnZoneSig
turnZoneSIG = TurnZoneSig
