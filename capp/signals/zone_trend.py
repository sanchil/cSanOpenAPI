"""ZoneTrendSig: the user's visual reading of a trend curve as an algorithm (TASK 143 / V1-T174).

The user's rules (TASK 143), and what each becomes here:

  1. "Trends make higher peaks in a BUY and lower troughs in a SELL."
     → swing structure from a causal zigzag on closes (reversal of ``zz_k`` × ATR confirms a pivot):
       structure = +1 if the last high > the previous high and the last low > the previous low,
                   −1 if both are lower, 0 otherwise.
  2. "Fast markets oscillate inside a zone; within the zone one can tell when they peaked and when
     they will reverse."
     → the zone is a band around the slow curve: resid = close − slow, half-width
       w = ``zone_z`` × RMS(resid over ``slow_period`` bars) (at least 0.5 ATR);
       osc = resid / w is the position in the zone (−1 = bottom edge, +1 = top edge).
       A peak inside the zone = osc near an edge and the fast curve turning (fast IMA slope changes sign).
  3. "Watch for breakouts out of the zone; that is how trends form on larger timeframes."
     → breakout = osc crosses beyond ± ``breakout_c`` (a close outside the zone).
  4. "They oscillate gently in larger curves on which the small turbulent zigzags form; the larger
     oscillations are captured by slower IMA signals."
     → the slow curve = IMA(``slow_period``) (SMMA, alpha 1 / period); its slope over ``slope_bars`` bars
       (default slow_period / 2) in ATR per bar (``slow_slope``) is the larger trend; the fast curve =
       IMA(``fast_period``).
     Note (V1-T174): an IMA moves by α × (close − curve) each bar, so its slope over a few bars is the
     price's position against it, the same thing as the zone position; "curve rising while price sits in
     the lower half of the zone" then almost never happens. The trend is read over half the period.

All distances are in pips (closes divided by the pip size by the caller) and are compared in ATR
units; ATR = mean true range over ``atr_period`` bars. Reads closed bars only, one at a time
(``update``); ``zone_trend_series`` runs the same class over a whole series for replays, so the replay
and a live use read the same numbers.

Signals (``ZoneTrendSig.signal`` modes, the entry / exit rules tested in V1-T174):
  "pullback"  trend up (slow_slope >= trend_level, and structure == +1 if ``need_structure``):
              BUY when osc was <= −entry_a in the last 3 bars and the fast curve turns up; mirror SELL.
  "range"     slow curve flat (|slow_slope| < trend_level): SELL at the top edge (osc >= entry_a in the
              last 3 bars) when the fast curve turns down; BUY at the bottom edge; mirror.
  "breakout"  osc crosses above +breakout_c with slow_slope > 0 → BUY; mirror SELL.
  "swing"     trade the new leg at each confirmed zigzag pivot (on the curve itself with zz_source="slow",
              e.g. IMA5's smooth ups and downs, user follow-up to TASK 143); optional HH/HL agreement.
Exit rules are chosen by the replay (zone top / mid, structure break, slow flat, zone break against).

Not wired into a strategy or profile.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import math

import numpy as np


@dataclass
class ZoneTrendReading:
    atr: float = math.nan          # pips
    slow: float = math.nan         # slow curve (pips)
    fast: float = math.nan         # fast curve (pips)
    slow_slope: float = math.nan   # slow-curve slope over slope_bars bars, ATR per bar
    fast_turn: int = 0             # +1 fast curve turned up on this bar, −1 turned down, 0 none
    osc: float = math.nan          # position in the zone (resid / half-width)
    width: float = math.nan        # zone half-width (pips)
    structure: int = 0             # +1 HH + HL, −1 LH + LL, 0 mixed / not enough pivots
    pivot: int = 0                 # +1 a pivot high was confirmed on this bar, −1 a pivot low, 0 none
    pivot_price: float = math.nan  # price of the pivot confirmed on this bar


class ZoneTrendSig:
    """Incremental slow curve + zone + swing structure over closed bars (pips)."""

    def __init__(self, slow_period: int = 100, fast_period: int = 3, zone_z: float = 2.0,
                 zz_k: float = 2.0, atr_period: int = 21, slope_bars: int = 0,
                 zz_source: str = "close") -> None:
        self.slow_period, self.fast_period = slow_period, fast_period
        self.zone_z, self.zz_k = zone_z, zz_k
        self.zz_source = zz_source   # "close" or "slow" (zigzag on the slow curve itself, e.g. IMA5's swings)
        # slope over a long stretch of the curve: an IMA's short slope is just α × (close − curve),
        # the same reading as the zone position, so the trend must look further back (default period / 2)
        slope_bars = slope_bars or max(5, slow_period // 2)
        self.atr_period, self.slope_bars = atr_period, slope_bars
        self._a_slow, self._a_fast = 1.0 / slow_period, 1.0 / fast_period
        self._slow = self._fast = self._prev_fast = math.nan
        self._prev_fslope = 0.0
        self._prev_close = math.nan
        self._tr: deque = deque(maxlen=atr_period)
        self._tr_sum = 0.0
        self._res2: deque = deque(maxlen=slow_period)
        self._res2_sum = 0.0
        self._slow_hist: deque = deque(maxlen=slope_bars + 1)
        # zigzag state
        self._zz_dir = 0              # +1 looking for a high, −1 looking for a low
        self._zz_ext = math.nan
        self._highs: deque = deque(maxlen=2)
        self._lows: deque = deque(maxlen=2)
        self.reading = ZoneTrendReading()

    def update(self, high: float, low: float, close: float) -> ZoneTrendReading:
        r = ZoneTrendReading()
        pc = close if math.isnan(self._prev_close) else self._prev_close
        tr = max(high, pc) - min(low, pc)
        if len(self._tr) == self._tr.maxlen:
            self._tr_sum -= self._tr[0]
        self._tr.append(tr); self._tr_sum += tr
        self._prev_close = close
        atr = max(self._tr_sum / len(self._tr), 1e-9)
        r.atr = atr
        # curves
        if math.isnan(self._slow):
            self._slow = self._fast = close
        else:
            self._slow += self._a_slow * (close - self._slow)
            self._fast += self._a_fast * (close - self._fast)
        r.slow, r.fast = self._slow, self._fast
        self._slow_hist.append(self._slow)
        if len(self._slow_hist) == self._slow_hist.maxlen:
            r.slow_slope = (self._slow_hist[-1] - self._slow_hist[0]) / self.slope_bars / atr
        fslope = 0.0 if math.isnan(self._prev_fast) else self._fast - self._prev_fast
        if fslope > 0 >= self._prev_fslope:
            r.fast_turn = 1
        elif fslope < 0 <= self._prev_fslope:
            r.fast_turn = -1
        self._prev_fast, self._prev_fslope = self._fast, fslope
        # zone
        res = close - self._slow
        if len(self._res2) == self._res2.maxlen:
            self._res2_sum -= self._res2[0]
        self._res2.append(res * res); self._res2_sum += res * res
        w = max(self.zone_z * math.sqrt(max(self._res2_sum, 0.0) / len(self._res2)), 0.5 * atr)
        r.width, r.osc = w, res / w
        # causal zigzag on closes (k × ATR reversal confirms the extreme as a pivot)
        k = self.zz_k * atr
        x = self._slow if self.zz_source == "slow" else close
        if self._zz_dir == 0:
            self._zz_dir, self._zz_ext = 1, x
        elif self._zz_dir == 1:
            if x > self._zz_ext:
                self._zz_ext = x
            elif self._zz_ext - x >= k:
                self._highs.append(self._zz_ext); r.pivot, r.pivot_price = 1, self._zz_ext
                self._zz_dir, self._zz_ext = -1, x
        else:
            if x < self._zz_ext:
                self._zz_ext = x
            elif x - self._zz_ext >= k:
                self._lows.append(self._zz_ext); r.pivot, r.pivot_price = -1, self._zz_ext
                self._zz_dir, self._zz_ext = 1, x
        if len(self._highs) == 2 and len(self._lows) == 2:
            hh, hl = self._highs[1] > self._highs[0], self._lows[1] > self._lows[0]
            lh, ll = self._highs[1] < self._highs[0], self._lows[1] < self._lows[0]
            r.structure = 1 if (hh and hl) else (-1 if (lh and ll) else 0)
        self.reading = r
        return r


def zone_trend_series(high, low, close, **kw) -> dict:
    """Run ZoneTrendSig over whole arrays (pips); returns a dict of numpy arrays, one value per bar."""
    sig = ZoneTrendSig(**kw)
    n = len(close)
    out = {f: np.full(n, np.nan) for f in ("atr", "slow", "fast", "slow_slope", "osc", "width", "pivot_price")}
    for f in ("fast_turn", "structure", "pivot"):
        out[f] = np.zeros(n, dtype=np.int8)
    for t in range(n):
        r = sig.update(float(high[t]), float(low[t]), float(close[t]))
        for f in out:
            out[f][t] = getattr(r, f)
    return out


def regression_channel(close, atr, n: int = 100, zone_z: float = 2.0) -> dict:
    """Causal OLS channel over the last ``n`` closes (pips): slope in ATR per bar and the position of the
    last close in the band (close − fitted end) / (zone_z × SD of the residuals). Unlike an IMA, the OLS
    slope and the residual position are uncorrelated by construction, so "trend up while price sits at
    the bottom of the band" can happen (V1-T174)."""
    c = np.asarray(close, float); m = len(c)
    x = np.arange(m, dtype=float)
    cs = lambda v: np.r_[0.0, np.cumsum(v)]
    S1, Sx, Sxx, Sxy, Syy = cs(c), cs(x), cs(x * x), cs(x * c), cs(c * c)
    slope = np.full(m, np.nan); osc = np.full(m, np.nan)
    i = np.arange(n - 1, m); j = i + 1; k = i - n + 1
    sy, sx, sxx, sxy, syy = S1[j] - S1[k], Sx[j] - Sx[k], Sxx[j] - Sxx[k], Sxy[j] - Sxy[k], Syy[j] - Syy[k]
    den = n * sxx - sx * sx
    b = (n * sxy - sx * sy) / den; a0 = (sy - b * sx) / n
    sse = np.maximum(syy - a0 * sy - b * sxy, 0.0)
    sd = np.sqrt(sse / max(n - 2, 1))
    fit = a0 + b * i
    slope[i] = b / np.maximum(atr[i], 1e-9)
    osc[i] = (c[i] - fit) / np.maximum(zone_z * sd, 0.5 * atr[i])
    return {"slow_slope": slope, "osc": osc}


def zone_trend_entries(z: dict, mode: str, trend_level: float = 0.02, entry_a: float = 1.0,
                       breakout_c: float = 1.0, need_structure: bool = False) -> np.ndarray:
    """Entry side per bar (+1 BUY, −1 SELL, 0 none) for a mode, from ``zone_trend_series`` output (or a
    copy whose osc / slow_slope come from ``regression_channel``).

    pullback  trend up and the zone position came back to <= ``entry_a`` in the last 3 bars, then the fast
              curve turns up (IMA zone: entry_a ≈ 0 … 0.25, back to the curve; OLS channel: entry_a < 0,
              the lower half of the band); mirror for SELL (>= −entry_a, fast turns down)
    range     flat trend, zone position beyond ± ``entry_a`` (an edge) and the fast curve turns back
    breakout  zone position crosses ± ``breakout_c`` with the trend on that side
    """
    osc, ss, ft, st = z["osc"], np.nan_to_num(z["slow_slope"]), z["fast_turn"], z["structure"]
    lo3 = np.minimum.reduce([osc, np.r_[np.nan, osc[:-1]], np.r_[np.nan, np.nan, osc[:-2]]])
    hi3 = np.maximum.reduce([osc, np.r_[np.nan, osc[:-1]], np.r_[np.nan, np.nan, osc[:-2]]])
    e = np.zeros(len(osc), dtype=np.int8)
    if mode == "pullback":
        up = ss >= trend_level; dn = ss <= -trend_level
        if need_structure:
            up &= st == 1; dn &= st == -1
        e[up & (lo3 <= entry_a) & (ft == 1)] = 1
        e[dn & (hi3 >= -entry_a) & (ft == -1)] = -1
    elif mode == "range":
        flat = np.abs(ss) < trend_level
        e[flat & (lo3 <= -entry_a) & (ft == 1)] = 1
        e[flat & (hi3 >= entry_a) & (ft == -1)] = -1
    elif mode == "breakout":
        prev = np.r_[np.nan, osc[:-1]]
        e[(osc >= breakout_c) & (prev < breakout_c) & (ss > trend_level)] = 1
        e[(osc <= -breakout_c) & (prev > -breakout_c) & (ss < -trend_level)] = -1
    elif mode == "swing":
        # trade the new leg at a confirmed pivot of the zigzag (on IMA5 with zz_source="slow"): a pivot
        # high confirmed → SELL, a pivot low → BUY; with need_structure only when HH/HL (LH/LL) agrees
        pv = z["pivot"].astype(int)
        side = -pv
        if need_structure:
            side = np.where(st == side, side, 0)
        e[:] = side
    else:
        raise ValueError(f"unknown mode {mode!r}")
    return e
