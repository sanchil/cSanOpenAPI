"""Candle trade probability: one closed candle → P(buy pressure) (TASKS.txt
TASK 61, V1-T73; metric layer, extensible).

Every candle gets a probability that its pressure is on the buy side,
0..1 (0.5 = no information; P(sell) = 1 − P(buy)). Sensors (capp/sensors)
consume it; they never compute candle anatomy themselves.

Methods are pluggable: CANDLE_PROBS maps a name to a CandleProbMethod
(function + compute cost + description). register_candle_prob() adds one.

Built-in methods (all O(1) per candle, a few float operations; see
COST_NOTE for measured times):
  heuristic  (default) candle structure: the body speaks when it dominates
             (body / range > 0.3), else the tails (long lower = buy, long upper
             = sell); TASK 59, capp/physics/candle_bayes.candle_pressure.
  clv        Chaikin close location value: 0.5 + 0.5 · (2C − H − L) / R
             (= body and tails with equal weight).
  body       body only: 0.5 + 0.5 · (C − O) / R (baseline).
All methods share the shrinkage toward 0.5 (never scaled up): × min(1, R /
ATR) and × min(1, V / V_ref) when ATR / V_ref are given.

A method's worth is its accuracy, not its form: tools/candle_prob_eval.py
ranks methods by how well P(buy) predicts the next N candles (AUC).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Callable, Dict, Optional

from capp.physics.candle_bayes import CB_LIMIT, candle_pressure

_NAN = float("nan")


@dataclass(frozen=True)
class CandleInput:
    """One closed candle plus its context (prices; distances become pips)."""

    o: float
    h: float
    l: float
    c: float
    pip: float
    v: float = _NAN                # tick volume
    atr_pips: float = _NAN         # shrink small candles (e.g. ATR at entry)
    v_ref: float = _NAN            # shrink quiet candles (e.g. mean volume before entry)


@dataclass(frozen=True)
class CandleProbMethod:
    name: str
    fn: Callable[[CandleInput], float]     # → P(buy) before shrinkage, 0..1
    cost: str = "O(1)"
    description: str = ""


def _opt(x: float) -> Optional[float]:
    return x if x == x else None


def _shrink(p_raw: float, ci: CandleInput) -> float:
    rng = (ci.h - ci.l) / ci.pip if ci.pip else _NAN
    w = 1.0
    if ci.atr_pips == ci.atr_pips and ci.atr_pips > 0 and rng == rng:
        w *= min(1.0, rng / ci.atr_pips)
    if ci.v == ci.v and ci.v_ref == ci.v_ref and ci.v_ref > 0:
        w *= min(1.0, max(0.0, ci.v / ci.v_ref))
    return 0.5 + (p_raw - 0.5) * w


def _heuristic(ci: CandleInput) -> float:
    return candle_pressure(ci.o, ci.h, ci.l, ci.c, ci.pip, limit=CB_LIMIT).p_raw


def _clv(ci: CandleInput) -> float:
    r = ci.h - ci.l
    return 0.5 if r <= 0 else 0.5 + 0.5 * (2.0 * ci.c - ci.h - ci.l) / r


def _body(ci: CandleInput) -> float:
    r = ci.h - ci.l
    return 0.5 if r <= 0 else 0.5 + 0.5 * (ci.c - ci.o) / r


CANDLE_PROBS: Dict[str, CandleProbMethod] = {}


def register_candle_prob(name: str, fn: Callable[[CandleInput], float], *,
                         cost: str = "O(1)", description: str = "") -> None:
    """Add (or replace) a method. ``fn`` returns P(buy) before shrinkage."""
    CANDLE_PROBS[name] = CandleProbMethod(name, fn, cost, description)


register_candle_prob("heuristic", _heuristic,
                     description="body when body/range > 0.3, else tails (TASK 59; default)")
register_candle_prob("clv", _clv, description="Chaikin close location value (2C − H − L)/R")
register_candle_prob("body", _body, description="body only (C − O)/R; baseline")

DEFAULT_CANDLE_PROB = "heuristic"
COST_NOTE = ("measured 2026-12-07 (Python 3.12, one core): heuristic ≈ 6 µs, clv / body ≈ 1 µs "
             "per candle incl. shrinkage; negligible next to compute_indicators per bar")


def candle_prob(ci: CandleInput, method: str = DEFAULT_CANDLE_PROB) -> float:
    """P(buy pressure) of one closed candle, 0..1 (0.5 = no information)."""
    try:
        m = CANDLE_PROBS[method]
    except KeyError:
        raise ValueError(f"unknown candle prob method {method!r}; have {sorted(CANDLE_PROBS)}")
    if not all(math.isfinite(x) for x in (ci.o, ci.h, ci.l, ci.c)) or not ci.pip:
        return 0.5
    p = float(m.fn(ci))
    return _shrink(min(1.0, max(0.0, p)), ci)


def candle_prob_side(ci: CandleInput, side: int, method: str = DEFAULT_CANDLE_PROB) -> float:
    """P(pressure on ``side``): side +1 = BUY, −1 = SELL."""
    p = candle_prob(ci, method)
    return p if side > 0 else 1.0 - p
