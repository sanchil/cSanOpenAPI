"""
Stats / kinematics helpers migrated from mq4 Stats::slopeVal and
Stats::computeStencilKinematics (and cBot CStats.slopesVal).

Series convention
-----------------
Input series are **oldest → newest** (IndData deques).

MQL/cBot use index 0 = newest/current. We bridge with ``mql_at`` / ``mql_index``
so formulas match the reference code with the same ``shift`` meaning
(0 = newest, 1 = previous closed bar, …).

Not MQ4 (V1-T34): ``slope_distribution`` — quantile shape of 1-bar slopes
(Kelly skewness, per-side tail ratios) for SanSignals.slope_distribution_sig.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any, Dict, Union

import numpy as np

from csys.ctypes import DTYPE

Series = Union[Sequence[float], list, tuple]

DEFAULT_PIP = 0.0001


def mql_index(length: int, shift: int) -> int:
    """Map MQL shift (0=newest) → Python index into oldest→newest series."""
    if length <= 0:
        raise IndexError("empty series")
    idx = length - 1 - int(shift)
    if idx < 0 or idx >= length:
        raise IndexError(f"shift={shift} out of range for length={length}")
    return idx


def mql_at(series: Series, shift: int) -> float:
    """Value at MQL-style shift (0=newest)."""
    return float(series[mql_index(len(series), shift)])


def resolve_pip(pip_size: float = 0.0, point: float = 0.0) -> float:
    """Pip size with safe FX fallbacks."""
    if pip_size and pip_size > 0:
        return float(pip_size)
    if point and point > 0:
        return float(point)
    return DEFAULT_PIP


# TASK 40: slope angles of three IMAs (logging / dataset features only)
ANGLE_PERIODS = (5, 14, 30)
ANGLE_SPAN = 5                 # bars


def ma_slope_angles(ind: Any, periods: Sequence[int] = ANGLE_PERIODS, span: int = ANGLE_SPAN,
                    shift: int = 1) -> Dict[str, float]:
    """Slope of each ``ind.ima<p>`` over ``span`` bars at ``shift`` in pips
    per bar, and its ATR-normalised angle in degrees:
    angle = atan(slope_pips_per_bar / ATR_pips), so 1 ATR per bar = 45°.
    Keys ``ima<p>_slope`` and ``ima<p>_angle``; NaN when the series or the
    ATR is unavailable. Pure; reads only the closed bars (TASK 40)."""
    out: Dict[str, float] = {}
    pip = resolve_pip(getattr(ind, "pip_size", 0.0), getattr(ind, "point", 0.0))
    try:
        atr_p = float(mql_at(ind.atr, shift)) / pip
    except (IndexError, TypeError, ValueError, AttributeError):
        atr_p = math.nan
    for p in periods:
        slope = math.nan
        try:
            s = getattr(ind, f"ima{int(p)}")
            slope = (float(mql_at(s, shift)) - float(mql_at(s, shift + span))) / span / pip
        except (IndexError, TypeError, ValueError, AttributeError):
            pass
        ang = (math.degrees(math.atan(slope / atr_p))
               if slope == slope and atr_p == atr_p and atr_p > 0 else math.nan)
        out[f"ima{int(p)}_slope"] = slope
        out[f"ima{int(p)}_angle"] = ang
    return out


def slope_val(
    sig: Series,
    slope_denom: int = 3,
    slope_denom_wide: int = 5,
    shift: int = 1,
    *,
    pip_size: float = 0.0,
    point: float = 0.0,
) -> DTYPE:
    """
    Generic differentiation — mq4 Stats::slopeVal / CStats.slopesVal.

    val1 = (sig[shift] - sig[shift+SLOPEDENOM]) / (SLOPEDENOM * pip)
    val2 = (sig[shift] - sig[shift+SLOPEDENOM_WIDE]) / (SLOPEDENOM_WIDE * pip)
    val3 = val1 - val2   (acceleration / curvature proxy)
    val4 = val1 - val2   (C# also stores this as val4)
    """
    dt = DTYPE()
    n = len(sig)
    need = shift + max(slope_denom, slope_denom_wide)
    if n <= need or slope_denom <= 0 or slope_denom_wide <= 0:
        return dt

    pip = resolve_pip(pip_size, point)
    try:
        a = mql_at(sig, shift)
        b_fast = mql_at(sig, shift + slope_denom)
        b_wide = mql_at(sig, shift + slope_denom_wide)
    except IndexError:
        return dt

    if any(math.isnan(x) for x in (a, b_fast, b_wide)):
        return dt

    dt.val1 = round((a - b_fast) / (slope_denom * pip), 4)
    dt.val2 = round((a - b_wide) / (slope_denom_wide * pip), 4)
    dt.val3 = dt.val1 - dt.val2
    dt.val4 = dt.val1 - dt.val2
    return dt


# Alias matching design.txt / mq4 naming
slopeVal = slope_val


def compute_stencil_kinematics(
    sig: Series,
    shift: int = 3,
    *,
    pip_size: float = 0.0,
    point: float = 0.0,
) -> DTYPE:
    """
    Superior finite-difference kinematics — mq4 Stats::computeStencilKinematics.

    5-point stencil centered at ``shift`` (MQL index; 0=newest):
      val1 — 4th-order velocity
      val2 — central 2nd derivative (acceleration)
      val3 — velocity / acceleration (momentum state)
    """
    dt = DTYPE()
    n = len(sig)
    # Need indices shift-2 … shift+2 in MQL space → length > shift+2 and shift >= 2
    if shift < 2 or n < shift + 3:
        return dt

    pip = resolve_pip(pip_size, point)
    if pip <= 0:
        pip = DEFAULT_PIP

    try:
        y_m2 = mql_at(sig, shift - 2) / pip  # newer relative to center
        y_m1 = mql_at(sig, shift - 1) / pip
        y_0 = mql_at(sig, shift) / pip
        y_p1 = mql_at(sig, shift + 1) / pip  # older
        y_p2 = mql_at(sig, shift + 2) / pip
    except IndexError:
        return dt

    if any(math.isnan(x) for x in (y_m2, y_m1, y_0, y_p1, y_p2)):
        return dt

    # Velocity (first derivative)
    dt.val1 = (-y_p2 + 8.0 * y_p1 - 8.0 * y_m1 + y_m2) / 12.0
    # Acceleration (second derivative)
    dt.val2 = y_p1 - 2.0 * y_0 + y_m1
    # Momentum state
    dt.val3 = 0.0 if abs(dt.val2) < 1e-9 else dt.val1 / dt.val2
    return dt


# Alias matching design.txt
computeStencilKinematics = compute_stencil_kinematics


def slope_distribution(
    sig: Series,
    bars: int = 60,
    shift: int = 1,
    *,
    pip_size: float = 0.0,
    point: float = 0.0,
) -> DTYPE:
    """
    Shape of the distribution of 1-bar slopes over the last ``bars`` closed
    bars (``bars - 1`` slopes in pips/bar), from quantiles only (V1-T34).

    val1 = Kelly skewness (P90 + P10 - 2·P50) / (P90 - P10), -1..1;
           < 0 = left tail (bulk sits above the median's tail side)
    val2 = upper tail ratio (P90 - P50) / (P75 - P50)   (normal ≈ 1.90)
    val3 = lower tail ratio (P50 - P10) / (P50 - P25)   (normal ≈ 1.90)
    val4 = median slope, pips/bar
    val5 = number of slopes

    Quantiles see a tail holding >= ~10% of bars but ignore one or two
    outliers, so a single news bar cannot flip the reading (moment skew /
    kurtosis can). A zero spread (flat or too few bars) leaves val1..val3 NaN;
    a zero half-spread makes that side's tail ratio inf.
    """
    dt = DTYPE()
    n = len(sig)
    end = n - shift
    if bars < 3 or shift < 0 or end - bars < 0:
        return dt
    w = np.asarray(sig, dtype=float)[end - bars:end]
    if not np.isfinite(w).all():
        return dt
    slopes = np.diff(w) / resolve_pip(pip_size, point)
    p10, p25, p50, p75, p90 = np.quantile(slopes, [0.10, 0.25, 0.50, 0.75, 0.90])
    dt.val4 = float(p50)
    dt.val5 = float(slopes.size)
    if p90 > p10:
        dt.val1 = float((p90 + p10 - 2.0 * p50) / (p90 - p10))
        dt.val2 = float((p90 - p50) / (p75 - p50)) if p75 > p50 else math.inf
        dt.val3 = float((p50 - p10) / (p50 - p25)) if p50 > p25 else math.inf
    return dt


slopeDistribution = slope_distribution
