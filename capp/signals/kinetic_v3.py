"""KineticV3Sig: fast / slow slope signal with a trade level and a flat level (TASK 130 / V1-T153).

A new kinetic signal after kinetic v2 (``T_SIG.base_slope_sig_v2``). Two slopes, in pips per bar:

  fs  fast slope over 3 bars    source "ima":     (IMA5[t]  − IMA5[t−2]) / 2
                                source "scatter": OLS (scatter-plot) slope of the last 3 closes
  ss  slow slope over 5 bars    source "ima":     (IMA15[t] − IMA15[t−4]) / 4
                                source "scatter": OLS slope of the last 5 closes

Levels (``trade_level`` > ``flat_level`` >= 0, pips / bar, or ATR fractions with ``unit="atr"``):

  BUY      fs > 0 and ss > 0 and ss >= +trade_level
  SELL     fs < 0 and ss < 0 and ss <= −trade_level
  NOTRADE  |ss| <= flat_level                                      (the flat zone)
  hold     flat_level < |ss| < trade_level, or fs / ss disagree     (hysteresis zone → NOSIG)

Exit of an open trade (``exit_mode``):
  "basic"   CLOSE if NOTRADE and fs is against the trade
  "profit"  CLOSE if NOTRADE and fs is against the trade and (profit < 0 or the
            profit-retention check has seen profits fall)        (TASK 130 "profit check")
  "capture" CLOSE on the profit-retention check alone, or as "basic"  (keep the fast capture of
            profits, as the guard profiles do)
An opposite BUY / SELL while in a trade is passed through; the executor's policy turns it into a
close (one position, no reversal in the same cycle).

The entry (|ss| >= trade_level with fs agreeing) is stricter than the exit (|ss| <= flat_level and
fs against), so the signal does not close where it would enter (TASK 127 hysteresis).
Profit retention is SanSignals.close_on_profit_percentage_sig (≈ 2.78 p arm, 5 % pullback) fed by the
caller with the trade's current and peak profit in pips.

TASK 133 rule (``rule="t133"``, V1-T158; restated by TASKS 151 / 152, V1-T183 / V1-T184), levels inclusive:
  WAIT     no entry on the first bar after an exit (``wait_bars``, default 1 for t133, 0 for v3)
  BUY      fs > 0 and ss > 0 and ss >= +trade_level and |fs| > flat_level (fast not in the flat zone)
  SELL     fs < 0 and ss < 0 and ss <= −trade_level and |fs| > flat_level
  CLOSE    |fs| <= flat_level and |ss| <= flat_level (both slopes inside the flat zone)
  CLOSE    the opposite BUY / SELL (passed through as the action; the executor closes, no reversal)
  The wait is counted from the bar on which the class first sees the book flat again after a
  position (the bar after the exit decision, when the close has filled), so the entry decision can
  come on the second bar after the exit decision at the earliest. Canonical statement: docs/algo.txt §17.
  Slopes over ``fast_bars`` / ``slow_bars`` bars (TASK 133: 5 / 5; the default 3 / 5 keeps V1-T153):
  slope = (ma[t] − ma[t − bars + 1]) / (bars − 1).
The default ``rule="v3"`` is the V1-T153 signal above, unchanged.

Signal timeframe (user, 2026-12-18, V1-T159): the slopes and the ATR may be read on a higher
"signal" timeframe while the bot executes on its own bars (e.g. KineticV3 on M30 bars inside an M1
bot). Signal bars are built from the execution bars on UTC epoch buckets of ``signal_minutes``
(M30: :00 / :30; D1: UTC days, as ``tools/replay.py --resample``). A signal bar counts only once it is
complete (an execution bar ending at or after the bucket end, or the first bar of a later bucket after
a gap); until the next one completes every execution bar sees the same fs / ss / ATR, so the signal
only changes at signal-bar closes and the execution bars only time the fill. Replay:
``kv3_signal_tf`` (arrays); live: ``KineticV3SignalTF`` (one closed execution bar at a time, same
numbers). Evidence (V1-T158 follow-up 6): an M1 bot holding until the M30 / H1 state closes earned
+1211 … +1226 over 2024–26 at 9 / 9 levels, while KineticV3 on M1's own bars lost.

Not wired: replay only (``tools/kv3_replay.py``).
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Optional, Sequence

import numpy as np

from csys.ctypes import SIG

from collections import deque

KV3_TRADE_LEVEL = 0.4     # pips / bar (TASK 130 example)
KV3_FLAT_LEVEL = 0.1      # pips / bar
KV3_SOURCES = ("ima", "scatter")
KV3_EXIT_MODES = ("basic", "profit", "capture")
KV3_RULES = ("v3", "t133")


def _ols(v: np.ndarray, length: int) -> np.ndarray:
    x = np.arange(length) - (length - 1) / 2.0
    w = x / (x * x).sum()
    out = np.full(v.size, np.nan)
    if v.size >= length:
        out[length - 1:] = np.convolve(v, w[::-1], "valid")
    return out


def kv3_slopes(closes: Sequence[float], pip: float, source: str = "ima",
               ima_fast=None, ima_slow=None, fast_period: int = 5, slow_period: int = 15,
               fast_bars: int = 3, slow_bars: int = 5) -> tuple:
    """(fs, ss) series in pips / bar, oldest → newest. ``ima_fast`` / ``ima_slow`` (prices) may be
    passed to reuse IndData's MAs; otherwise SMMA ``fast_period`` / ``slow_period`` (5 / 15) are
    computed here (V1-T153 follow-up: slower pairs such as 30 / 60). ``fast_bars`` / ``slow_bars``
    (>= 2): the slope spans that many bars, (ma[t] − ma[t − bars + 1]) / (bars − 1) (TASK 133: 5 / 5)."""
    if pip <= 0:
        raise ValueError("pip must be > 0")
    if fast_bars < 2 or slow_bars < 2:
        raise ValueError("fast_bars and slow_bars must be >= 2")
    c = np.asarray(closes, float) / pip
    if source == "scatter":
        return _ols(c, fast_bars), _ols(c, slow_bars)
    if source != "ima":
        raise ValueError(f"source must be one of {KV3_SOURCES}")
    from csys.cindicators import ma
    f = np.asarray(ima_fast if ima_fast is not None else ma(list(closes), fast_period, size=len(c), method="smma"), float) / pip
    s = np.asarray(ima_slow if ima_slow is not None else ma(list(closes), slow_period, size=len(c), method="smma"), float) / pip
    fs = np.full(c.size, np.nan); ss = np.full(c.size, np.nan)
    gf, gs = fast_bars - 1, slow_bars - 1
    fs[gf:] = (f[gf:] - f[:-gf]) / gf
    ss[gs:] = (s[gs:] - s[:-gs]) / gs
    return fs, ss


@dataclass
class KineticV3Reading:
    sig: SIG                 # BUY / SELL / NOTRADE / NOSIG (market reading, no position)
    action: SIG              # what to do with ``position_side`` (BUY / SELL / CLOSE / NOSIG / NOTRADE)
    fs: float
    ss: float
    zone: str                # "trade" / "flat" / "hysteresis" / "wait" (entry blocked after an exit)


class KineticV3Sig:
    """Per bar; the caller passes the slopes, the open side and (for the profit exits) the
    profit-retention verdict and the current profit in pips. The only state is the post-exit wait
    (``wait_bars``): call ``update`` once per closed bar, one instance per symbol."""

    def __init__(self, trade_level: float = KV3_TRADE_LEVEL, flat_level: float = KV3_FLAT_LEVEL,
                 exit_mode: str = "basic", unit: str = "pips", rule: str = "v3",
                 wait_bars: Optional[int] = None) -> None:
        if not 0.0 <= flat_level < trade_level:
            raise ValueError("need 0 <= flat_level < trade_level")
        if exit_mode not in KV3_EXIT_MODES:
            raise ValueError(f"exit_mode must be one of {KV3_EXIT_MODES}")
        if unit not in ("pips", "atr"):
            raise ValueError("unit must be 'pips' or 'atr'")
        if rule not in KV3_RULES:
            raise ValueError(f"rule must be one of {KV3_RULES}")
        if rule == "t133" and exit_mode != "basic":
            raise ValueError("rule 't133' has its own exit (both slopes flat); use exit_mode 'basic'")
        self.trade_level, self.flat_level, self.exit_mode, self.unit = trade_level, flat_level, exit_mode, unit
        self.rule = rule
        if wait_bars is None:
            wait_bars = 1 if rule == "t133" else 0          # TASK 151 / 152: wait a bar after an exit
        if wait_bars < 0:
            raise ValueError("wait_bars must be >= 0")
        self.wait_bars = int(wait_bars)
        self._prev_side = SIG.NOSIG                         # position side seen on the previous update
        self._wait_left = 0                                 # flat bars still blocked after an exit

    def levels(self, atr_pips: float = math.nan) -> tuple:
        if self.unit == "atr":
            return self.trade_level * atr_pips, self.flat_level * atr_pips
        return self.trade_level, self.flat_level

    def market(self, fs: float, ss: float, atr_pips: float = math.nan) -> tuple:
        tl, fl = self.levels(atr_pips)
        if not (fs == fs and ss == ss and tl == tl) or tl <= 0.0:
            return SIG.NOSIG, "hysteresis"                               # no ATR yet, or ATR 0 (frozen feed)
        if abs(ss) <= fl:
            return SIG.NOTRADE, "flat"
        if self.rule == "t133" and abs(fs) <= fl:
            return SIG.NOSIG, "hysteresis"                               # fast inside the flat zone
        if fs > 0 and ss > 0 and ss >= tl:
            return SIG.BUY, "trade"
        if fs < 0 and ss < 0 and ss <= -tl:
            return SIG.SELL, "trade"
        return SIG.NOSIG, "hysteresis"

    def update(self, fs: float, ss: float, position_side: SIG = SIG.NOSIG, *, atr_pips: float = math.nan,
               profit_pips: float = math.nan, retention_close: bool = False) -> KineticV3Reading:
        sig, zone = self.market(fs, ss, atr_pips)
        in_trade = position_side in (SIG.BUY, SIG.SELL)
        if not in_trade and self._prev_side in (SIG.BUY, SIG.SELL):
            self._wait_left = self.wait_bars                # first flat bar after a position
        self._prev_side = position_side if in_trade else SIG.NOSIG
        if not in_trade:
            if self._wait_left > 0:
                self._wait_left -= 1
                return KineticV3Reading(sig, SIG.NOSIG, fs, ss, "wait" if sig in (SIG.BUY, SIG.SELL) else zone)
            return KineticV3Reading(sig, sig, fs, ss, zone)
        sd = 1 if position_side == SIG.BUY else -1
        if self.exit_mode == "capture" and retention_close:
            return KineticV3Reading(sig, SIG.CLOSE, fs, ss, zone)
        if sig in (SIG.BUY, SIG.SELL) and sig != position_side:
            return KineticV3Reading(sig, sig, fs, ss, zone)              # opposite: executor closes
        if self.rule == "t133":
            tl, fl = self.levels(atr_pips)
            both_flat = fs == fs and ss == ss and abs(fs) <= fl and abs(ss) <= fl
            return KineticV3Reading(sig, SIG.CLOSE if both_flat else SIG.NOSIG, fs, ss, zone)
        against = fs == fs and sd * fs < 0
        if sig == SIG.NOTRADE and against:
            if self.exit_mode != "profit" or (profit_pips == profit_pips and profit_pips < 0) or retention_close:
                return KineticV3Reading(sig, SIG.CLOSE, fs, ss, zone)
        return KineticV3Reading(sig, SIG.NOSIG, fs, ss, zone)


kineticV3SIG = KineticV3Sig     # camelCase alias (project style)


# ------------------------------------------------------------------ signal timeframe (V1-T159)
KV3_ATR_PERIOD = 21


def _utc_min(t) -> int:
    """Minutes since the UTC epoch for a naive-UTC or aware datetime, or an int passed through."""
    if isinstance(t, (int, np.integer)):
        return int(t)
    from datetime import timezone
    if t.tzinfo is None:
        t = t.replace(tzinfo=timezone.utc)
    return int(t.timestamp() // 60)


def _sig_ind(o, h, l, c, pip, fast_period, slow_period, fast_bars, slow_bars, atr_period):
    from csys.cindicators import atr
    fs, ss = kv3_slopes(c, pip, fast_period=fast_period, slow_period=slow_period,
                        fast_bars=fast_bars, slow_bars=slow_bars)
    a = np.asarray(atr(list(h), list(l), list(c), atr_period, size=len(c), method="sma"), float) / pip
    return fs, ss, a


def kv3_signal_tf(times, opens, highs, lows, closes, pip: float, signal_minutes: int, exec_minutes: int,
                  fast_period: int = 5, slow_period: int = 15, fast_bars: int = 3, slow_bars: int = 5,
                  atr_period: int = KV3_ATR_PERIOD) -> tuple:
    """Replay helper. Execution bars (``times`` = bar open times, naive UTC datetimes or UTC minutes)
    → per execution bar (fs, ss, atr_pips, sig_index) read on the last COMPLETED signal bar as of that
    execution bar's close (NaN / −1 before the first one). ``signal_minutes`` must be a multiple of
    ``exec_minutes``; equal values give the execution timeframe's own readings."""
    if exec_minutes <= 0 or signal_minutes < exec_minutes or signal_minutes % exec_minutes:
        raise ValueError("signal_minutes must be a positive multiple of exec_minutes")
    m = np.array([_utc_min(t) for t in times], np.int64)
    n = m.size
    if signal_minutes == exec_minutes:
        fs, ss, a = _sig_ind(opens, highs, lows, closes, pip, fast_period, slow_period, fast_bars, slow_bars, atr_period)
        return fs, ss, a, np.arange(n)
    b = m - m % signal_minutes                                     # bucket start per execution bar
    starts, first = np.unique(b, return_index=True)
    last = np.r_[first[1:] - 1, n - 1]
    H = np.maximum.reduceat(np.asarray(highs, float), first)
    L = np.minimum.reduceat(np.asarray(lows, float), first)
    O = np.asarray(opens, float)[first]
    C = np.asarray(closes, float)[last]
    fs, ss, a = _sig_ind(O, H, L, C, pip, fast_period, slow_period, fast_bars, slow_bars, atr_period)
    # bucket k completes at its last execution bar if that bar reaches the bucket end, else (a gap)
    # at the first execution bar of the next bucket
    ends_full = m[last] + exec_minutes >= starts + signal_minutes
    done_at = np.where(ends_full, last, np.r_[first[1:], n])        # execution index where k is known
    idx = np.full(n, -1, np.int64)
    for k in range(starts.size):
        j = done_at[k]
        if j < n:
            idx[j] = k
    idx = np.maximum.accumulate(idx)
    ok = idx >= 0
    out = [np.full(n, np.nan) for _ in range(3)]
    for arr, src in zip(out, (fs, ss, a)):
        arr[ok] = src[idx[ok]]
    return out[0], out[1], out[2], idx


class KineticV3SignalTF:
    """Live helper: feed every closed execution bar (``time`` = its open time); returns
    (fs, ss, atr_pips, new) on the last completed signal bar, ``new`` = a signal bar completed on
    this call. Keeps ``capacity`` signal bars and recomputes once per completed signal bar, so the
    numbers equal ``kv3_signal_tf`` on the same bars once the warm-up is shorter than ``capacity``."""

    def __init__(self, pip: float, signal_minutes: int, exec_minutes: int, fast_period: int = 5,
                 slow_period: int = 15, fast_bars: int = 3, slow_bars: int = 5,
                 atr_period: int = KV3_ATR_PERIOD, capacity: int = 2000) -> None:
        if exec_minutes <= 0 or signal_minutes < exec_minutes or signal_minutes % exec_minutes:
            raise ValueError("signal_minutes must be a positive multiple of exec_minutes")
        self.pip, self.sm, self.em = pip, signal_minutes, exec_minutes
        self.cfg = (fast_period, slow_period, fast_bars, slow_bars, atr_period)
        self.bars = deque(maxlen=capacity)                           # completed (o, h, l, c)
        self.cur = None                                              # [bucket, o, h, l, c]
        self.reading = (math.nan, math.nan, math.nan)

    def _complete(self) -> None:
        _, o, h, l, c = self.cur
        self.bars.append((o, h, l, c)); self.cur = None
        O, H, L, C = (list(x) for x in zip(*self.bars))
        fs, ss, a = _sig_ind(O, H, L, C, self.pip, *self.cfg)
        self.reading = (float(fs[-1]), float(ss[-1]), float(a[-1]))

    def update(self, time, o: float, h: float, l: float, c: float) -> tuple:
        m = _utc_min(time); b = m - m % self.sm; new = False
        if self.cur is not None and b != self.cur[0]:                # gap: the old bucket never filled
            self._complete(); new = True
        if self.cur is None:
            self.cur = [b, o, h, l, c]
        else:
            self.cur[2] = max(self.cur[2], h); self.cur[3] = min(self.cur[3], l); self.cur[4] = c
        if m + self.em >= b + self.sm:                               # this bar closes the bucket
            self._complete(); new = True
        return (*self.reading, new)
