"""
Market regime panel — several independent lenses on the market's current
structure, plus a swappable consensus (TASKS.txt TASK 29, V1-T54; not MQ4).

Spec: docs/design_v1.txt TASK V1-T54. Each lens returns a RegimeView
(csys.ctypes): state BUY = up / SELL = down / SIDEWAYS / NOSIG (not ready or
abstains), direction, strength 0..1, energy (condition lenses), a reason
code and raw values. A consensus policy turns the panel into one label,
T_SIG.market_regime. SanSignals.init_sig builds the panel once per closed
bar; nothing trades on it unless a strategy's regime gate is switched on.

Units: every distance, slope, range and ATR is converted to **pips** before
it is compared or logged (user rule, 2026-12-01). Price levels (swing peaks
and troughs) are kept as prices; distances between them are in pips.

Lenses (v1; constants REG_* are untuned starting points; "slope" =
(ima[t-1] − ima[t-1-REG_SLOPE_SPAN]) / REG_SLOPE_SPAN in pips per bar):
  structure     the existing per-symbol SwingStructure (SanSignals._swing):
                BUY / SELL regime → up / down, CLOSE → SIDEWAYS (broken)
  efficiency    Kaufman efficiency ratio of closes (ATR-free), choppy
                hysteresis (on < REG_ER_ON, off ≥ REG_ER_OFF)
  atr_slope     MQ4 tradeSlopeSIG_v1 bands: |ima240 slope| / ATR, both pips
  volatility    ATR / slow ATR (swing scale), both pips → energy; dead →
                SIDEWAYS, otherwise abstains
  adx           MQ4 SanSignals::adxSIG (ADX ≥ 20, DI separation > 6)
  ma            ima30 / ima60 / ima120 slopes agree; stack; alignment
  kinetic       T_SIG.base_slope_sig_v2 (ima120 tail vs history)
  distribution  T_SIG.slope_dist_sig (skew + whipsaw veto)
  trend         EMA(REG_TREND_EMA = 15) slope of closes in pips per bar over
                REG_TREND_SPAN bars: |slope| > REG_TREND_MIN → UP / DOWN,
                otherwise SIDEWAYS (flat). V1-T55 rev 3: the firewall needs
                a trend to EXIST (either side), never to match the signal.
                Computed here (IndData's ima* are SMMA); not in
                DIRECTION_LENSES, so the V1-T54 consensus policies are
                unchanged.
  activity      tick volume (V1-T56): time-of-day RVOL (TodRVOL, owned by
                SanSignals, passed in the context) < ACT_QUIET → SIDEWAYS
                "quiet", otherwise abstains; energy quiet / normal / active
                / spike. Bar metrics (capp.tick_volume) over the last
                ACT_TAIL bars; live quote counts (IndData.quote_bar) as
                values only. Never UP / DOWN; not in DIRECTION_LENSES.

Firewall policies (V1-T55, FIREWALL_POLICIES, also in POLICIES): direction-
blind verdicts for capp.strategies.firewall.MarketFirewall — SIG.TRADE
("open"), SIDEWAYS (dead / whipsaw) or NOSIG (warm-up); never BUY / SELL.

Stateless by design except structure (owned by SanSignals): the efficiency
hysteresis is re-derived from the last REG_ER_LOOKBACK bars on every call,
so a reconnect / reseed rebuilds every view exactly.

Deviations from MQ4: tradeSlopeSIG mixed a pips/bar slope with a
price-unit ATR; atr_slope compares both in pips. adxSIG is reproduced
exactly (its inputs are unitless).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, fields
from typing import Callable, Dict, List, Optional, Protocol, Sequence, Tuple

import numpy as np
from scipy.signal import lfilter

from csys.ctypes import DTYPE, IndData, MarketRegime, RegimeView, SIG, T_SIG

from capp.physics.metrics import adx_kinetic, efficiency_ratio, fractal_alignment

from capp.tick_volume import TV_SPIKE, tick_volume_snapshot

from .stats import mql_at

_NAN = float("nan")

REG_SLOPE_SPAN = 5          # bars for MA slopes (pips per bar)
REG_ER_N = 30               # efficiency ratio window (also ER14 logged)
REG_ER_ON = 0.20            # ER30 below this → choppy
REG_ER_OFF = 0.30           # ER30 at or above this → trending again
REG_ER_LOOKBACK = 200       # bars scanned back to re-derive the hysteresis state
REG_ATR_BANDS = (0.05, 0.10, 0.20, 0.35)   # |slope|/ATR: flat / weak / mid / strong / turbo
REG_ATR_BAND_NAMES = ("flat", "weak", "mid", "strong", "turbo")
REG_VOL_DEAD = 0.60         # ATR / slow ATR below this → dead
REG_VOL_CONTRACT = 0.85
REG_VOL_EXPAND = 1.25
REG_ADX_LIMIT = 20.0        # MQ4 adxSIG ADXLIMIT
REG_ADX_PROX = 6.0          # MQ4 adxSIG PROXIMITYLIMIT
REG_MA_FLAT = 0.0           # |slope| <= this (pips/bar) counts as flat for "agree"
REG_KIN_FULL = 0.10         # |tail| (ATR per bar) giving kinetic strength 1
REG_TREND_EMA = 15          # trend lens EMA period (bars, closes)
REG_TREND_MIN = 0.10        # |EMA slope| above this (pips per bar) → a trend exists
REG_TREND_SPAN = 1          # bars the trend slope is measured over (1 = bar to bar)
REG_TREND_TAIL = 300        # closes the EMA is computed over (0.875^300 ≈ 4e-18: converged)
ACT_QUIET = 0.70            # time-of-day RVOL below this → quiet (V1-T53: upside −37 %)
ACT_ACTIVE = 1.50           # time-of-day RVOL above this → active
ACT_TAIL = 300              # bars the activity bar metrics are computed over
ACT_MIN_BARS = 40           # fewer bars → warm-up
DIRECTION_LENSES = ("structure", "efficiency", "atr_slope", "adx", "ma", "kinetic", "distribution")

_SIDE = {1: SIG.BUY, -1: SIG.SELL}


def _f(x) -> float:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return _NAN
    return v


def _at(series, shift: int) -> float:
    try:
        return _f(mql_at(series, shift))
    except (IndexError, TypeError, ValueError):
        return _NAN


def _slope_pips(series, shift: int, pip: float, span: int = REG_SLOPE_SPAN) -> float:
    """(series[t-shift] − series[t-shift-span]) / span, in pips per bar."""
    a, b = _at(series, shift), _at(series, shift + span)
    if not (a == a and b == b) or pip <= 0:
        return _NAN
    return (a - b) / span / pip


def _sign(x: float) -> int:
    return 1 if x > 0 else (-1 if x < 0 else 0)


@dataclass
class RegimeContext:
    """What lenses may read besides IndData / T_SIG (built by SanSignals)."""

    shift: int = 1
    pip: float = 0.0            # pip size (price units per pip)
    atr_pips: float = _NAN      # ATR of the closed bar, in pips
    swing: object = None        # capp.signals.swing.SwingStructure (fed this bar) or None
    rvol_tod: float = _NAN      # TodRVOL of the closed bar (SanSignals, V1-T56)


class RegimeLens(Protocol):
    name: str

    def update(self, ind: IndData, t: T_SIG, ctx: RegimeContext) -> RegimeView: ...


# =============================================================== lenses
class StructureLens:
    """Swing structure (SwingStructure, already fed this bar by SanSignals)."""

    name = "structure"

    def update(self, ind: IndData, t: T_SIG, ctx: RegimeContext) -> RegimeView:
        v = RegimeView(lens=self.name)
        ss, pip = ctx.swing, ctx.pip
        if ss is None or pip <= 0:
            v.reason = "warmup"
            return v
        sc = getattr(ss, "scale", _NAN)
        zone = ss.zone_atr * sc / pip if sc == sc else _NAN          # pips
        swing = ss.swing_atr * sc / pip if sc == sc else _NAN         # pips
        pk, tr = list(ss.peaks), list(ss.troughs)

        def trend(levels: List[float]) -> int:
            if len(levels) < 2 or zone != zone:
                return 0
            d = (levels[-1] - levels[-2]) / pip                       # pips
            return 1 if d > zone else (-1 if d < -zone else 0)

        pt, tt = trend(pk), trend(tr)
        close = _at(ind.close, ctx.shift)
        v.values = {
            "last_peak": pk[-1] if pk else _NAN, "prev_peak": pk[-2] if len(pk) > 1 else _NAN,
            "last_trough": tr[-1] if tr else _NAN, "prev_trough": tr[-2] if len(tr) > 1 else _NAN,
            "peaks_trend": float(pt), "troughs_trend": float(tt),
            "structure_age": float(getattr(ss, "regime_age", 0)),
            "swing_size_pips": swing, "zone_pips": zone,
            "dist_resistance_pips": (pk[-1] - close) / pip if pk and close == close else _NAN,
            "dist_support_pips": (close - tr[-1]) / pip if tr and close == close else _NAN,
        }
        reg = ss.regime
        if reg in (SIG.BUY, SIG.SELL):
            d = 1 if reg == SIG.BUY else -1
            agree = lambda x: 1.0 if x == d else (0.5 if x == 0 else 0.0)  # noqa: E731
            v.state, v.direction = reg, d
            v.strength = (agree(pt) + agree(tt)) / 2.0
            v.reason = ("hh_hl" if d > 0 else "lh_ll") if v.strength == 1.0 else "partial"
        elif reg == SIG.CLOSE:
            v.state, v.strength, v.reason = SIG.SIDEWAYS, 0.0, "structure_broken"
        else:
            v.reason = "warmup"
        return v


def er_series(closes: np.ndarray, n: int) -> np.ndarray:
    """Kaufman efficiency ratio at every index ≥ n (NaN before); equal to
    capp.physics.metrics.efficiency_ratio on the same window."""
    c = np.asarray(closes, dtype=float)
    out = np.full(len(c), _NAN)
    if len(c) <= n:
        return out
    path = np.concatenate(([0.0], np.cumsum(np.abs(np.diff(c)))))
    net = np.abs(c[n:] - c[:-n])
    p = path[n:] - path[:-n]
    with np.errstate(divide="ignore", invalid="ignore"):
        out[n:] = np.where(p > 0, net / p, 0.0)
    return out


class EfficiencyLens:
    """Kaufman efficiency ratio with choppy hysteresis (ATR-free)."""

    name = "efficiency"

    def __init__(self, er_on: float = REG_ER_ON, er_off: float = REG_ER_OFF,
                 n: int = REG_ER_N, lookback: int = REG_ER_LOOKBACK) -> None:
        if er_off < er_on:
            raise ValueError("er_off must be >= er_on")
        self.er_on, self.er_off, self.n, self.lookback = er_on, er_off, n, lookback

    def choppy(self, er: np.ndarray) -> Optional[bool]:
        """Hysteresis state at the last finite value: the most recent
        crossing decides (< on → choppy, ≥ off → trending); with no crossing
        in the lookback, the midpoint decides."""
        fin = er[np.isfinite(er)]
        if fin.size == 0:
            return None
        for x in fin[::-1][: self.lookback]:
            if x < self.er_on:
                return True
            if x >= self.er_off:
                return False
        return bool(fin[-1] < (self.er_on + self.er_off) / 2.0)

    def update(self, ind: IndData, t: T_SIG, ctx: RegimeContext) -> RegimeView:
        v = RegimeView(lens=self.name)
        sh, pip = ctx.shift, ctx.pip
        c_all = np.asarray(ind.close, dtype=float)
        c = c_all[: len(c_all) - sh] if sh > 0 else c_all
        c = c[-(self.lookback + self.n + 1):]
        er = er_series(c, self.n)
        er30 = er[-1] if er.size else _NAN
        er14 = efficiency_ratio(list(ind.close), 14, sh)
        net = (c[-1] - c[-1 - self.n]) / pip if len(c) > self.n and pip > 0 else _NAN
        v.values = {"er14": _f(er14), "er30": _f(er30), "net_move30_pips": net}
        state = self.choppy(er)
        if state is None or er30 != er30:
            v.reason = "warmup"
            return v
        v.strength = float(er30)
        if state:
            v.state, v.reason = SIG.SIDEWAYS, "choppy"
        else:
            d = _sign(net)
            v.direction = d
            v.state = _SIDE.get(d, SIG.SIDEWAYS)
            v.reason = "trend" if d else "flat"
        return v


class AtrSlopeLens:
    """MQ4 tradeSlopeSIG_v1 bands on the ima240 slope ÷ ATR (both pips)."""

    name = "atr_slope"

    def update(self, ind: IndData, t: T_SIG, ctx: RegimeContext) -> RegimeView:
        v = RegimeView(lens=self.name)
        s240 = _slope_pips(ind.ima240, ctx.shift, ctx.pip)
        s120 = _slope_pips(ind.ima120, ctx.shift, ctx.pip)
        atr = ctx.atr_pips
        ratio = abs(s240) / atr if s240 == s240 and atr == atr and atr > 0 else _NAN
        band = _NAN if ratio != ratio else float(sum(ratio > b for b in REG_ATR_BANDS))
        v.values = {"slope240": s240, "slope120": s120, "atr_pips": atr,
                    "slope_atr": ratio, "band": band}
        if ratio != ratio:
            v.reason = "warmup"
            return v
        name = REG_ATR_BAND_NAMES[int(band)]
        v.strength = min(ratio / REG_ATR_BANDS[-1], 1.0)
        v.reason = f"band:{name}"
        if band == 0:
            v.state = SIG.SIDEWAYS
        else:
            v.direction = _sign(s240)
            v.state = _SIDE.get(v.direction, SIG.SIDEWAYS)
        return v


class VolatilityLens:
    """Condition lens: ATR vs slow ATR (both pips). Dead → SIDEWAYS."""

    name = "volatility"

    def update(self, ind: IndData, t: T_SIG, ctx: RegimeContext) -> RegimeView:
        v = RegimeView(lens=self.name)
        pip, atr = ctx.pip, ctx.atr_pips
        ss = ctx.swing
        sc = getattr(ss, "scale", _NAN) if ss is not None else _NAN
        slow = sc / pip if sc == sc and pip > 0 else _NAN
        a0, a30 = _at(ind.atr, ctx.shift), _at(ind.atr, ctx.shift + 30)
        ratio = atr / slow if atr == atr and slow == slow and slow > 0 else _NAN
        v.values = {"atr_pips": atr, "slow_atr_pips": slow, "ratio": ratio,
                    "atr_change30": a0 / a30 if a0 == a0 and a30 == a30 and a30 > 0 else _NAN}
        if ratio != ratio:
            v.reason = "warmup"
            return v
        v.energy = ("dead" if ratio < REG_VOL_DEAD else "contracting" if ratio < REG_VOL_CONTRACT
                    else "expanding" if ratio > REG_VOL_EXPAND else "normal")
        v.reason = v.energy
        if v.energy == "dead":
            v.state = SIG.SIDEWAYS
        return v


class AdxLens:
    """MQ4 SanSignals::adxSIG, exactly (ADX and DI are unitless)."""

    name = "adx"

    def update(self, ind: IndData, t: T_SIG, ctx: RegimeContext) -> RegimeView:
        v = RegimeView(lens=self.name)
        adx, pdi, mdi = (_at(ind.adx, ctx.shift), _at(ind.adx_plus, ctx.shift),
                         _at(ind.adx_minus, ctx.shift))
        v.values = {"adx": adx, "pdi": pdi, "mdi": mdi}
        if not (adx == adx and pdi == pdi and mdi == mdi):
            v.reason = "warmup"
            return v
        v.strength = adx_kinetic(adx)
        pm, ap, am = abs(pdi - mdi), abs(adx - pdi), abs(adx - mdi)
        cross1 = pm > REG_ADX_PROX and (ap > REG_ADX_PROX or am > REG_ADX_PROX)
        cross2 = pm < REG_ADX_PROX and ap < REG_ADX_PROX and am < REG_ADX_PROX
        cross = cross1 and not cross2
        buy = cross and pdi > mdi and adx > mdi and adx >= REG_ADX_LIMIT
        sell = cross and mdi > pdi and adx > pdi and adx >= REG_ADX_LIMIT
        if buy or sell:
            v.direction = 1 if buy else -1
            v.state, v.reason = (SIG.BUY if buy else SIG.SELL), "adx_di"
        elif cross2 or adx < REG_ADX_LIMIT:
            v.state, v.reason = SIG.SIDEWAYS, ("adx<20" if adx < REG_ADX_LIMIT else "di_tangle")
        else:
            v.reason = "unclear"
        return v


class MaLens:
    """ima30 / ima60 / ima120 slope agreement, stack and alignment."""

    name = "ma"

    def update(self, ind: IndData, t: T_SIG, ctx: RegimeContext) -> RegimeView:
        v = RegimeView(lens=self.name)
        sh, pip = ctx.shift, ctx.pip
        s30, s60, s120 = (_slope_pips(ind.ima30, sh, pip), _slope_pips(ind.ima60, sh, pip),
                          _slope_pips(ind.ima120, sh, pip))
        m30, m60, m120 = _at(ind.ima30, sh), _at(ind.ima60, sh), _at(ind.ima120, sh)
        stack = (1.0 if m30 > m60 > m120 else -1.0 if m30 < m60 < m120 else 0.0) \
            if (m30 == m30 and m60 == m60 and m120 == m120) else _NAN
        align = fractal_alignment(s30, s60, s120, REG_MA_FLAT) \
            if (s30 == s30 and s60 == s60 and s120 == s120) else _NAN
        v.values = {"s30": s30, "s60": s60, "s120": s120, "stack": stack, "alignment": align}
        if align != align:
            v.reason = "warmup"
            return v
        v.strength = float(align)
        if min(s30, s60, s120) > REG_MA_FLAT:
            v.state, v.direction, v.reason = SIG.BUY, 1, "slopes_up"
        elif max(s30, s60, s120) < -REG_MA_FLAT:
            v.state, v.direction, v.reason = SIG.SELL, -1, "slopes_down"
        else:
            v.state, v.reason = SIG.SIDEWAYS, "mixed"
        return v


class KineticLens:
    """Kinetic v2 (ima120 tail vs history) from T_SIG."""

    name = "kinetic"

    def update(self, ind: IndData, t: T_SIG, ctx: RegimeContext) -> RegimeView:
        v = RegimeView(lens=self.name)
        d: DTYPE = t.kin_v2_data
        f, s, atr = _f(d.val1), _f(d.val2), ctx.atr_pips            # pips per bar, pips
        if not (f == f and s == s and atr == atr and atr > 0):
            v.reason = "warmup"
            return v
        tail = f / atr
        hist = (21.0 * s - 5.0 * f) / 16.0 / atr
        sgn = 1.0 if tail > 0 else -1.0
        v.values = {"tail": tail, "history": hist, "accel": sgn * (tail - hist),
                    "tail_pips": f, "history_pips": (21.0 * s - 5.0 * f) / 16.0}
        v.strength = min(abs(tail) / REG_KIN_FULL, 1.0)
        k = t.base_slope_sig_v2
        if k in (SIG.BUY, SIG.SELL):
            v.state, v.direction, v.reason = k, (1 if k == SIG.BUY else -1), "accelerating"
        elif k == SIG.SIDEWAYS:
            v.state, v.reason = SIG.SIDEWAYS, "dead"
        elif k == SIG.CLOSE:
            v.state, v.reason = SIG.SIDEWAYS, "stalled"
        else:
            d_ = _sign(hist)
            v.direction, v.strength, v.reason = d_, v.strength / 2.0, "steady"
            v.state = _SIDE.get(d_, SIG.SIDEWAYS)
        return v


class DistributionLens:
    """Slope-distribution shape (skew + whipsaw veto) from T_SIG."""

    name = "distribution"

    def update(self, ind: IndData, t: T_SIG, ctx: RegimeContext) -> RegimeView:
        v = RegimeView(lens=self.name)
        d: DTYPE = t.slope_dist_data
        v.values = {"kelly": _f(d.val1), "upper": _f(d.val2), "lower": _f(d.val3),
                    "median_pips": _f(d.val4)}
        k = t.slope_dist_sig
        if k in (SIG.BUY, SIG.SELL):
            v.state, v.direction, v.reason = k, (1 if k == SIG.BUY else -1), "skew"
            kel = abs(_f(d.val1))
            v.strength = min(kel, 1.0) if kel == kel else _NAN
        elif k == SIG.NOTRADE:
            v.state, v.reason = SIG.SIDEWAYS, "whipsaw"
        else:
            v.reason = "neutral"
        return v


class TrendLens:
    """EMA slope of closes (pips per bar): does a trend exist? (V1-T55 rev 3)"""

    name = "trend"

    def __init__(self, period: int = REG_TREND_EMA, min_slope: float = REG_TREND_MIN,
                 span: int = REG_TREND_SPAN, tail: int = REG_TREND_TAIL) -> None:
        if period < 1 or span < 1 or min_slope < 0:
            raise ValueError("trend lens: period >= 1, span >= 1, min_slope >= 0")
        self.period, self.min_slope, self.span, self.tail = int(period), float(min_slope), int(span), int(tail)

    def update(self, ind: IndData, t: T_SIG, ctx: RegimeContext) -> RegimeView:
        v = RegimeView(lens=self.name)
        sh, pip = ctx.shift, ctx.pip
        c = np.asarray(ind.close, dtype=float)
        c = c[: len(c) - sh] if sh > 0 else c                 # closed bars only
        c = c[-self.tail:]
        if pip <= 0 or len(c) < max(3 * self.period, self.span + 2) or not np.all(np.isfinite(c)):
            v.reason = "warmup"
            return v
        a = 2.0 / (self.period + 1.0)                          # e[0] = c[0], then EMA
        e, _ = lfilter([a], [1.0, a - 1.0], c, zi=[(1.0 - a) * c[0]])
        slope = (e[-1] - e[-1 - self.span]) / self.span / pip
        s1 = (e[-1] - e[-2]) / pip
        s5 = (e[-1] - e[-6]) / 5.0 / pip if len(e) > 5 else _NAN
        v.values = {"ema": float(e[-1]), "slope_pips": float(slope), "slope1_pips": float(s1),
                    "slope5_pips": float(s5), "min_slope_pips": self.min_slope}
        v.strength = min(abs(slope) / (2.0 * self.min_slope), 1.0) if self.min_slope > 0 else 1.0
        if abs(slope) > self.min_slope:
            v.direction = _sign(slope)
            v.state, v.reason = _SIDE[v.direction], ("up" if slope > 0 else "down")
        else:
            v.state, v.reason = SIG.SIDEWAYS, "flat"
        return v


_Q_KEYS = ("q_n", "q_imb", "q_imb_rule", "q_pressure_ema")


class ActivityLens:
    """Tick-volume activity (V1-T56). Direction-blind: quiet for this time
    of day → SIDEWAYS, otherwise abstains. Flags for exits / analysis only."""

    name = "activity"

    def __init__(self, quiet: float = ACT_QUIET, active: float = ACT_ACTIVE,
                 tail: int = ACT_TAIL) -> None:
        self.quiet, self.active, self.tail = float(quiet), float(active), int(tail)

    def update(self, ind: IndData, t: T_SIG, ctx: RegimeContext) -> RegimeView:
        v = RegimeView(lens=self.name)
        sh, n = ctx.shift, len(ind.tick_volume)
        if n < ACT_MIN_BARS + sh or not (len(ind.high) == len(ind.low) == len(ind.close) == n):
            v.reason = "warmup"
            return v
        m = min(n, self.tail + sh)
        tail = lambda s: np.asarray(s, dtype=float)[-m:]  # noqa: E731
        snap = tick_volume_snapshot([], tail(ind.high), tail(ind.low), tail(ind.close),
                                    tail(ind.tick_volume), shift=sh)
        tod = _f(ctx.rvol_tod)
        v.values = {
            "ticks": snap.ticks, "rvol5": snap.rvol5, "rvol15": snap.rvol15,
            "rvol30": snap.rvol30, "rvol_tod": tod, "spike": snap.spike,
            "effort_ratio": snap.effort_ratio, "effort_state": snap.effort_state,
            "vpa": snap.vpa, "clv_imbalance": snap.imbalance, "delta_ema": snap.delta_ema,
            "absorption": float(snap.effort_state == -1.0) if snap.effort_state == snap.effort_state else _NAN,
            "thin": float(snap.effort_state == 1.0) if snap.effort_state == snap.effort_state else _NAN,
        }
        q = getattr(ind, "quote_bar", None) or {}
        for k in _Q_KEYS:
            v.values[k] = _f(q.get(k, _NAN))
        v.values["q_mid_range_pips"] = _f(q.get("q_mid_range", _NAN))
        qn, tk = v.values["q_n"], snap.ticks
        v.values["q_coverage"] = qn / tk if qn == qn and tk == tk and tk > 0 else _NAN
        if snap.rvol30 == snap.rvol30 and snap.rvol30 >= TV_SPIKE:
            v.energy = "spike"
        elif tod != tod:
            v.reason = "warmup"
            return v
        else:
            v.energy = "quiet" if tod < self.quiet else ("active" if tod > self.active else "normal")
        v.reason = v.energy
        if tod == tod:
            v.strength = min(tod / (2.0 * self.active), 1.0)
        if v.energy == "quiet":
            v.state = SIG.SIDEWAYS
        return v


def default_lenses(er_on: float = REG_ER_ON, er_off: float = REG_ER_OFF,
                   trend: Tuple[int, float, int] = (REG_TREND_EMA, REG_TREND_MIN, REG_TREND_SPAN)
                   ) -> List[RegimeLens]:
    return [StructureLens(), EfficiencyLens(er_on, er_off), AtrSlopeLens(), VolatilityLens(),
            AdxLens(), MaLens(), KineticLens(), DistributionLens(), TrendLens(*trend),
            ActivityLens()]


# ============================================================ policies
PolicyFn = Callable[[MarketRegime], Tuple[SIG, str]]


def _view(mr: MarketRegime, name: str) -> RegimeView:
    return mr.views.get(name) or RegimeView(lens=name)


def structure_only(mr: MarketRegime) -> Tuple[SIG, str]:
    v = _view(mr, "structure")
    return v.state, v.reason


def structure_eff_veto(mr: MarketRegime) -> Tuple[SIG, str]:
    """Structure direction unless broken or the efficiency lens is choppy."""
    s, e = _view(mr, "structure"), _view(mr, "efficiency")
    if s.state == SIG.NOSIG:
        return SIG.NOSIG, "warmup"
    if s.state == SIG.SIDEWAYS:
        return SIG.SIDEWAYS, "structure_broken"
    if e.reason == "choppy":
        return SIG.SIDEWAYS, "choppy"
    return s.state, "trend"


def majority(k: int = 4, lenses: Sequence[str] = DIRECTION_LENSES) -> PolicyFn:
    def fn(mr: MarketRegime) -> Tuple[SIG, str]:
        ready = [_view(mr, n).state for n in lenses if _view(mr, n).state != SIG.NOSIG]
        if not ready:
            return SIG.NOSIG, "warmup"
        up, dn = ready.count(SIG.BUY), ready.count(SIG.SELL)
        if up >= k and up > dn:
            return SIG.BUY, f"majority {up}/{len(ready)}"
        if dn >= k and dn > up:
            return SIG.SELL, f"majority {dn}/{len(ready)}"
        return SIG.SIDEWAYS, f"no majority {up}/{dn}/{len(ready)}"
    return fn


def sideways_veto(base: PolicyFn, vetoes: Sequence[str]) -> PolicyFn:
    def fn(mr: MarketRegime) -> Tuple[SIG, str]:
        st, why = base(mr)
        if st in (SIG.BUY, SIG.SELL):
            for n in vetoes:
                if _view(mr, n).state == SIG.SIDEWAYS:
                    return SIG.SIDEWAYS, f"veto:{n}"
        return st, why
    return fn


def firewall_sideways(conditions: Sequence[Tuple[str, str]]) -> PolicyFn:
    """Direction-blind firewall policy (V1-T55): SIDEWAYS when any (lens,
    reason) condition holds, NOSIG while the volatility lens warms up,
    otherwise SIG.TRADE ("open"). Never returns BUY / SELL: direction
    belongs to the inner signal (user decision, TASK 30)."""
    def fn(mr: MarketRegime) -> Tuple[SIG, str]:
        if _view(mr, "volatility").reason in ("warmup", "") or not mr.views:
            return SIG.NOSIG, "warmup"
        for lens, reason in conditions:
            if _view(mr, lens).reason == reason:
                return SIG.SIDEWAYS, reason
        return SIG.TRADE, "open"
    return fn


def firewall_trend(alive: Sequence[Tuple[str, str]] = ()) -> PolicyFn:
    """Firewall policy (V1-T55 rev 3): a trend must EXIST, either side —
    trend lens UP / DOWN → SIG.TRADE ("up" / "down"), flat → SIDEWAYS. The
    side is not compared with the inner signal (user decision). ``alive``
    conditions (lens, reason) are checked first and give SIDEWAYS."""
    def fn(mr: MarketRegime) -> Tuple[SIG, str]:
        if alive:
            if _view(mr, "volatility").reason in ("warmup", "") or not mr.views:
                return SIG.NOSIG, "warmup"
            for lens, reason in alive:
                if _view(mr, lens).reason == reason:
                    return SIG.SIDEWAYS, reason
        tv = _view(mr, "trend")
        if tv.state in (SIG.BUY, SIG.SELL):
            return SIG.TRADE, tv.reason
        if tv.state == SIG.SIDEWAYS:
            return SIG.SIDEWAYS, tv.reason or "flat"
        return SIG.NOSIG, "warmup"
    return fn


# Firewall policies (V1-T55; never aligned with the signal, used by
# capp.strategies.firewall.MarketFirewall, not as consensus):
#   dead    = volatility lens: ATR < REG_VOL_DEAD × slow ATR (pips)
#   whipsaw = distribution lens: heavy slope tails both sides
FIREWALL_POLICIES: Dict[str, PolicyFn] = {
    "fw_dead_or_whipsaw": firewall_sideways((("volatility", "dead"), ("distribution", "whipsaw"))),
    "fw_whipsaw": firewall_sideways((("distribution", "whipsaw"),)),
    "fw_dead": firewall_sideways((("volatility", "dead"),)),
    # rev 3: a trend must exist (|EMA15 slope| > 0.1 pips/bar, either side)
    "fw_trend": firewall_trend(),
    "fw_trend_alive": firewall_trend((("volatility", "dead"), ("distribution", "whipsaw"))),
}
DEFAULT_FIREWALL_POLICY = "fw_dead_or_whipsaw"


def fw_quiet(mr: MarketRegime) -> Tuple[SIG, str]:
    """Firewall VOLUME stage policy (V1-T56): activity lens quiet →
    SIDEWAYS; warm-up (no time-of-day RVOL yet) → NOSIG; else TRADE."""
    v = _view(mr, "activity")
    if v.state == SIG.SIDEWAYS:
        return SIG.SIDEWAYS, v.reason or "quiet"
    if v.reason in ("warmup", "") or v.reason.startswith("error"):
        return SIG.NOSIG, "warmup"
    return SIG.TRADE, v.reason


FW_VOLUME_POLICIES: Dict[str, PolicyFn] = {"fw_quiet": fw_quiet}
DEFAULT_FW_VOLUME_POLICY = "fw_quiet"

POLICIES: Dict[str, PolicyFn] = {
    **FIREWALL_POLICIES,
    "structure_only": structure_only,
    "structure_eff_veto": structure_eff_veto,
    "majority": majority(),
    "structure_eff_veto+dist": sideways_veto(structure_eff_veto, ("distribution",)),
    # V1-T54 step 4 candidate: also SIDEWAYS when the volatility lens says
    # "dead" (ATR < REG_VOL_DEAD × slow ATR, both pips) — best SIDEWAYS
    # detector in regime_eval (next 30 bars move ~35 % less)
    "structure_eff_veto+vol": sideways_veto(structure_eff_veto, ("volatility",)),
}
DEFAULT_POLICY = "structure_eff_veto"
POLICY_VERSION = 1


# ============================================================ tracker
class RegimeTracker:
    """Runs every lens for one closed bar and applies the consensus policy.
    Stateless apart from the SwingStructure passed in the context."""

    def __init__(self, lenses: Optional[List[RegimeLens]] = None,
                 policy: str = DEFAULT_POLICY) -> None:
        if policy not in POLICIES:
            raise ValueError(f"policy must be one of {tuple(POLICIES)}")
        self.lenses = lenses if lenses is not None else default_lenses()
        self.policy = policy

    def update(self, ind: IndData, t: T_SIG, ctx: RegimeContext) -> MarketRegime:
        mr = MarketRegime()
        for lens in self.lenses:
            try:
                mr.views[lens.name] = lens.update(ind, t, ctx)
            except Exception as e:  # noqa: BLE001 — one bad lens must not stop the panel
                mr.views[lens.name] = RegimeView(lens=lens.name, reason=f"error:{type(e).__name__}")
        states = [v.state for v in mr.views.values()]
        mr.agree_up, mr.agree_down = states.count(SIG.BUY), states.count(SIG.SELL)
        mr.agree_side = states.count(SIG.SIDEWAYS)
        mr.consensus, mr.consensus_reason = POLICIES[self.policy](mr)
        mr.consensus_policy = f"{self.policy}@v{POLICY_VERSION}"
        return mr


# ============================================================ logging helpers
_LABEL = {SIG.BUY: "UP", SIG.SELL: "DOWN", SIG.SIDEWAYS: "SIDE", SIG.NOSIG: "—", SIG.TRADE: "OPEN"}


def regime_label(s: SIG) -> str:
    return _LABEL.get(s, s.name if isinstance(s, SIG) else str(s))


def regime_line(mr: MarketRegime) -> str:
    """Compact one-line summary for the trade log."""
    parts = []
    for name, v in mr.views.items():
        tag = v.energy if (name in ("volatility", "activity") and v.energy) else regime_label(v.state)
        parts.append(f"{name}={tag}" + (f":{v.reason}" if v.reason and v.reason != tag else ""))
    return (f"{regime_label(mr.consensus)} ({mr.consensus_policy}: {mr.consensus_reason}) "
            f"up={mr.agree_up} down={mr.agree_down} side={mr.agree_side} | " + " ".join(parts))


def regime_fields(mr: MarketRegime) -> Dict[str, object]:
    """Flat dict for CSV rows: consensus, counts, then per lens <lens>_state,
    _dir, _strength, _energy, _reason and <lens>_<value>, then x_<extras>."""
    out: Dict[str, object] = {
        "consensus": regime_label(mr.consensus), "consensus_policy": mr.consensus_policy,
        "consensus_reason": mr.consensus_reason, "agree_up": mr.agree_up,
        "agree_down": mr.agree_down, "agree_side": mr.agree_side,
    }
    for name, v in mr.views.items():
        out[f"{name}_state"] = regime_label(v.state)
        out[f"{name}_dir"] = v.direction
        out[f"{name}_strength"] = v.strength
        out[f"{name}_energy"] = v.energy
        out[f"{name}_reason"] = v.reason
        for k, x in v.values.items():
            out[f"{name}_{k}"] = x
    for k, x in mr.extras.items():
        out[f"x_{k}"] = x
    return out
