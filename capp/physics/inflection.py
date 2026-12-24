"""
InflectionTurn metric (TASK 118 / V1-T135; not MQ4). L2: pure, stateless, numbers only.

"Where is the next price turn?" Built on the BreathSwing metric (capp.physics.breath,
V1-T134) plus ATR, Stochastic, RSI and ADX / DI+ / DI− (TASK 120, in place of OBV). A turn is a 4-ATR zigzag pivot of the
closes (the "optimum" turns, zz4, used as the reference since V1-T104).

Inputs (oldest → newest, closed bars only; prices and distances in pips):
  close                 closes in pips
  sd_close, sd_open     SD(CP), SD(OP) in pips
  atr                   ATR in pips
  stoch_k, rsi          Stochastic %K, RSI (0..100)
  adx, di_plus, di_minus  ADX, +DI, −DI (0..100)
  n                     previous candles read by BreathSwing (BREATH_N)
  period_seconds        bar length, for the time to the turn (optional)

The current leg is read from the last ``ext_len`` closes: if the latest extreme is the
high the leg is up (+1) and the next turn is down (turn_side −1), and vice versa.

Outputs:
  p_next5        P(a zz4 turn in the next 5 bars)                 logistic
  p_recent       P(a zz4 turn in the last 3 bars, i.e. at / just past the turn)  logistic
  bars_to_turn   estimated bars to the next turn (median, log-linear)
  seconds_to_turn
  leg_dir, turn_side, bars_since_ext, pullback_atr, leg_atr
  breath         the BreathSwingReading it used
Coefficients: fit on M15 2018-11 … 2023-06 (V1-T135); evaluation and the review of
the idea are in docs/design_v1.txt V1-T135.

Model v2 (V1-T195, default; ``model="v1"`` keeps the reading above): the leg is read from a causal
zz4 zigzag run over the closes passed in (the same rule as the hindsight turns, ``zigzag_trades``
with k = 4 and the ATR at the extreme; a 300-bar window gives the full-history state on 99.6–100 %
of bars). Inputs = the zigzag state (bars since the leg's extreme, pullback from it in ATR and its
square, leg size and length, ATR now / at the extreme) + RSI / %K / DI spread signed to the leg,
ADX level and slopes, ATR / its median; BreathSwing and tick volume added nothing and are not used
(``breath`` is None). Outputs as v1 plus
  p_turned       P(the leg's latest extreme is already the zz4 turn, not yet confirmed)
  leg_now        leg_dir, flipped when p_turned > 0.5 (the leg read right 70–74 % vs 65–67 %)
  bars_q25 / q75 band of bars_to_turn (bars_to_turn = the median)
Logistic / least squares, one pooled set for M1–H1 and both pairs (USDJPY 2021–23 + EURUSD 2024,
cells weighted equally); test results in docs/design_v1.txt V1-T195.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Dict, Optional, Sequence, Tuple

import numpy as np

from capp.physics.breath import BreathSwingReading, breath_swing

FEATURES: Tuple[str, ...] = (
    "breath_kind", "energy_left", "log_breath_left", "breath_p_end",
    "rsi_side", "k_side", "log_atr_rel", "di_side",
    "log_bars_since_ext", "at_ext", "pullback_atr", "log_leg_atr",
    "adx_level", "adx_slope", "di_side_slope",
)

# coefficients: 15 features (FEATURES order) + intercept
COEF: Dict[str, Tuple[float, ...]] = {   # logistic (p_*) / least squares (log_bars), M15 2018-11 … 2023-06 (TASK 120 refit, ADX / DI)
    "p_next5": (+0.0531, -0.0364, -0.0215, -0.1799, +0.1212, +0.0659, -0.3936, +0.5471, -0.1028, +0.2794, -0.1185, -0.1868, +0.2237, -0.0198, +0.3445, -2.1893),
    "p_recent": (+0.0835, -0.0098, +0.0419, +0.2239, +0.3822, +0.1676, +0.0143, +0.1799, -3.1141, -2.5302, +1.1760, +0.1872, +0.2498, +0.1453, +0.2259, -1.1925),
    "log_bars": (-0.0105, +0.0228, +0.0113, +0.0337, -0.0501, -0.0166, +0.2931, -0.1886, +0.0125, -0.1405, +0.0016, +0.0213, -0.1379, +0.0158, -0.0787, +3.4669),
}

V2_FEATURES: Tuple[str, ...] = (
    "log_since", "at_ext", "pull", "pull2", "log_leg", "log_legbars", "log_arel",
    "rsi_side", "k_side", "di_side", "di_side_slope", "adx_level", "adx_slope", "log_atr_rel",
)
# 14 features (V2_FEATURES order) + intercept; V1-T195 pooled fit on M1–H1, USDJPY 2021–23 + EURUSD 2024
V2_COEF: Dict[str, Tuple[float, ...]] = {
    "p_next5": (-0.0423, -0.2046, -1.6242, +1.6700, +0.0264, -0.0309, +0.9592, -0.0472, +0.0139, +0.1852, +0.0668, +0.0168, +0.0698, -0.4557, -1.2497),
    "p_recent": (-3.8088, -2.6795, +1.9349, -1.3789, +0.1256, -0.1060, +0.4803, -0.2019, +0.1421, +0.3461, +0.4292, +0.1494, +0.3348, -0.1613, +0.7964),
    "p_turned": (+0.0603, +0.0328, +1.1484, -0.2018, +0.0110, -0.0423, +0.0637, +0.0474, -0.0302, +0.2747, +0.2131, +0.0255, -0.0465, +0.0156, -2.0798),
    "log_bars": (+0.0391, +0.0945, +0.5477, -0.5792, -0.0387, +0.0524, -0.5739, +0.0211, -0.0116, -0.2728, +0.0866, +0.0636, +0.0749, +0.4002, +2.8636),
}
V2_BARS_Q = (-0.6850, 0.1333, 0.8072)    # train residual quantiles of log(bars): q25, median, q75
ZZ_K = 4.0

_NAN = float("nan")


@dataclass(frozen=True)
class InflectionTurnReading:
    p_next5: float
    p_recent: float
    bars_to_turn: float
    seconds_to_turn: float
    leg_dir: int            # +1 leg up (latest extreme = high), -1 leg down, 0 unknown
    turn_side: int          # direction after the turn = -leg_dir
    bars_since_ext: int     # bars since the latest extreme of the leg
    pullback_atr: float     # move back from that extreme, ATR
    leg_atr: float          # leg size (high - low over ext_len closes), ATR
    breath: Optional[BreathSwingReading]
    z: Tuple[float, ...]
    p_turned: float = _NAN  # v2: P(the latest extreme is already the turn)
    leg_now: int = 0        # v2: leg_dir corrected by p_turned (v1: = leg_dir)
    bars_q25: float = _NAN
    bars_q75: float = _NAN
    model: str = "v2"


_EMPTY = InflectionTurnReading(_NAN, _NAN, _NAN, _NAN, 0, 0, 0, _NAN, _NAN, None, tuple([_NAN] * len(FEATURES)))


def zz_state(close: Sequence[float], atr: Sequence[float], k: float = ZZ_K) -> Tuple[int, int, int]:
    """Causal zigzag state after the last bar: (leg +1 / −1 / 0 before the first pivot, index of the
    leg's running extreme, index of the last confirmed pivot or −1). Same rule as zigzag_trades."""
    n = len(close)
    if n < 2:
        return 0, 0, -1
    hi = lo = float(close[0]); hi_i = lo_i = 0; up = 0; pi = -1
    for t in range(1, n):
        x = float(close[t])
        if x > hi:
            hi, hi_i = x, t
        if x < lo:
            lo, lo_i = x, t
        if up != -1 and hi - x >= k * float(atr[hi_i]):
            pi = hi_i; up, lo, lo_i = -1, x, t
        elif up != 1 and x - lo >= k * float(atr[lo_i]):
            pi = lo_i; up, hi, hi_i = 1, x, t
    return up, (hi_i if up == 1 else lo_i), pi


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, x))))


def _lin(b: Sequence[float], z: Sequence[float]) -> float:
    return b[-1] + sum(bi * zi for bi, zi in zip(b, z) if zi == zi)


def inflection_turn(close: Sequence[float], sd_close: Sequence[float], sd_open: Sequence[float],
                    atr: Sequence[float], stoch_k: Sequence[float], rsi: Sequence[float],
                    adx: Sequence[float], di_plus: Sequence[float], di_minus: Sequence[float], n: int = 250, period_seconds: Optional[float] = None,
                    ext_len: int = 20, coef: Optional[Dict[str, Sequence[float]]] = None,
                    model: str = "v2", zz_len: int = 500) -> InflectionTurnReading:
    """Probability and timing of the next price turn; see the module docstring. ``model="v1"`` (or a
    ``coef``) gives the V1-T135 reading; v2 runs the causal zz4 over the last ``zz_len`` closes."""
    m = min(len(close), len(sd_close), len(sd_open), len(atr), len(stoch_k), len(rsi), len(adx), len(di_plus), len(di_minus))
    if m < ext_len + 5:
        return _EMPTY
    if model == "v2" and coef is None:
        return _v2(close, atr, stoch_k, rsi, adx, di_plus, di_minus, m, n, period_seconds, zz_len)
    br = breath_swing(sd_close[:m], sd_open[:m], atr[:m], stoch_k[:m], rsi[:m], adx[:m], di_plus[:m], di_minus[:m], n=n, model="v1")  # v1: its coefficients were fit on v1 readings
    c = np.asarray(close[m - ext_len:m], float)
    a = float(atr[m - 1]); r = float(rsi[m - 1]); k = float(stoch_k[m - 1])
    if not (a > 0) or not np.isfinite(c).all():
        return _EMPTY
    ih, il = int(np.argmax(c)), int(np.argmin(c))
    leg = 1 if ih >= il else -1                     # the latest extreme decides the leg
    ie = ih if leg == 1 else il
    since = ext_len - 1 - ie
    pull = leg * (c[ie] - c[-1]) / a
    leg_atr = (c[ih] - c[il]) / a
    w = np.asarray(atr[max(0, m - n):m], float)
    am = float(np.nanmedian(w)) if np.isfinite(w).any() else _NAN
    def _spr(i: int) -> float:                      # signed DI spread at bar i, + = DI+ leads
        p_, q_ = float(di_plus[i]), float(di_minus[i])
        return (p_ - q_) / (p_ + q_) if p_ + q_ > 0 else _NAN
    ax_t, ax_5 = float(adx[m - 1]), float(adx[m - 6])
    z = (
        float(br.kind),
        br.energy_left if br.kind else _NAN,
        math.log(br.remaining) if br.kind and br.remaining > 0 else _NAN,
        br.p_end_next if br.kind else _NAN,
        leg * (r - 50.0) / 10.0,
        leg * (k - 50.0) / 25.0,
        math.log(a / am) if am and am > 0 else _NAN,
        leg * _spr(m - 1),                                      # + = DI agrees with the current leg
        math.log1p(since),
        1.0 if since == 0 else 0.0,
        pull,
        math.log(leg_atr) if leg_atr > 0 else _NAN,
        math.log(ax_t / 25.0) if ax_t > 0 else _NAN,           # ADX level
        (ax_t - ax_5) / 10.0,                                   # ADX 5-bar slope
        leg * (_spr(m - 1) - _spr(m - 6)),                      # DI spread change, + = the leg's DI still widening
    )
    cf = coef or COEF
    p5 = _sigmoid(_lin(cf["p_next5"], z))
    pr = _sigmoid(_lin(cf["p_recent"], z))
    bars = max(1.0, math.exp(max(-3.0, min(6.0, _lin(cf["log_bars"], z)))))
    return InflectionTurnReading(p5, pr, bars, bars * period_seconds if period_seconds else _NAN,
                                 leg, -leg, since, pull, leg_atr, br, z, leg_now=leg, model="v1")


def _v2(close, atr, stoch_k, rsi, adx, di_plus, di_minus, m: int, n: int,
        period_seconds: Optional[float], zz_len: int) -> InflectionTurnReading:
    lo = max(0, m - zz_len)
    c = np.asarray(close[lo:m], float)
    a = np.asarray(atr[lo:m], float)
    if not np.isfinite(c).all():
        return _EMPTY
    am = float(np.nanmedian(a)) if np.isfinite(a).any() else _NAN
    a = np.where(np.isfinite(a) & (a > 0), a, am)
    if not (am > 0):
        return _EMPTY
    up, ei, pi = zz_state(c, a)
    if up == 0 or pi < 0:
        return _EMPTY
    t = len(c) - 1
    at, ae = float(a[t]), float(a[ei])
    since = t - ei
    pull = up * (c[ei] - c[t]) / ae
    leg = abs(c[ei] - c[pi]) / ae
    w = np.asarray(atr[max(0, m - n):m], float)
    amed = float(np.nanmedian(w)) if np.isfinite(w).any() else _NAN
    r = float(rsi[m - 1]); k = float(stoch_k[m - 1])
    def _spr(i: int) -> float:
        p_, q_ = float(di_plus[i]), float(di_minus[i])
        return (p_ - q_) / (p_ + q_) if p_ + q_ > 0 else _NAN
    ax_t, ax_5 = float(adx[m - 1]), float(adx[m - 6])
    z = (
        math.log1p(since), 1.0 if since == 0 else 0.0, pull, pull * pull / 4.0,
        math.log(max(leg, 1e-3)), math.log1p(ei - pi), math.log(max(at / ae, 1e-3)),
        up * (r - 50.0) / 10.0, up * (k - 50.0) / 25.0, up * _spr(m - 1), up * (_spr(m - 1) - _spr(m - 6)),
        math.log(max(ax_t / 25.0, 1e-3)) if ax_t == ax_t else _NAN, (ax_t - ax_5) / 10.0,
        math.log(max(float(atr[m - 1]) / amed, 1e-3)) if amed and amed > 0 and float(atr[m - 1]) > 0 else _NAN,
    )
    p5 = _sigmoid(_lin(V2_COEF["p_next5"], z))
    pr = _sigmoid(_lin(V2_COEF["p_recent"], z))
    pt = _sigmoid(_lin(V2_COEF["p_turned"], z))
    lb = max(-3.0, min(6.0, _lin(V2_COEF["log_bars"], z)))
    q25, q50, q75 = (max(1.0, math.exp(lb + q)) for q in V2_BARS_Q)
    return InflectionTurnReading(p5, pr, q50, q50 * period_seconds if period_seconds else _NAN,
                                 up, -up, since, pull, leg, None, z,
                                 p_turned=pt, leg_now=-up if pt > 0.5 else up, bars_q25=q25, bars_q75=q75, model="v2")


inflectionTurn = inflection_turn
