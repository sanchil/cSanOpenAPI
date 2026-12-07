"""
SanSignals / HSIG core — design.txt execution path.

Migrated from:
  SanSignals::kineticAccelerationSIG
  (+ kinetic_acceleration_sig_v1 — intentional redesign, TASKS.txt TASK 3/4)
  (+ kinetic_acceleration_sig_v2 — tail vs. history, TASKS.txt TASK 9)

Deviation (V1-T26/T27): SanSignals keeps per-(symbol, series) flat-regime
state for kinetic_acceleration_sig_v1 hysteresis; MQ4 SanSignals is stateless.
Not MQ4 (V1-T29/T31): peak_trough_sig — market structure from find_extrema
peaks and troughs weighted equally (score = peak trend + trough trend), with
a close-beyond-zone break override; computed in init_sig, read by Strategy_8.
Not MQ4 (V1-T44): pt_mode="swing" — a per-symbol stateful swing-structure
regime (capp.signals.swing.SwingStructure, ATR zigzag + break of
structure), fed each closed bar once.
Not MQ4 (V1-T46, TASK 27): peak_trough_sig_v2 — weighted candle-body vote
(capp.signals.body_vote): t-1's body top / bottom against t-2..t-6,
exponential position weights, peaks and troughs must agree, gated by the
ima14 slope sign. Always computed into T_SIG.peak_trough_sig_v2;
pt_mode="candle" (default) makes it peak_trough_sig, read by Strategy_8.
Not MQ4 (V1-T32): kinetic_acceleration_sig_v2 — stateless, compares the
5-bar tail slope with the 16 bars before it, on ima{kin_v2_period} (default
120, faster than MQ4's ima240); read by Strategy_9.
Not MQ4 (V1-T34): slope_distribution_sig — shape of the 1-bar close-slope
distribution (Kelly skew + median side, two-sided tail veto). Computed in
init_sig; no strategy reads it yet.
Ported in pips (V1-T60, TASK 35): close_on_profit_percentage_sig —
SanSignals::closeOnProfitPercentageSIG profit-retention exit; stateless, the
caller passes current and peak profit. Not part of init_sig / T_SIG (it needs
position state); no strategy reads it yet.
  SanSignals::fastSlowSIG
  HSIG::fuseSIG
  HSIG::initSIG  (fast path: fsig* + base/slope30 kinetic + fused fastSIG)

Call once per cycle after indicators are refreshed on IndData.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from itertools import islice
from typing import Dict, Optional, Sequence, Tuple

from csys.ctypes import DTYPE, IndData, SIG, T_SIG

from capp.physics import find_extrema

from .body_vote import (
    PT2_DECAY,
    PT2_LOOKBACK,
    PT2_TREND_MA,
    PT2_TREND_SPAN,
    peak_trough_sig_v2 as _peak_trough_sig_v2,
)
from .stats import mql_at, resolve_pip, slope_distribution, slope_val
from capp.tick_volume import TodRVOL
from .regime import (DEFAULT_POLICY, REG_ER_OFF, REG_ER_ON, REG_TREND_EMA, REG_TREND_MIN, REG_TREND_SPAN,
                     RegimeContext, RegimeTracker, default_lenses)
from .slope_thermostat import SlopeRetention, SlopeThermostat
from .swing import SwingStructure

# MQ4 SS::update slope windows (fast, wide) for baseSlope / slope30
SLOPE_DENOM = 5
SLOPE_DENOM_WIDE = 21

# kinetic_acceleration_sig_v1 defaults (not MQ4; untuned starting points).
# All "trend" / "acc" values are ATR per bar (slopes in pips/bar ÷ ATR pips).
# Flat band: 0.015 pips/bar (MQ4 fixed cutoff) is ~0.015 ATR/bar on an M1
# major with ~1 pip ATR, so 0.01/0.02 brackets it.
KIN_V1_FLAT_ENTER = 0.01   # trending → flat when |s|/ATR drops below this
KIN_V1_FLAT_EXIT = 0.02    # flat → trending when |s|/ATR reaches this
# mode="acc" (default, V1-T27): acc = sign(s)·(f - s)/ATR
#   open +0.002 ≈ ratio +0.05..+0.10 at s = 0.02..0.04 ATR/bar
#   close 0.010 / 0.015 ≈ ratio -0.20 / -0.30 at s = 0.05 ATR/bar
KIN_V1_OPEN_ACC = 0.002
KIN_V1_CLOSE_ACC_BASE = 0.010
KIN_V1_CLOSE_ACC_SLOPE30 = 0.015
# mode="ratio" (V1-T26 baseline, kept for walk-forward comparison): f/s - 1
KIN_V1_OPEN_LIMIT = 0.0
KIN_V1_CLOSE_LIMIT_BASE = -0.20
KIN_V1_CLOSE_LIMIT_SLOPE30 = -0.30
KIN_V1_MODES = ("acc", "ratio")
_KIN_V1_EPS = 1e-9         # float tolerance on the gates

# kinetic_acceleration_sig_v2 defaults (not MQ4; untuned, V1-T32). ATR per bar.
KIN_V2_FLAT = 0.02         # |tail| >= this: tail has energy, may enter
KIN_V2_STALL = 0.01        # |tail| <  this: tail stalled → CLOSE / SIDEWAYS
KIN_V2_OPEN = 0.01         # tail must beat history by this much to enter
KIN_V2_CLOSE = -0.03       # tail slower than history by this much → CLOSE
KIN_V2_PERIOD = 120        # ima period the slopes are taken on
KIN_V2_PERIODS = (5, 14, 20, 30, 60, 120, 240, 500)
# v2 flip guard (TASK 13 critique, 2026-12-04): a tail that has turned against
# the history (f·old < 0) reads as a strong reversal (accel = |f| + |old|), so a
# shallow pullback in a strong trend can fire a counter-trend entry. All off
# by default (behaviour unchanged).
KIN_V2_FLIP_RATIO = 0.0     # flipped entry needs |f| >= ratio · |old|
KIN_V2_FLIP_MAS = ()        # flipped entry needs these IMAs' 5-bar slopes on the new side
KIN_V2_FLIP_BARS = 1        # flipped entry needs this many flipped bars in a row

# slope_distribution_sig defaults (not MQ4; V1-T34). Calibrated on synthetic
# Gaussian slopes at 59 samples: |Kelly| p95 ≈ 0.25, min tail ratio p95 ≈ 2.2.
SD_BARS = 60               # closed bars → 59 one-bar slopes
SD_SKEW = 0.25             # |Kelly skewness| needed for BUY / SELL
SD_TAIL = 2.6              # both tail ratios above this → NOTRADE (whipsaw)

# close_on_profit_percentage_sig defaults (MQ4 SanSignals::closeOnProfitPercentageSIG,
# V1-T60). MQ4 worked in account USD; ported in pips (user rule). TAKE_PROFIT
# was an MQ4 input of 1.4 USD ≈ 2.2 pips at 10k USDJPY (0.633 USD/pip).
COPP_PERCENTAGE = 0.05     # give back this share of the peak → CLOSE (keep 95 %)
COPP_CLOSE_PIPS = 2.2      # MQ4 closeProfit (TAKE_PROFIT) in pips
COPP_ARM_FACTOR = 1.2      # armed once (1 − pct) × peak > factor × close_pips

# close_on_loss_percentage_sig defaults (TASK 52, EXIT 8; not MQ4, the mirror of
# closeOnProfitPercentageSIG). Pips. Not wired into any strategy.
COLP_PERCENTAGE = 0.20     # new max loss > (1 + pct) × reference max loss → CLOSE
COLP_ARM_PIPS = 10.0       # reference floor: losses below this are never judged
COLP_MODES = ("swing", "step")

# peak_trough_sig defaults (not MQ4; untuned starting points, V1-T29).
PT_ORDER = 5               # find_extrema order (distinct values each side)
PT_LOOKBACK = 240          # closed bars scanned for extrema
PT_ZONE_ATR = 0.5          # peaks within this many ATRs are the same zone
# "swing" (V1-T44) is stateful; "candle" (V1-T46) = peak_trough_sig_v2
PT_MODES = ("peaks", "structure", "swing", "candle")
PT2_TREND_MAS = (5, 14, 20, 30, 60, 120, 240, 500)


@dataclass
class LossTracker:
    """Per-position loss measures for close_on_loss_percentage_sig (TASK 52).
    Feed update(curr_pips) once per closed bar while a position is open; call
    reset() when it closes. All values in pips, losses >= 0.

      loss      current loss (max(0, −profit))
      max_loss  deepest loss since entry (MAE)
      ref_loss  reference for the exit:
                  mode "swing": the max loss marked when the loss last started
                                to recover (a lower low must beat it)
                  mode "step":  the max loss as of the previous bar (a sudden
                                deepening must beat it)
      recovery  1 − loss / max_loss (0 at the low, 1 back at break-even)
      depth     loss / max(ref_loss, arm) (> 1 + pct means CLOSE)
    """
    mode: str = "swing"
    loss: float = 0.0
    max_loss: float = 0.0
    ref_loss: float = 0.0
    bars: int = 0

    def __post_init__(self) -> None:
        if self.mode not in COLP_MODES:
            raise ValueError(f"mode must be one of {COLP_MODES}")

    def reset(self) -> None:
        self.loss = self.max_loss = self.ref_loss = 0.0
        self.bars = 0

    def update(self, curr_pips: float) -> float:
        """Record this bar's profit; return the reference to judge it with."""
        if curr_pips != curr_pips:
            return self.ref_loss
        loss = max(0.0, -float(curr_pips))
        prev_max = self.max_loss
        if self.mode == "step":
            ref = prev_max
        else:
            # the loss recovered last bar from a low → that low is the new reference
            if self.bars and self.loss < prev_max:
                self.ref_loss = max(self.ref_loss, prev_max)
            ref = self.ref_loss
        self.loss, self.max_loss, self.bars = loss, max(prev_max, loss), self.bars + 1
        self.ref_loss = ref if self.mode == "step" else self.ref_loss
        return ref

    def recovery(self) -> float:
        return 1.0 - self.loss / self.max_loss if self.max_loss > 0 else 1.0

    def depth(self, arm_pips: float = COLP_ARM_PIPS) -> float:
        r = max(self.ref_loss, arm_pips)
        return self.loss / r if r > 0 else 0.0


class SanSignals:
    """Signal generators operating on an IndData snapshot (once per cycle)."""

    def __init__(
        self,
        default_shift: int = 1,
        *,
        kin_v1_mode: str = "acc",
        pt_mode: str = "candle",
        kin_v2_period: int = KIN_V2_PERIOD,
        kin_v2_flip_ratio: float = KIN_V2_FLIP_RATIO,
        kin_v2_flip_mas: Tuple[int, ...] = KIN_V2_FLIP_MAS,
        kin_v2_flip_bars: int = KIN_V2_FLIP_BARS,
        pt2_trend_ma: int = PT2_TREND_MA,
        pt2_lookback: int = PT2_LOOKBACK,
        pt2_decay: float = PT2_DECAY,
        regime_policy: str = DEFAULT_POLICY,
        regime_er: Tuple[float, float] = (REG_ER_ON, REG_ER_OFF),
        regime_trend: Tuple[int, float, int] = (REG_TREND_EMA, REG_TREND_MIN, REG_TREND_SPAN),
    ) -> None:
        # MQL SHIFT for closed-bar analysis (1 = previous bar if [0] is forming)
        self.default_shift = int(default_shift)
        if kin_v1_mode not in KIN_V1_MODES:
            raise ValueError(f"kin_v1_mode must be one of {KIN_V1_MODES}")
        self.kin_v1_mode = kin_v1_mode
        if pt_mode not in PT_MODES:
            raise ValueError(f"pt_mode must be one of {PT_MODES}")
        self.pt_mode = pt_mode
        if int(kin_v2_period) not in KIN_V2_PERIODS:
            raise ValueError(f"kin_v2_period must be one of {KIN_V2_PERIODS}")
        self.kin_v2_period = int(kin_v2_period)
        # v2 flip guard (off by default): ratio, confirming IMAs, persistence
        self.kin_v2_flip_ratio = float(kin_v2_flip_ratio)
        self.kin_v2_flip_mas = tuple(int(m) for m in kin_v2_flip_mas)
        if any(m not in KIN_V2_PERIODS for m in self.kin_v2_flip_mas):
            raise ValueError(f"kin_v2_flip_mas must be from {KIN_V2_PERIODS}")
        self.kin_v2_flip_bars = max(1, int(kin_v2_flip_bars))
        self._kin_v2_flip_run: Dict[int, Tuple[int, int]] = {}   # sid -> (side, flipped bars in a row)
        # peak_trough_sig_v2 (V1-T46): trend MA, candles compared, weight decay
        if int(pt2_trend_ma) not in PT2_TREND_MAS:
            raise ValueError(f"pt2_trend_ma must be one of {PT2_TREND_MAS}")
        self.pt2_trend_ma = int(pt2_trend_ma)
        self.pt2_lookback = int(pt2_lookback)
        self.pt2_decay = float(pt2_decay)
        # market regime panel (V1-T54): stateless lenses; structure reads _swing
        # trend lens (V1-T55 rev 3): (EMA period, min |slope| pips/bar, span bars)
        self.regime = RegimeTracker(default_lenses(*regime_er, trend=tuple(regime_trend)),
                                    policy=regime_policy)
        # V1-T56: streaming time-of-day RVOL per symbol (fed once per closed
        # bar in init_sig; seed_tod() adds older history) + last value
        self._tod: Dict[int, TodRVOL] = {}
        self._tod_val: Dict[int, Tuple[object, float]] = {}
        # kinetic_acceleration_sig_v1 flat regime per (symbol_id, series label)
        self._kin_v1_flat: Dict[Tuple[int, str], bool] = {}
        # pt_mode="swing" swing structure per symbol_id
        self._swing: Dict[int, SwingStructure] = {}
        # TASK 42 / V1-T66: MQ4 SlopeDouble::tradeSlopeSIG (IMA120 / IMA240), stateful per symbol
        self.slope_thermo = SlopeThermostat()
        # TASK 44 / V1-T68: MQ4 SlopeSingle::analyze (slopeAnalyzerSIG, IMA120 slope retention)
        self.slope_ret = SlopeRetention()

    def reset_state(self, symbol_id: Optional[int] = None) -> None:
        """Forget v1 flat-regime and swing-structure state (one symbol, or all)."""
        if symbol_id is None:
            self._kin_v1_flat.clear()
            self._swing.clear()
            self._kin_v2_flip_run.clear()
            self.slope_thermo.reset()
            self.slope_ret.reset()
        else:
            for key in [k for k in self._kin_v1_flat if k[0] == int(symbol_id)]:
                del self._kin_v1_flat[key]
            self._swing.pop(int(symbol_id), None)
            self._kin_v2_flip_run.pop(int(symbol_id), None)
            self.slope_thermo.reset(symbol_id)
            self.slope_ret.reset(symbol_id)

    # ------------------------------------------------------------------ primitives
    @staticmethod
    def fast_slow_sig(
        fast_sig: float,
        slow_sig: float,
        threshold_pct: float = 0.0005,
    ) -> SIG:
        """
        Universal PPO structural signal — SanSignals::fastSlowSIG.

        ppo = (fast - slow) / |slow|
        Reference currently gates on sign(ppo); threshold kept for API parity.
        """
        if math.isnan(fast_sig) or math.isnan(slow_sig):
            return SIG.NOSIG

        if abs(slow_sig) < 1e-6:
            if fast_sig > 0:
                return SIG.BUY
            if fast_sig < 0:
                return SIG.SELL
            return SIG.SIDEWAYS

        ppo = (fast_sig - slow_sig) / abs(slow_sig)
        # threshold_pct reserved for noise band (design currently uses sign only)
        _ = threshold_pct
        if ppo > 0:
            return SIG.BUY
        if ppo < 0:
            return SIG.SELL
        return SIG.SIDEWAYS

    # camelCase alias
    fastSlowSIG = fast_slow_sig

    @staticmethod
    def kinetic_acceleration_sig(
        fast_slope: float,
        slow_slope: float,
        trade_zone_check: float = 0.02,
        trade_close_limit: float = -0.08,
        func_label: str = "",
    ) -> SIG:
        """
        Kinetic acceleration engine — SanSignals::kineticAccelerationSIG.

        ratio = (fastSlope - slowSlope) / slowSlope
        - flat / zero slow  → CLOSE
        - ratio >= -0.05    → BUY/SELL by fastSlope sign
        - ratio < close lim → CLOSE
        - else              → NOSIG (hold / no new action)
        """
        _ = func_label  # debug label in mq4 prints
        if math.isnan(fast_slope) or math.isnan(slow_slope):
            return SIG.NOSIG

        abs_slow = abs(slow_slope)
        trade_open_limit = -0.05

        if abs_slow < 1e-6:
            return SIG.CLOSE

        if abs_slow <= trade_zone_check:
            return SIG.CLOSE

        ratio = (fast_slope - slow_slope) / slow_slope

        if ratio >= trade_open_limit:
            if fast_slope > 0.0:
                return SIG.BUY
            if fast_slope < 0.0:
                return SIG.SELL

        if ratio < trade_close_limit:
            return SIG.CLOSE

        return SIG.NOSIG

    kineticAccelerationSIG = kinetic_acceleration_sig

    @staticmethod
    def kin_v1_flat_regime(
        slow_slope: float,
        atr_pips: float,
        prev_flat: Optional[bool] = None,
        *,
        flat_enter: float = KIN_V1_FLAT_ENTER,
        flat_exit: float = KIN_V1_FLAT_EXIT,
    ) -> Optional[bool]:
        """
        Flat-regime classifier for kinetic_acceleration_sig_v1.

        trend = |s| / atr_pips (ATR per bar). Returns True (flat), False
        (trending) or None (undecided: bad input, or inside the band with no
        ``prev_flat``). With ``prev_flat`` this is real hysteresis: a flat
        regime stays flat until trend >= flat_exit, a trending one stays
        trending until trend < flat_enter.
        """
        # x != x is the NaN test (cheaper than math.isnan in tight loops)
        if slow_slope != slow_slope or atr_pips != atr_pips or atr_pips <= 0.0:
            return None
        trend = abs(slow_slope) / atr_pips
        if trend < flat_enter:
            return True
        if trend >= flat_exit:
            return False
        return prev_flat

    @staticmethod
    def kinetic_acceleration_sig_v1(
        fast_slope: float,
        slow_slope: float,
        atr_pips: float,
        *,
        prev_flat: Optional[bool] = None,
        mode: str = "acc",
        flat_enter: float = KIN_V1_FLAT_ENTER,
        flat_exit: float = KIN_V1_FLAT_EXIT,
        open_acc: float = KIN_V1_OPEN_ACC,
        close_acc: float = KIN_V1_CLOSE_ACC_BASE,
        open_limit: float = KIN_V1_OPEN_LIMIT,
        close_limit: float = KIN_V1_CLOSE_LIMIT_BASE,
    ) -> SIG:
        """
        Kinetic acceleration v1 — intentional redesign of kineticAccelerationSIG
        (TASKS.txt TASK 3/4; not MQ4 behavior, used by Strategy_7).

        Slopes are pips/bar (slope_val) and ``atr_pips`` is ATR in pips, so
        every threshold is in ATR per bar and means the same on every symbol.

        Regime (kin_v1_flat_regime, hysteresis via ``prev_flat``):
        - bad input / ATR <= 0     → NOSIG (no data, no action)
        - flat                     → SIDEWAYS (flat-market close)
        - undecided (band, no prev)→ NOSIG (dead band)

        Trending, mode="acc" (default): d = sign(s),
        acc = d·(f - s)/atr_pips (ATR/bar, + = accelerating with the trend)
        - f·s > 0 and acc >= open_acc  → BUY/SELL by sign of s (convex entry)
        - f·s <= 0 or acc < -close_acc → CLOSE (reversal / deceleration)
        - else                         → NOSIG (hold band)

        Trending, mode="ratio" (V1-T26 baseline): ratio = f/s - 1
        - ratio >= open_limit → BUY/SELL; ratio < close_limit → CLOSE; else NOSIG

        Why "acc": the ratio divides by s, so just above the flat gate a small
        noise in f swings it by ±1; acc has no near-zero denominator and its
        thresholds mean the same at every slope magnitude. open_acc > 0 is an
        entry margin so a steady trend (f ≈ s) doesn't flicker BUY/NOSIG.
        Inputs are SMMA slopes over 5/21 bars, so signals carry MA lag.
        """
        if fast_slope != fast_slope:
            return SIG.NOSIG
        flat = SanSignals.kin_v1_flat_regime(
            slow_slope, atr_pips, prev_flat, flat_enter=flat_enter, flat_exit=flat_exit
        )
        if flat is None:
            return SIG.NOSIG
        if flat:
            return SIG.SIDEWAYS

        side = SIG.BUY if slow_slope > 0.0 else SIG.SELL
        if mode == "ratio":
            ratio = fast_slope / slow_slope - 1.0
            if ratio >= open_limit - _KIN_V1_EPS:
                return side
            if ratio < close_limit - _KIN_V1_EPS:
                return SIG.CLOSE
            return SIG.NOSIG

        d = 1.0 if slow_slope > 0.0 else -1.0
        acc = d * (fast_slope - slow_slope) / atr_pips
        same_sign = fast_slope * slow_slope > 0.0
        if same_sign and acc >= open_acc - _KIN_V1_EPS:
            return side
        if not same_sign or acc < -close_acc - _KIN_V1_EPS:
            return SIG.CLOSE
        return SIG.NOSIG

    kineticAccelerationSIG_v1 = kinetic_acceleration_sig_v1

    @staticmethod
    def kinetic_acceleration_sig_v2(
        fast_slope: float,
        slow_slope: float,
        atr_pips: float,
        n_fast: int = SLOPE_DENOM,
        n_slow: int = SLOPE_DENOM_WIDE,
        *,
        flat: float = KIN_V2_FLAT,
        stall: float = KIN_V2_STALL,
        open_: float = KIN_V2_OPEN,
        close_: float = KIN_V2_CLOSE,
        flip_ratio: float = 0.0,
        flip_confirm: Sequence[float] = (),
    ) -> SIG:
        """
        Kinetic acceleration v2 — tail energy vs. history (TASKS.txt TASK 9;
        not MQ4, used by Strategy_9). Stateless.

        The slow slope over n_slow bars contains the fast one, so the history
        before the tail is old = (n_slow·s - n_fast·f) / (n_slow - n_fast),
        the slope over bars [n_fast, n_slow]. Comparing f with old (not s)
        removes the overlap: f - old = n_slow/(n_slow-n_fast) · (f - s).
        f, o are ATR per bar; direction comes from the tail (d = sign f), so
        a tail that has turned against the history reads at once.

        - bad input / ATR <= 0 / n_slow <= n_fast → NOSIG
        - |f| <  stall → SIDEWAYS if |o| < flat (dead market) else CLOSE
                         (stalled after a move)
        - |f| <  flat  → NOSIG (dead band: hold, no new entry)
        - accel = d·(f - o) >= open_  → BUY/SELL by sign of f
          (|f|-|o| same direction, |f|+|o| when the tail flipped)
        - accel <= close_ → CLOSE (tail decelerating against history)
        - else            → NOSIG (steady trend: hold)

        Flip guard (optional, off by default; entries only). The tail has
        flipped when f·old < 0; then accel = |f| + |old| reads as a strong
        reversal even on a shallow pullback. A flipped BUY / SELL becomes
        NOSIG unless |f| >= flip_ratio·|old| (when flip_ratio > 0) and every
        slope in ``flip_confirm`` (pips/bar, e.g. fast / medium IMA slopes)
        points to the new side. Persistence (flipped N bars in a row) needs
        state and is applied in init_sig (kin_v2_flip_bars).

        Deviation from the TASK 9 proposal: the stall/flat dead band. With a
        single |f| < flat gate the signal flipped CLOSE/BUY every bar or two
        while |f| sat near the gate (synthetic walk: 14-19% of trades <= 5
        bars, vs ~2% with the band). Entry speed is set by the MA the slopes
        come from (SanSignals.kin_v2_period), not by these gates.
        """
        if fast_slope != fast_slope or slow_slope != slow_slope or atr_pips != atr_pips:
            return SIG.NOSIG
        if atr_pips <= 0.0 or n_slow <= n_fast:
            return SIG.NOSIG
        old = (n_slow * slow_slope - n_fast * fast_slope) / (n_slow - n_fast)
        f, o = fast_slope / atr_pips, old / atr_pips

        energy = abs(f)
        if energy < stall:
            return SIG.SIDEWAYS if abs(o) < flat else SIG.CLOSE
        if energy < flat:
            return SIG.NOSIG
        d = 1.0 if f > 0.0 else -1.0
        accel = d * (f - o)
        if accel >= open_ - _KIN_V1_EPS:
            if d * o < 0.0:                       # tail flipped against history
                if flip_ratio > 0.0 and abs(f) < flip_ratio * abs(o):
                    return SIG.NOSIG
                if any(c != c or d * c <= 0.0 for c in flip_confirm):
                    return SIG.NOSIG
            return SIG.BUY if d > 0.0 else SIG.SELL
        if accel <= close_ + _KIN_V1_EPS:
            return SIG.CLOSE
        return SIG.NOSIG

    kineticAccelerationSIG_v2 = kinetic_acceleration_sig_v2

    def _kin_v2_persist(self, sid: int, data: DTYPE, sig: SIG) -> SIG:
        """v2 flip guard, persistence part: a BUY / SELL from a flipped tail
        passes only on the kin_v2_flip_bars-th flipped bar in a row on that
        side (count kept per symbol, once per closed bar). Off when 1."""
        if self.kin_v2_flip_bars <= 1:
            return sig
        f, s = data.val1, data.val2
        old = (SLOPE_DENOM_WIDE * s - SLOPE_DENOM * f) / (SLOPE_DENOM_WIDE - SLOPE_DENOM)
        side = 1 if f > 0 else (-1 if f < 0 else 0)
        flipped = side != 0 and side * old < 0.0
        prev_side, run = self._kin_v2_flip_run.get(sid, (0, 0))
        run = run + 1 if (flipped and side == prev_side) else (1 if flipped else 0)
        self._kin_v2_flip_run[sid] = (side if flipped else 0, run)
        if flipped and sig in (SIG.BUY, SIG.SELL) and run < self.kin_v2_flip_bars:
            return SIG.NOSIG
        return sig

    @staticmethod
    def slope_distribution_sig(
        shape: DTYPE,
        *,
        skew_th: float = SD_SKEW,
        tail_th: float = SD_TAIL,
    ) -> SIG:
        """
        Slope-distribution signal (TASKS.txt TASK 11; not MQ4, V1-T34).
        Stateless. ``shape`` is stats.slope_distribution (val1 Kelly skew,
        val2 / val3 upper / lower tail ratio, val4 median slope).

        - NaN shape (flat window / too few bars)      → NOSIG
        - both tail ratios > tail_th (whipsaw)        → NOTRADE (no entries)
        - Kelly <= -skew_th and median > 0            → BUY  (stair-step up:
          many small up bars, a tail of sharp drops)
        - Kelly >= +skew_th and median < 0            → SELL (mirror)
        - otherwise (symmetric, or skew vs. median conflict) → NOSIG

        Deviations from the TASK 11 proposal (synthetic evaluation, V1-T34):
        - Skew alone has no direction: a downtrend with sharp drops is left
          skewed and an up-breakout right skewed, so "left skew → BUY" fired
          against the trend. The median side must agree.
        - 59 slopes, not 19: at 19 samples |moment skew| > 0.5 in ~29% of
          pure-noise windows (~10% at 59).
        - Quantile measures instead of moment skew / kurtosis and buckets:
          one news bar flipped moment skew (SELL in ~50% of spiked noise
          windows), and a one-sided kurtosis cap vetoed the very tail that
          makes a grind skewed. The veto needs heavy tails on both sides.
        - Symmetric shape is NOSIG (no exit): absence of skew is not evidence
          of a reversal.
        """
        kelly, upper, lower, median = shape.val1, shape.val2, shape.val3, shape.val4
        if kelly != kelly or upper != upper or lower != lower or median != median:
            return SIG.NOSIG
        if min(upper, lower) > tail_th:
            return SIG.NOTRADE
        if kelly <= -skew_th and median > 0.0:
            return SIG.BUY
        if kelly >= skew_th and median < 0.0:
            return SIG.SELL
        return SIG.NOSIG

    slopeDistributionSIG = slope_distribution_sig

    @staticmethod
    def close_on_profit_percentage_sig(
        curr_pips: float,
        max_pips: float,
        close_pips: float = COPP_CLOSE_PIPS,
        percentage: float = COPP_PERCENTAGE,
        *,
        arm_factor: float = COPP_ARM_FACTOR,
        allowance_pips: float = 0.0,
        spread_pips: float = math.nan,
        spread_limit_pips: float = math.nan,
    ) -> SIG:
        """
        Profit-retention exit — SanSignals::closeOnProfitPercentageSIG
        (TASKS.txt TASK 35, V1-T60). Stateless.

        ``curr_pips`` is the open position's current profit and ``max_pips``
        the highest profit it has reached (the caller tracks the peak, as
        MQ4's MAXTRADEPROFIT did). Call it only while a position is open.

        - threshold = (1 − percentage) × (max_pips − allowance_pips)
        - armed when threshold > 0 and threshold > arm_factor × close_pips
        - armed and curr_pips < threshold                → CLOSE
        - otherwise (not armed, holding above threshold, NaN input,
          spread at or above its limit)                  → NOSIG (hold)

        Deviations from MQ4 (documented, pips rule):
        - Units: MQ4 compared account-currency profit (USD) and then
          subtracted ``spreadLimit × 5 × Point`` (a price-unit amount) from
          it, mixing units. Here every input is in pips; the spread
          allowance is an explicit ``allowance_pips`` (default 0).
        - NormalizeDouble(…, 2) rounding to cents is dropped.
        - MQ4's ``OrdersTotal() > 0`` check is the caller's job (only call
          with an open position).
        - The spread gate (MQ4: current spread < spreadLimit) applies only
          when both ``spread_pips`` and ``spread_limit_pips`` are given.
        """
        if not 0.0 <= percentage < 1.0:
            raise ValueError("percentage must be in [0, 1)")
        if curr_pips != curr_pips or max_pips != max_pips:
            return SIG.NOSIG
        if spread_pips == spread_pips and spread_limit_pips == spread_limit_pips \
                and spread_pips >= spread_limit_pips:
            return SIG.NOSIG
        threshold = (1.0 - percentage) * (max_pips - allowance_pips)
        if threshold > 0.0 and threshold > arm_factor * close_pips and curr_pips < threshold:
            return SIG.CLOSE
        return SIG.NOSIG

    closeOnProfitPercentageSIG = close_on_profit_percentage_sig

    @staticmethod
    def close_on_loss_percentage_sig(
        curr_pips: float,
        ref_loss_pips: float,
        percentage: float = COLP_PERCENTAGE,
        *,
        arm_pips: float = COLP_ARM_PIPS,
    ) -> SIG:
        """
        Loss-deepening exit — the reverse of closeOnProfitPercentageSIG
        (TASKS.txt TASK 52, EXIT 8; not MQ4). Stateless, pips.

        ``curr_pips`` is the open position's profit (negative = loss) and
        ``ref_loss_pips`` the reference max loss (>= 0) the caller marked
        (LossTracker: the loss low before the last recovery, or the previous
        bar's max loss). Call only while a position is open.

        - loss = max(0, −curr_pips); reference = max(ref_loss_pips, arm_pips)
        - loss > (1 + percentage) × reference      → CLOSE
        - otherwise (recovering, holding, NaN)      → NOSIG (hold)

        The arm floor means a trade that never recovers is closed once its
        loss passes (1 + percentage) × arm_pips (it acts as a stop there).
        """
        if percentage < 0.0:
            raise ValueError("percentage must be >= 0")
        if curr_pips != curr_pips or ref_loss_pips != ref_loss_pips:
            return SIG.NOSIG
        loss = max(0.0, -float(curr_pips))
        ref = max(float(ref_loss_pips), float(arm_pips))
        if ref > 0.0 and loss > (1.0 + percentage) * ref:
            return SIG.CLOSE
        return SIG.NOSIG

    closeOnLossPercentageSIG = close_on_loss_percentage_sig

    @staticmethod
    def extrema_trend(points: Sequence[Tuple[int, float]], zone: float) -> Optional[int]:
        """Compare the last two extrema: +1 higher, -1 lower, 0 same zone
        (|diff| <= zone), None if fewer than two."""
        if len(points) < 2:
            return None
        diff = points[-1][1] - points[-2][1]
        if abs(diff) <= zone:
            return 0
        return 1 if diff > 0.0 else -1

    @staticmethod
    def peak_trough_sig(
        highs: Sequence[float],
        lows: Optional[Sequence[float]] = None,
        *,
        zone: float,
        order: int = PT_ORDER,
        pip_size: Optional[float] = None,
        mode: str = "structure",
        close: Optional[float] = None,
    ) -> SIG:
        """
        Peak/trough market-structure signal (not MQ4; V1-T29, reworked V1-T31).

        Extrema come from capp.physics.find_extrema: peaks (maxima) on
        ``highs``, troughs (minima) on ``lows``. A peak is a zone, not a
        point: two extrema are "equal" when within ``zone`` (pips if
        ``pip_size`` is given, else price units). Series are oldest → newest,
        closed bars only.

        Each side gets a trend from its last two extrema: +1 higher, -1
        lower, 0 same zone. mode="structure" (default, TASKS.txt TASK 8)
        weighs peaks and troughs equally, score = peaks + troughs:
        - score > 0 → BUY:  HH+HL, flat peaks + HL (ascending triangle),
                            HH + flat troughs
        - score < 0 → SELL: LH+LL, LH + flat troughs (descending triangle),
                            flat peaks + LL
        - score = 0 → SIDEWAYS: both flat, or peaks and troughs opposite
                      (expanding / contracting range)
        - fewer than two peaks or two troughs → NOSIG
        mode="peaks" (V1-T29 baseline): peaks only, +1 BUY / -1 SELL /
        0 SIDEWAYS; ``lows`` not needed.

        Break override (``close`` = last closed price): a close beyond the
        latest peak zone (> peak + zone) sets peaks to +1, a close beyond the
        latest trough zone (< trough - zone) sets troughs to -1. A new higher
        peak / lower trough is then already forming, so the structure reacts
        without waiting ``order`` bars for it to confirm. Example: HH+HL then
        a close under the last trough → score 0 → SIDEWAYS.
        """
        if mode not in ("peaks", "structure"):
            raise ValueError(
                'mode must be "peaks" or "structure" ("swing" / "candle": init_sig)'
            )
        # Raw prices: find_extrema's pip output is relative to series[0],
        # which differs between highs and lows; compare in price units.
        z = zone * pip_size if pip_size else zone
        brk = close is not None and close == close
        maxima, _ = find_extrema(highs, order)
        p = SanSignals.extrema_trend(maxima, z)
        if p is not None and brk and close > maxima[-1][1] + z:
            p = 1
        if mode == "peaks":
            if p is None:
                return SIG.NOSIG
            return SIG.BUY if p > 0 else (SIG.SELL if p < 0 else SIG.SIDEWAYS)

        if lows is None:
            raise ValueError('mode="structure" needs lows')
        _, minima = find_extrema(lows, order)
        t = SanSignals.extrema_trend(minima, z)
        if t is not None and brk and close < minima[-1][1] - z:
            t = -1
        if p is None or t is None:
            return SIG.NOSIG
        score = p + t
        if score > 0:
            return SIG.BUY
        if score < 0:
            return SIG.SELL
        return SIG.SIDEWAYS

    peakTroughSIG = peak_trough_sig

    @staticmethod
    def fuse_sig(a: SIG, b: SIG, weight_a: float = 1.0, weight_b: float = 1.0) -> SIG:
        """
        Weighted fusion — HSIG::fuseSIG.

        BUY = +w, SELL = -w, other = 0
        |total| > 0.5 → BUY/SELL
        |total| < 0.1 → HOLD
        else          → CLOSE
        """
        score_a = weight_a if a == SIG.BUY else (-weight_a if a == SIG.SELL else 0.0)
        score_b = weight_b if b == SIG.BUY else (-weight_b if b == SIG.SELL else 0.0)
        total = score_a + score_b
        abs_total = abs(total)

        if abs_total > 0.5:
            return SIG.BUY if total > 0 else SIG.SELL
        if abs_total < 0.1:
            return SIG.HOLD
        return SIG.CLOSE

    fuseSIG = fuse_sig

    # ------------------------------------------------------------------ init path
    # ------------------------------------------------ time-of-day RVOL (V1-T56)
    def _feed_tod(self, ind: IndData, sh: int, sid: int) -> float:
        """Feed closed bars not yet seen to the symbol's TodRVOL; return the
        RVOL of the bar at ``sh`` (NaN until 3 days per slot exist). Re-fed
        bars are ignored (last_ts), so reseeds and repeated calls are safe."""
        try:
            times, ticks = ind.time, ind.tick_volume
            n = len(times)
            if n <= sh or len(ticks) != n:
                return float("nan")
            tod = self._tod.setdefault(sid, TodRVOL())
            target = times[n - 1 - sh]
            cached = self._tod_val.get(sid)
            if cached is not None and cached[0] == target:
                return cached[1]
            val = float("nan")
            start = n - sh
            if tod.last_ts is not None:          # only bars after the last fed one
                while start > 0 and times[start - 1] > tod.last_ts:
                    start -= 1
            else:
                start = 0
            for i in range(start, n - sh):
                r = tod.update(times[i], float(ticks[i]))
                if times[i] == target:
                    val = r
            if val != val and cached is not None and cached[0] == target:
                val = cached[1]
            self._tod_val[sid] = (target, val)
            return val
        except Exception:  # noqa: BLE001 — activity must never stop signals
            return float("nan")

    def seed_tod(self, sid: int, times, ticks) -> Tuple[int, int]:
        """Rebuild the symbol's TodRVOL from closed bars (any order, may
        overlap; deduplicated by time). Pass the seed history merged with the
        bars already fed. Returns (bars fed, distinct dates)."""
        bars = {}
        for t_, v in zip(times, ticks):
            bars[t_] = float(v)
        tod = TodRVOL()
        last = float("nan")
        for t_ in sorted(bars):
            last = tod.update(t_, bars[t_])
        self._tod[sid] = tod
        if bars:
            self._tod_val[sid] = (max(bars), last)
        return len(bars), len({t_.date() for t_ in bars})

    def init_sig(
        self,
        ind: IndData,
        shift: Optional[int] = None,
        *,
        threshold_pct: float = 0.0005,
    ) -> T_SIG:
        """
        Build the tactical signal bundle for one IndData cycle.

        Mirrors the design.txt path:
          fsig* = fastSlowSIG(close, ima*)
          baseSlopeSIG / slope30SIG = kineticAccelerationSIG(slopeVal(...))
          fastSIG = fuse(fuse(fsig5, fsig14), fsig30) or CLOSE
        """
        t = T_SIG()
        sh = self.default_shift if shift is None else int(shift)
        # Prefer IndData.shift when caller left default and ind has a non-zero shift
        if shift is None and getattr(ind, "shift", 0):
            sh = int(ind.shift)

        pip = float(getattr(ind, "pip_size", 0.0) or 0.0)
        point = float(getattr(ind, "point", 0.0) or 0.0)

        # --- slopes on MAs ---
        # MQ4 SS::update: slopeSIGData(ima, 5, 21, 1) → slopeVal(ima, 5, 21).
        # The kinetic thresholds below were tuned for these windows (cBot's
        # 3/5 defaults are a divergence, not the reference).
        t.base_slope_data = slope_val(
            ind.ima240, slope_denom=SLOPE_DENOM, slope_denom_wide=SLOPE_DENOM_WIDE,
            shift=sh, pip_size=pip, point=point,
        )
        t.slope30_data = slope_val(
            ind.ima30, slope_denom=SLOPE_DENOM, slope_denom_wide=SLOPE_DENOM_WIDE, shift=sh,
            pip_size=pip, point=point,
        )

        t.base_slope_sig = self.kinetic_acceleration_sig(
            t.base_slope_data.val1,
            t.base_slope_data.val2,
            0.015,
            -0.06,
            " Base",
        )
        t.slope30_sig = self.kinetic_acceleration_sig(
            t.slope30_data.val1,
            t.slope30_data.val2,
            0.015,
            -0.2,
            " Slope30",
        )

        # --- v1 kinetic (Strategy_7): flat band in ATR units ---
        try:
            atr_pips = mql_at(ind.atr, sh) / resolve_pip(pip, point)
        except (IndexError, TypeError, ValueError):
            atr_pips = float("nan")
        sid = int(getattr(ind, "symbol_id", 0) or 0)
        t.base_slope_sig_v1 = self._kin_v1(
            sid, "base", t.base_slope_data, atr_pips,
            close_acc=KIN_V1_CLOSE_ACC_BASE, close_limit=KIN_V1_CLOSE_LIMIT_BASE,
        )
        t.slope30_sig_v1 = self._kin_v1(
            sid, "slope30", t.slope30_data, atr_pips,
            close_acc=KIN_V1_CLOSE_ACC_SLOPE30, close_limit=KIN_V1_CLOSE_LIMIT_SLOPE30,
        )

        # --- v2 kinetic (Strategy_9): tail vs. history on ima{kin_v2_period} ---
        t.kin_v2_data = slope_val(
            getattr(ind, f"ima{self.kin_v2_period}"), slope_denom=SLOPE_DENOM,
            slope_denom_wide=SLOPE_DENOM_WIDE, shift=sh, pip_size=pip, point=point,
        )
        confirm = tuple(
            slope_val(getattr(ind, f"ima{m}"), SLOPE_DENOM, SLOPE_DENOM, sh,
                      pip_size=pip, point=point).val1
            for m in self.kin_v2_flip_mas
        )
        t.base_slope_sig_v2 = self._kin_v2_persist(sid, t.kin_v2_data, self.kinetic_acceleration_sig_v2(
            t.kin_v2_data.val1, t.kin_v2_data.val2, atr_pips,
            flip_ratio=self.kin_v2_flip_ratio, flip_confirm=confirm,
        ))

        # --- slope thermostat (TASK 42 / V1-T66): MQ4 tradeSlopeSIG v8, units / ghost entry fixed ---
        t.trade_slope_sig = self.slope_thermo.update(ind, sh)
        t.slope_analyzer_sig = self.slope_ret.update(ind, sh)      # TASK 44 / V1-T68

        # --- slope distribution shape (V1-T34): 1-bar close slopes ---
        t.slope_dist_data = slope_distribution(
            ind.close, SD_BARS, sh, pip_size=pip, point=point
        )
        t.slope_dist_sig = self.slope_distribution_sig(t.slope_dist_data)

        # --- peak_trough_sig_v2 (V1-T46): candle-body vote, always computed ---
        t.peak_trough_sig_v2, t.pt2_data = self._pt2(ind, sh)

        # --- peak/trough for Strategy_8 per pt_mode (+ the alt shadow) ---
        t.peak_trough_mode = self.pt_mode
        t.peak_trough_sig = self._peak_trough(ind, sh, atr_pips, resolve_pip(pip, point))
        alt = "structure" if self.pt_mode == "swing" else "swing"
        t.peak_trough_sig_alt = self._peak_trough(
            ind, sh, atr_pips, resolve_pip(pip, point), mode=alt
        )

        # --- market regime panel (V1-T54): all lenses, consensus label ---
        self._swing_regime(ind, sh)                 # no-op if this bar is already fed
        t.regime = self.regime.update(ind, t, RegimeContext(
            shift=sh, pip=resolve_pip(pip, point), atr_pips=atr_pips,
            swing=self._swing.get(sid), rvol_tod=self._feed_tod(ind, sh, sid),
        ))
        t.market_regime = t.regime.consensus

        # --- price vs MA fast/slow ---
        try:
            close = mql_at(ind.close, sh)
            t.fsig5 = self.fast_slow_sig(close, mql_at(ind.ima5, sh), threshold_pct)
            t.fsig14 = self.fast_slow_sig(close, mql_at(ind.ima14, sh), threshold_pct)
            t.fsig30 = self.fast_slow_sig(close, mql_at(ind.ima30, sh), threshold_pct)
            t.fsig60 = self.fast_slow_sig(close, mql_at(ind.ima60, sh), threshold_pct)
            t.fsig120 = self.fast_slow_sig(close, mql_at(ind.ima120, sh), threshold_pct)
            t.fsig240 = self.fast_slow_sig(close, mql_at(ind.ima240, sh), threshold_pct)
            t.fsig500 = self.fast_slow_sig(close, mql_at(ind.ima500, sh), threshold_pct)
        except (IndexError, TypeError, ValueError):
            # Not enough bars yet
            return t

        fused = self.fuse_sig(self.fuse_sig(t.fsig5, t.fsig14), t.fsig30)
        # design: != NOSIG ? fused : CLOSE  (fuse rarely returns NOSIG)
        t.fast_sig = fused if fused != SIG.NOSIG else SIG.CLOSE

        # Lightweight micro-wave proxy for Strategy_1 when full wave engine
        # is not yet ported: align fsig30 with base slope direction.
        t.micro_wave_sig = self._micro_wave_proxy(t)

        return t

    # Alias matching HSIG::initSIG naming
    initSIG = init_sig

    def _kin_v1(
        self,
        symbol_id: int,
        label: str,
        data: DTYPE,
        atr_pips: float,
        **limits: float,
    ) -> SIG:
        """kinetic_acceleration_sig_v1 with this symbol's flat regime carried bar to bar."""
        key = (symbol_id, label)
        prev = self._kin_v1_flat.get(key)
        sig = self.kinetic_acceleration_sig_v1(
            data.val1, data.val2, atr_pips, prev_flat=prev, mode=self.kin_v1_mode, **limits
        )
        flat = self.kin_v1_flat_regime(data.val2, atr_pips, prev)
        if flat is not None:
            self._kin_v1_flat[key] = flat
        return sig

    def _peak_trough(
        self, ind: IndData, shift: int, atr_pips: float, pip: float, mode: Optional[str] = None
    ) -> SIG:
        """peak_trough_sig on the last PT_LOOKBACK closed bars of high/low
        (``mode`` defaults to self.pt_mode; "swing" → _swing_regime)."""
        mode = mode or self.pt_mode
        if mode == "swing":
            return self._swing_regime(ind, shift)
        if mode == "candle":
            return self._pt2(ind, shift)[0]
        if atr_pips != atr_pips or atr_pips <= 0.0:
            return SIG.NOSIG
        n = len(ind.high)
        end = n - max(shift, 0)
        start = max(end - PT_LOOKBACK, 0)
        if end <= start or len(ind.low) != n:
            return SIG.NOSIG
        highs = list(islice(ind.high, start, end))
        lows = list(islice(ind.low, start, end)) if mode == "structure" else None
        close = ind.close[end - 1] if len(ind.close) == n else None
        return self.peak_trough_sig(
            highs, lows, zone=PT_ZONE_ATR * atr_pips, pip_size=pip, mode=mode,
            close=close,
        )

    @staticmethod
    def peak_trough_sig_v2(
        opens: Sequence[float],
        closes: Sequence[float],
        trend_slope: float,
        *,
        lookback: int = PT2_LOOKBACK,
        decay: float = PT2_DECAY,
    ) -> Tuple[SIG, DTYPE]:
        """Weighted candle-body vote (V1-T46); see capp.signals.body_vote."""
        return _peak_trough_sig_v2(opens, closes, trend_slope, lookback=lookback, decay=decay)

    peakTroughSIGv2 = peak_trough_sig_v2

    def _pt2(self, ind: IndData, shift: int) -> Tuple[SIG, DTYPE]:
        """peak_trough_sig_v2 on the closed candles ending at ``shift``,
        trend = ima{pt2_trend_ma}[shift] − ima[shift + PT2_TREND_SPAN]."""
        n = len(ind.open)
        end = n - max(shift, 0)
        start = end - self.pt2_lookback - 1
        if start < 0 or len(ind.close) != n:
            return SIG.NOSIG, DTYPE()
        try:
            ima = getattr(ind, f"ima{self.pt2_trend_ma}")
            slope = mql_at(ima, shift) - mql_at(ima, shift + PT2_TREND_SPAN)
        except (IndexError, TypeError, ValueError):
            slope = float("nan")
        return _peak_trough_sig_v2(
            list(islice(ind.open, start, end)), list(islice(ind.close, start, end)),
            slope, lookback=self.pt2_lookback, decay=self.pt2_decay,
        )

    def _swing_regime(self, ind: IndData, shift: int) -> SIG:
        """peak_trough_sig v2: feed this symbol's SwingStructure the closed
        bars it has not seen (matched on bar time) and return its regime.
        Rebuilt from the whole series on first use, or when the last fed bar
        is no longer in it (restart, gap longer than the history)."""
        n = len(ind.high)
        end = n - max(shift, 0)
        if end <= 0 or len(ind.low) != n or len(ind.close) != n:
            return SIG.NOSIG
        times = list(ind.time) if len(ind.time) == n else None
        sid = int(getattr(ind, "symbol_id", 0) or 0)
        ss = self._swing.get(sid)
        start = 0
        if ss is not None and times is not None and ss.last_time is not None:
            j = end
            while j > 0 and times[j - 1] > ss.last_time:
                j -= 1
            if j > 0 and times[j - 1] == ss.last_time:
                start = j
            else:
                ss = None
        else:
            ss = None
        if ss is None:
            ss = self._swing[sid] = SwingStructure()
        if start < end:
            atrs = list(ind.atr)
            off = len(atrs) - n
            highs = list(islice(ind.high, start, end))
            lows = list(islice(ind.low, start, end))
            closes = list(islice(ind.close, start, end))
            for k, i in enumerate(range(start, end)):
                a = atrs[i + off] if 0 <= i + off < len(atrs) else float("nan")
                ss.update(highs[k], lows[k], closes[k], a, times[i] if times else None)
        return ss.regime

    @staticmethod
    def _micro_wave_proxy(t: T_SIG) -> SIG:
        """
        Interim microWaveSIG until full MicroWaveSIG(engine) is ported.

        Uses agreement of fsig30 with baseSlopeSIG when both are directional.
        """
        if t.fsig30 in (SIG.BUY, SIG.SELL) and t.fsig30 == t.base_slope_sig:
            return t.fsig30
        if t.base_slope_sig == SIG.CLOSE:
            return SIG.CLOSE
        return SIG.NOSIG


# Module-level functional API (stateless convenience)
def fast_slow_sig(fast_sig: float, slow_sig: float, threshold_pct: float = 0.0005) -> SIG:
    return SanSignals.fast_slow_sig(fast_sig, slow_sig, threshold_pct)


def kinetic_acceleration_sig(
    fast_slope: float,
    slow_slope: float,
    trade_zone_check: float = 0.02,
    trade_close_limit: float = -0.08,
    func_label: str = "",
) -> SIG:
    return SanSignals.kinetic_acceleration_sig(
        fast_slope, slow_slope, trade_zone_check, trade_close_limit, func_label
    )


def kinetic_acceleration_sig_v1(
    fast_slope: float,
    slow_slope: float,
    atr_pips: float,
    **kwargs: float,
) -> SIG:
    return SanSignals.kinetic_acceleration_sig_v1(fast_slope, slow_slope, atr_pips, **kwargs)


def kinetic_acceleration_sig_v2(
    fast_slope: float,
    slow_slope: float,
    atr_pips: float,
    *args: int,
    **kwargs: float,
) -> SIG:
    return SanSignals.kinetic_acceleration_sig_v2(fast_slope, slow_slope, atr_pips, *args, **kwargs)


def slope_distribution_sig(shape: DTYPE, **kwargs: float) -> SIG:
    return SanSignals.slope_distribution_sig(shape, **kwargs)


def fuse_sig(a: SIG, b: SIG, weight_a: float = 1.0, weight_b: float = 1.0) -> SIG:
    return SanSignals.fuse_sig(a, b, weight_a, weight_b)


def peak_trough_sig(
    highs: Sequence[float],
    lows: Optional[Sequence[float]] = None,
    **kwargs,
) -> SIG:
    return SanSignals.peak_trough_sig(highs, lows, **kwargs)


def peak_trough_sig_v2(
    opens: Sequence[float],
    closes: Sequence[float],
    trend_slope: float,
    **kwargs,
) -> Tuple[SIG, DTYPE]:
    return SanSignals.peak_trough_sig_v2(opens, closes, trend_slope, **kwargs)
