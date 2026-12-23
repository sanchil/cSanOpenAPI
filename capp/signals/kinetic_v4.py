"""KineticV4Sig: three-slope trend hugger: fast entry pair (fs, ss) gated and held by a base slope (bs)
(TASK 154 / V1-T187; the TASK 154 draft reviewed and corrected, see docs/design_v1.txt V1-T187).

Three SMMA ("IMA") slopes, in ATR21 units per bar (slope = (ma[t] − ma[t − bars + 1]) / (bars − 1) / ATR):

  fs  fast    SMMA 3 over 3 bars        entry timing
  ss  slow    SMMA 5 over 3 bars        entry trigger (trade level)
  bs  base    SMMA ≈ 8 h of bars over 5 bars (M1 480, M5 96, M15 32, M30 16, H1 8)   side and holding

Periods follow the time rule (V1-T185 follow-ups 7 / 9): the base lookback is constant in time
(``base_hours`` = 8 h), so its period in bars shrinks with the timeframe; fs / ss stay 3 / 5 bars while the
base is at least 4 x slower than ss, else ss = max(3, base // 4) and fs = ss − 1 (min 2), so the three
speeds stay ordered (H1: 2 / 3 / 8). The rule ends at H4 (the base would be 2 bars); there the base is
floored at 5 bars.

Levels:
  TL   trade level of ss: the ``trade_q`` quantile (default 0.9) of |ss| over the last ``window_days``
       (10) days of bars, from the bars before this one (causal); or a fixed ATR fraction (``trade_level``)
  FL   flat level of fs / ss, ATR fraction (default 0.05)
  TLb  base level: the ``base_q`` quantile (0.8) of |bs| over the same window; FLb = TLb / 6
  gate the base must be beyond ``base_gate`` x TLb (default 0.75) on the trade's side to enter

Rule (one position, close only, no reversal in the same cycle):
  WAIT   no entry on the first bar after an exit (``wait_bars``, default 1)
  BUY    ss >= +TL and fs > +FL and bs >= +gate x TLb
  SELL   ss <= −TL and fs < −FL and bs <= −gate x TLb
  CLOSE  |fs| <= FL and |ss| <= FL and |bs| <= FLb (all three flat)
  CLOSE  the opposite BUY / SELL (passed through as the action; the executor closes)

Deviations from the TASK 154 draft, and why (V1-T187 review):
  1. The draft gates entries on |bs| > FL only, so the base's direction is free: a BUY may open against a
     falling base. Here bs must be on the trade's side. As written the draft lost on M1–M30 (UJ M1 −53 k).
  2. The draft enters and exits the base at the same level (FL), so trades opened with the base just past
     flat close as soon as it dips back (hold 0.4–1.7 h on M1). Here the base needs gate x TLb to enter and
     FLb = TLb / 6 to close (TASK 127 hysteresis), so bs holds the trade.
  3. FL in ATR is one number for three slopes of very different size (an SMMA-480 slope per bar is a small
     fraction of an SMMA-3 slope); the base gets its own adaptive levels (TLb, FLb).
  4. The draft's fixed SMMA 3 / 5 / 500 are kept on M1 (base ≈ 8 h) and scaled in time on the other
     timeframes as discussed (constant 8 h base, faster pair kept ordered).
Evidence (UJ 2021–26, EU 2024–26, with swap): defaults positive on USDJPY M1–H1; the gate trades entry
earliness for net: gate 0.1–0.25 enters ≈ 0.2–0.35 into a leg but loses on M1–M15, gate 0.5–0.75 enters
≈ 0.4–0.5 and keeps or beats the single-slope 8 h rule; EURUSD negative below M30.

Wired as Strategy_4 through the opt-in profiles ``kinetic`` / ``kinetic_manual`` (TASK 156,
capp/strategies/kinetic.py); not the live default.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass
from typing import Optional, Sequence

import numpy as np

from csys.ctypes import SIG

KV4_BASE_HOURS = 8.0
KV4_FAST, KV4_SLOW = 3, 5
KV4_FAST_BARS, KV4_SLOW_BARS, KV4_BASE_BARS = 3, 3, 5
KV4_TRADE_Q, KV4_BASE_Q, KV4_GATE, KV4_FLAT = 0.9, 0.8, 0.75, 0.05
KV4_WINDOW_DAYS = 10


def kv4_periods(tf_minutes: int, base_hours: float = KV4_BASE_HOURS, fast: int = KV4_FAST,
                slow: int = KV4_SLOW) -> tuple:
    """(fast, slow, base) SMMA periods for a timeframe in minutes (time rule, see the module doc)."""
    if tf_minutes <= 0:
        raise ValueError("tf_minutes must be > 0")
    pb = max(5, int(round(base_hours * 60.0 / tf_minutes)))
    if pb / slow >= 4:
        return fast, slow, pb
    ps = max(3, pb // 4)
    return max(2, ps - 1), ps, pb


def kv4_window(tf_minutes: int, days: float = KV4_WINDOW_DAYS) -> int:
    """Bars in ``days`` trading days (5 of 7 calendar days trade), at least 50."""
    bpd = int(1440 / tf_minutes * 5 / 7) if tf_minutes < 1440 else 1
    return max(int(days * bpd), 50)


def kv4_seed_bars(tf_minutes: int, window_days: float = KV4_WINDOW_DAYS,
                  base_hours: float = KV4_BASE_HOURS) -> int:
    """Closed bars needed to start trading at once: the level window plus 8 base periods of SMMA warm-up
    (M1 ≈ 14 100, M5 ≈ 2 830, M15 ≈ 950)."""
    return kv4_window(tf_minutes, window_days) + 8 * kv4_periods(tf_minutes, base_hours)[2] + 10


def _slope(ma: np.ndarray, bars: int) -> np.ndarray:
    out = np.full(ma.size, np.nan)
    g = bars - 1
    out[g:] = (ma[g:] - ma[:-g]) / g
    return out


def kv4_slopes(closes: Sequence[float], highs: Sequence[float], lows: Sequence[float], tf_minutes: int,
               periods: Optional[tuple] = None, atr_period: int = 21) -> tuple:
    """(fs, ss, bs) in ATR units per bar, oldest → newest (ATR = SMA of the true range)."""
    from csys.cindicators import atr, ma
    pf, ps, pb = periods or kv4_periods(tf_minutes)
    c = list(closes)
    n = len(c)
    a = np.asarray(atr(list(highs), list(lows), c, atr_period, size=n, method="sma"), float)
    a = np.where(a > 0, a, np.nan)
    out = []
    for p, b in ((pf, KV4_FAST_BARS), (ps, KV4_SLOW_BARS), (pb, KV4_BASE_BARS)):
        out.append(_slope(np.asarray(ma(c, p, size=n, method="smma"), float), b) / a)
    return tuple(out)


@dataclass
class KineticV4Reading:
    sig: SIG          # market reading (BUY / SELL / NOSIG)
    action: SIG       # for the open side: BUY / SELL / CLOSE / NOSIG
    fs: float
    ss: float
    bs: float
    tl: float         # trade level used (ATR units)
    tlb: float        # base level (ATR units)
    zone: str         # "trade" / "flat" / "hold" / "wait" / "warmup"


class KineticV4Sig:
    """One instance per symbol; call ``update`` once per closed bar with that bar's slopes (ATR units).
    State: the post-exit wait and the rolling |ss| / |bs| windows for the adaptive levels."""

    def __init__(self, tf_minutes: int, trade_level: Optional[float] = None, trade_q: float = KV4_TRADE_Q,
                 flat_level: float = KV4_FLAT, base_q: float = KV4_BASE_Q, base_gate: float = KV4_GATE,
                 window_days: float = KV4_WINDOW_DAYS, wait_bars: int = 1,
                 base_hours: float = KV4_BASE_HOURS) -> None:
        if not 0.0 < trade_q < 1.0 or not 0.0 < base_q < 1.0:
            raise ValueError("quantiles must be in (0, 1)")
        if flat_level < 0 or base_gate < 0 or wait_bars < 0:
            raise ValueError("flat_level, base_gate and wait_bars must be >= 0")
        if base_hours <= 0:
            raise ValueError("base_hours must be > 0")
        if trade_level is not None and trade_level <= flat_level:
            raise ValueError("need trade_level > flat_level")
        self.tf_minutes = tf_minutes
        self.periods = kv4_periods(tf_minutes, base_hours)
        self.trade_level, self.trade_q, self.flat_level = trade_level, trade_q, flat_level
        self.base_q, self.base_gate, self.wait_bars = base_q, base_gate, wait_bars
        w = kv4_window(tf_minutes, window_days)
        self._min = w // 2
        self._ss: deque = deque(maxlen=w)
        self._bs: deque = deque(maxlen=w)
        self._prev_side = SIG.NOSIG
        self._wait_left = 0

    def _q(self, buf: deque, q: float) -> float:
        if len(buf) < self._min:
            return math.inf
        return float(np.quantile(np.fromiter(buf, float), q))

    def prime(self, ss_hist: Sequence[float], bs_hist: Sequence[float]) -> None:
        """Fill the level windows from past slopes (oldest → newest; NaN skipped), as if each bar had been
        passed to ``update`` while flat; clears the post-exit wait. Used to rebuild after a history seed."""
        self._ss.clear()
        self._bs.clear()
        self._ss.extend(abs(float(x)) for x in ss_hist if x == x)
        self._bs.extend(abs(float(x)) for x in bs_hist if x == x)
        self._prev_side, self._wait_left = SIG.NOSIG, 0

    def levels(self) -> tuple:
        """(TL, FL, TLb, FLb) from the bars seen so far (not including the next update's bar)."""
        tl = self.trade_level if self.trade_level is not None else self._q(self._ss, self.trade_q)
        tlb = self._q(self._bs, self.base_q)
        return tl, self.flat_level, tlb, tlb / 6.0

    def update(self, fs: float, ss: float, bs: float, position_side: SIG = SIG.NOSIG) -> KineticV4Reading:
        tl, fl, tlb, flb = self.levels()
        if ss == ss:
            self._ss.append(abs(ss))
        if bs == bs:
            self._bs.append(abs(bs))
        ok = fs == fs and ss == ss and bs == bs and math.isfinite(tl) and math.isfinite(tlb)
        sig, zone = SIG.NOSIG, "warmup" if not ok else "hold"
        flat = False
        if ok:
            g = self.base_gate * tlb
            if ss >= tl and fs > 0 and abs(fs) > fl and bs >= g:
                sig, zone = SIG.BUY, "trade"
            elif ss <= -tl and fs < 0 and abs(fs) > fl and bs <= -g:
                sig, zone = SIG.SELL, "trade"
            flat = abs(fs) <= fl and abs(ss) <= fl and abs(bs) <= flb
            if flat:
                zone = "flat"
        in_trade = position_side in (SIG.BUY, SIG.SELL)
        if not in_trade and self._prev_side in (SIG.BUY, SIG.SELL):
            self._wait_left = self.wait_bars
        self._prev_side = position_side if in_trade else SIG.NOSIG
        if not in_trade:
            if self._wait_left > 0:
                self._wait_left -= 1
                return KineticV4Reading(sig, SIG.NOSIG, fs, ss, bs, tl, tlb, "wait")
            return KineticV4Reading(sig, sig, fs, ss, bs, tl, tlb, zone)
        if sig in (SIG.BUY, SIG.SELL) and sig != position_side:
            return KineticV4Reading(sig, sig, fs, ss, bs, tl, tlb, zone)        # opposite: executor closes
        return KineticV4Reading(sig, SIG.CLOSE if flat else SIG.NOSIG, fs, ss, bs, tl, tlb, zone)


kineticV4SIG = KineticV4Sig     # camelCase alias (project style)
