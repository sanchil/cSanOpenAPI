"""Slope thermostat (TASK 42): port of MQ4 SlopeDouble::tradeSlopeSIG
("tradeSlopeSIG_v8, Pure Sentiment thermostat"), the version HSIG actually
called (tradeSlopeSIG_v5 is commented out at the call site).

Two aligned MAs, fast and slow (MQ4: IMA120 / IMA240), slopes over 5 bars in
pips/bar (slope_val val1). ratio = fast / slow.
  flat:      not in trade and |slow| < entry_gate      → NOSIG
             in trade and |slow| < exit_gate           → CLOSE (structural floor)
  veto:      not in trade and |slow| / ATR ≤ veto_atr · (1 − 0.12 k) → NOSIG
             (k = atrKineticNorm = ATR pips / (30 · sqrt(max(TF/15, 1))), clamped 0..1)
  spark:     not in trade and ratio > spark (1.12)     → BUY / SELL by fast sign,
             peak = min(ratio, peak_cap)
  flow:      in trade: peak = max(peak, ratio); ratio ≥ peak · leash → BUY / SELL (hold)
             leash = 0.65 + 0.25 · clamp((|slow| − entry_gate) / speed_span, 0, 1)
  exhaustion: ratio < peak · leash for decay_bars bars in a row → CLOSE
             (a bar back above the leash = revival, resets the count)
The signal keeps its own "in trade" state (peak > 0), as in MQ4, per symbol.

Deviations from MQ4 (documented, TASK 42 review docs/task42_trade_slope_review.md):
  1. Units. MQ4 divided the pips/bar slope by the pip size again (absSlowPips),
     so ENTRY 7 / EXIT 5 meant 0.07 / 0.05 pips/bar on JPY (0.0007 on EURUSD);
     the veto compared pips/bar with a price-unit ATR (a no-op on JPY). Here all
     gates are pips/bar; defaults reproduce MQ4's effective JPY values
     (entry 0.07, exit 0.05, speed span 0.18) and the veto is ATR-normalised
     (|slow| / ATR pips), default 0.0 = off, as it effectively was on JPY.
  2. Ghost entry. MQ4 set peak = ratio before the spark test, so a ratio in
     (0, 1.12] returned NOSIG but left peak > 0: the next bar was "in trade" and
     returned BUY / SELL without ever passing the spark. Fixed: the peak only
     moves in trade or at a spark (ghost_entry=True restores MQ4).
  3. decay_bars (TASK 42 intent: exit on sustained decay, not one bar).
     decay_bars=1 = MQ4. require_order=True (TASK 42: fast MA above the slow MA
     for BUY) is an opt-in spark condition; MQ4 had none.
Bars are deduplicated by bar time, so reseeds don't double-step the state.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Tuple

from csys.ctypes import SIG

from capp.signals.stats import mql_at, mql_index, resolve_pip, slope_val


@dataclass
class ThermoState:
    peak: float = 0.0          # > 0 = in trade (MQ4 m_peakRatio)
    side: SIG = SIG.NOSIG
    decayed: int = 0           # consecutive bars below the leash
    last_time: Any = None
    last_sig: SIG = SIG.NOSIG
    info: Dict[str, float] = field(default_factory=dict)


class SlopeThermostat:
    def __init__(self, fast: int = 120, slow: int = 240, *, span: int = 5,
                 entry_gate: float = 0.07, exit_gate: float = 0.05, speed_span: float = 0.18,
                 spark: float = 1.12, peak_cap: float = 2.0, leash_min: float = 0.65,
                 leash_add: float = 0.25, veto_atr: float = 0.0, decay_bars: int = 1,
                 require_order: bool = False, ghost_entry: bool = False) -> None:
        self.fast, self.slow, self.span = int(fast), int(slow), int(span)
        self.entry_gate, self.exit_gate, self.speed_span = entry_gate, exit_gate, speed_span
        self.spark, self.peak_cap = spark, peak_cap
        self.leash_min, self.leash_add = leash_min, leash_add
        self.veto_atr, self.decay_bars = veto_atr, max(1, int(decay_bars))
        self.require_order, self.ghost_entry = require_order, ghost_entry
        self._st: Dict[int, ThermoState] = {}

    def reset(self, symbol_id: Optional[int] = None) -> None:
        if symbol_id is None:
            self._st.clear()
        else:
            self._st.pop(int(symbol_id), None)

    def state(self, symbol_id: int) -> ThermoState:
        return self._st.setdefault(int(symbol_id), ThermoState())

    def update(self, ind: Any, shift: int = 1) -> SIG:
        """One closed bar → BUY / SELL (in trade, hold) / CLOSE / NOSIG."""
        sid = int(getattr(ind, "symbol_id", 0) or 0)
        st = self.state(sid)
        try:
            t = ind.time[mql_index(len(ind.time), shift)]
        except (IndexError, TypeError):
            t = None
        if t is not None and st.last_time is not None and t <= st.last_time:
            return st.last_sig                      # same / older bar (reseed)
        st.last_time = t
        st.last_sig = sig = self._step(ind, shift, st)
        return sig

    # ------------------------------------------------------------------
    def _step(self, ind: Any, sh: int, st: ThermoState) -> SIG:
        pip = resolve_pip(getattr(ind, "pip_size", 0.0), getattr(ind, "point", 0.0))
        f = slope_val(getattr(ind, f"ima{self.fast}"), self.span, self.span, sh,
                      pip_size=pip).val1
        s = slope_val(getattr(ind, f"ima{self.slow}"), self.span, self.span, sh,
                      pip_size=pip).val1
        if any(isinstance(x, float) and math.isnan(x) for x in (f, s)) or s == 0:
            return SIG.NOSIG
        ratio, a_s = f / s, abs(s)
        in_trade = st.peak > 0
        st.info = {"fast": f, "slow": s, "ratio": ratio, "peak": st.peak}
        # structural floor
        if in_trade and a_s < self.exit_gate:
            return self._close(st)
        if not in_trade and a_s < self.entry_gate:
            return SIG.NOSIG
        # regime veto (entries only)
        if not in_trade and self.veto_atr > 0:
            atr_p = _at(ind.atr, sh) / pip
            k = _kinetic_norm(atr_p, float(getattr(ind, "period", 60) or 60))
            if not atr_p > 0 or a_s / atr_p <= self.veto_atr * (1.0 - 0.12 * k):
                return SIG.NOSIG
        side = SIG.BUY if f > 0 else SIG.SELL
        if not in_trade:
            if self.ghost_entry and ratio > st.peak:     # MQ4 defect, opt-in
                st.peak = ratio
            if ratio > self.spark and self._order_ok(ind, sh, side):
                st.peak, st.side, st.decayed = min(ratio, self.peak_cap), side, 0
                return side
            if self.ghost_entry and st.peak > 0:
                st.side = side
            return SIG.NOSIG
        st.peak = max(st.peak, ratio)
        speed = max(0.0, min(1.0, (a_s - self.entry_gate) / self.speed_span))
        leash = self.leash_min + self.leash_add * speed
        st.info.update(peak=st.peak, leash=leash)
        if ratio >= st.peak * leash:
            st.decayed = 0
            st.side = side
            return side
        st.decayed += 1
        if st.decayed >= self.decay_bars:
            return self._close(st)
        return st.side                                    # decaying, not yet closed

    def _close(self, st: ThermoState) -> SIG:
        st.peak, st.side, st.decayed = 0.0, SIG.NOSIG, 0
        return SIG.CLOSE

    def _order_ok(self, ind: Any, sh: int, side: SIG) -> bool:
        if not self.require_order:
            return True
        a, b = _at(getattr(ind, f"ima{self.fast}"), sh), _at(getattr(ind, f"ima{self.slow}"), sh)
        return (a > b) if side == SIG.BUY else (a < b)


def _at(series, sh: int) -> float:
    try:
        return float(mql_at(series, sh))
    except (IndexError, TypeError, ValueError):
        return float("nan")


def _kinetic_norm(atr_pips: float, period_s: float) -> float:
    """MQ4 MarketMetrics::atrKineticNorm: ATR pips / (30 · sqrt(max(TF min / 15, 1)))."""
    ceil = 30.0 * math.sqrt(max(period_s / 60.0 / 15.0, 1.0))
    return min(max(atr_pips / ceil, 0.0), 1.0) if atr_pips == atr_pips else 0.0


class KineticThermostat(SlopeThermostat):
    """Kinetic hold (TASK 43): MQ4 kineticAccelerationSIG's premise with the
    hold / decay-persistence exit of the TASK 43 description. ONE MA (period),
    two slopes of it ending at the same bar: active f over fast_span (5) and
    average s over slow_span (21), pips/bar (slope_val val1 / val2).
      r = (f − s) / s   (> 0: the active end is spreading away from the average)
      flat:  |s| ≤ flat (pips/bar; MQ4 0.015) → in trade CLOSE (MQ4: close on
             flat), else NOSIG
      entry: flat book, f·s > 0 and r ≥ open_limit (MQ4 −0.05) → BUY / SELL by sign
      hold:  slow side unchanged and r ≥ close_limit → hold (decay count reset)
      exit:  s turned against the trade → CLOSE; r < close_limit for
             decay_bars bars in a row → CLOSE (decay_bars=1 = MQ4, which is
             stateless and closes on the first bar)
    MQ4 has no in-trade state: it re-emits BUY / SELL every bar r ≥ −0.05 and
    NOSIG in the hold band; with one position and NOSIG = hold the two agree
    when decay_bars=1. Thresholds stay MQ4's pips/bar (no ATR scaling; v1 / v2
    in SanSignals are the ATR-normalised redesigns)."""

    def __init__(self, period: int = 30, *, fast_span: int = 5, slow_span: int = 21,
                 flat: float = 0.015, open_limit: float = -0.05, close_limit: float = -0.2,
                 decay_bars: int = 1) -> None:
        super().__init__(period, period, span=fast_span, decay_bars=decay_bars)
        self.period, self.slow_span = int(period), int(slow_span)
        self.flat, self.open_limit, self.close_limit = flat, open_limit, close_limit

    def _step(self, ind: Any, sh: int, st: ThermoState) -> SIG:
        pip = resolve_pip(getattr(ind, "pip_size", 0.0), getattr(ind, "point", 0.0))
        d = slope_val(getattr(ind, f"ima{self.period}"), self.span, self.slow_span, sh, pip_size=pip)
        f, s = d.val1, d.val2
        if any(isinstance(x, float) and math.isnan(x) for x in (f, s)):
            return SIG.NOSIG
        in_trade = st.side in (SIG.BUY, SIG.SELL)
        if abs(s) <= self.flat:
            return self._close(st) if in_trade else SIG.NOSIG
        r = (f - s) / s
        st.info = {"fast": f, "slow": s, "r": r}
        if not in_trade:
            if f * s > 0 and r >= self.open_limit:
                st.side, st.decayed, st.peak = (SIG.BUY if f > 0 else SIG.SELL), 0, 1.0
                return st.side
            return SIG.NOSIG
        if (s > 0) != (st.side == SIG.BUY):
            return self._close(st)
        if r >= self.close_limit:
            st.decayed = 0
            return st.side
        st.decayed += 1
        return self._close(st) if st.decayed >= self.decay_bars else st.side


class SlopeRetention(SlopeThermostat):
    """Slope retention (TASK 44): MQ4 SlopeSingle::analyze (slopeAnalyzerSIG,
    called on the IMA120 slope) — closeOnProfitPercentageSIG with |slope| in
    place of profit, on ONE MA. s = slope over span bars (pips/bar).
      entry: flat book, |s| > entry_gate (and > atr_entry · ATR pips) → BUY / SELL by sign
      hold:  peak = max(peak, d·s); retention line = peak · leash, leash fixed
             or MQ4's dynamic 0.65 + 0.25 · clamp((peak − entry_gate) / 0.18)
      exit:  |s| < exit_gate (floor) → CLOSE; d·s < line for decay_bars bars
             in a row → CLOSE (a bar back above resets; decay_bars=1 = MQ4)
    follow(ind, side) is the exit-only mode for a position opened by another
    signal: tracking starts at the fill, the peak floor is exit_gate, so a
    slope that never supports the trade also counts as decay.
    Deviations from MQ4: pips throughout (MQ4 divided the pips/bar slope by the
    pip size again: ENTRY 7 / EXIT 5.6 meant 0.07 / 0.056 pips/bar on JPY, and
    its ATR test max(0.5·ATR pips, 1) compared those ×100 units with ATR pips:
    ≈ 0.01 pips/bar, i.e. off; default atr_entry=0); decay_bars and follow()
    are TASK 44 additions."""

    def __init__(self, period: int = 120, *, span: int = 5, entry_gate: float = 0.07,
                 exit_gate: float = 0.056, atr_entry: float = 0.0, leash: Optional[float] = None,
                 decay_bars: int = 1) -> None:
        super().__init__(period, period, span=span, entry_gate=entry_gate, exit_gate=exit_gate,
                         decay_bars=decay_bars)
        self.period, self.atr_entry, self.leash = int(period), atr_entry, leash

    def _slope(self, ind: Any, sh: int) -> float:
        pip = resolve_pip(getattr(ind, "pip_size", 0.0), getattr(ind, "point", 0.0))
        return slope_val(getattr(ind, f"ima{self.period}"), self.span, self.span, sh, pip_size=pip).val1

    def _line(self, peak: float) -> float:
        lf = self.leash if self.leash is not None else \
            self.leash_min + self.leash_add * max(0.0, min(1.0, (peak - self.entry_gate) / self.speed_span))
        return peak * lf

    def _hold(self, st: ThermoState, s: float) -> SIG:
        d = 1.0 if st.side == SIG.BUY else -1.0
        st.peak = max(st.peak, d * s)
        st.info = {"slope": s, "peak": st.peak, "line": self._line(st.peak)}
        if d * s >= self._line(st.peak):
            st.decayed = 0
            return st.side
        st.decayed += 1
        return self._close(st) if st.decayed >= self.decay_bars else st.side

    def _step(self, ind: Any, sh: int, st: ThermoState) -> SIG:
        s = self._slope(ind, sh)
        if s != s:
            return SIG.NOSIG
        if st.side in (SIG.BUY, SIG.SELL):
            if abs(s) < self.exit_gate:
                return self._close(st)
            return self._hold(st, s)
        if abs(s) <= self.entry_gate:
            return SIG.NOSIG
        if self.atr_entry > 0:
            pip = resolve_pip(getattr(ind, "pip_size", 0.0), getattr(ind, "point", 0.0))
            if not abs(s) > self.atr_entry * _at(ind.atr, sh) / pip:
                return SIG.NOSIG
        st.side, st.peak, st.decayed = (SIG.BUY if s > 0 else SIG.SELL), abs(s), 0
        return st.side

    def follow(self, ind: Any, side: SIG, shift: int = 1) -> SIG:
        """Exit-only: CLOSE when the slope has decayed below the retention line
        of its peak since the fill for decay_bars bars; else the side / NOSIG."""
        sid = int(getattr(ind, "symbol_id", 0) or 0)
        st = self.state(sid)
        if side not in (SIG.BUY, SIG.SELL):
            st.side, st.peak, st.decayed = SIG.NOSIG, 0.0, 0
            return SIG.NOSIG
        try:
            t = ind.time[mql_index(len(ind.time), shift)]
        except (IndexError, TypeError):
            t = None
        if t is not None and st.last_time is not None and t <= st.last_time and st.side == side:
            return st.last_sig
        st.last_time = t
        s = self._slope(ind, shift)
        if s != s:
            return side
        if st.side != side:
            st.side, st.peak, st.decayed = side, self.exit_gate, 0
        st.last_sig = sig = self._hold(st, s)
        return sig
