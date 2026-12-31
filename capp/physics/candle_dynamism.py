"""Candle dynamism (TASK 163, V1-T206): how a candle was formed, and how tradable the next ones are. Not MQ4.

User: a finished candle shows its body and shadows but not how it got there; read the candle while it lives (per tick, or per
minute on M5), newest data first, and turn it into a tradability measure of the candle finished at t1.

Input: the k one-minute bars inside each parent candle (M5 = 5 … M30 = 30), prices in pips.
  minute_range   mean high − low of the minutes, the size of the candle's inner beat
  colour_flips   how often the live body changed colour (minute closes crossing the candle's open)
  step_flips     share of neighbouring minute moves with opposite signs; a coin toss gives about 0.46 (some minutes don't move)
  w_body         live body over the candle's life, newest minutes weigh most (half-life k / 4), in ATR; + = green
  tradability    P(the net move over the next ``horizon`` parent candles is at least 3 × cost, either way)
                   = σ(−1.45 + 1.677 · ln(ATR √horizon / (3 cost)) + 0.911 · ln(minute_range √k / ATR))
Fitted on USDJPY 2021–23 and EURUSD 2024 (M5, M15, M30; horizon 1 and 5), checked on later years; New York 15:00–19:00 is left
out (rollover spreads). It says how far, never which way: body, colour and flips hold no side (V1-T206). Not wired.

``live_tradability`` (V1-T219) is the static + dynamic reading, updated every minute while the M5 candle forms:
  P(|net move of the next 15 minutes| >= 3 × cost) from the closed candles (ATR, minute range), the usual size of the coming quarter
  hour at this time of day, the last 4 h against their usual size, and the minutes of the live candle so far. One formula for both
  pairs (same fit years), AUC 0.714 USDJPY / 0.707 EURUSD on later years; said 0.65 → true 0.63. Size only, no side.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

import numpy as np

TR_COEF = (-1.45, 1.677, 0.911)      # intercept, ATR against the cost, minute range against the ATR
TR_COSTS = 3.0                       # a move worth trading, in round-turn costs
LIVE_COEF = (-1.045, 0.354, 0.394, 0.759, 0.461, 0.316)  # intercept, then the arguments of live_tradability in order


@dataclass(frozen=True)
class CandleDynamism:
    """Arrays with one value per parent candle."""
    minute_range: np.ndarray
    colour_flips: np.ndarray
    step_flips: np.ndarray
    w_body: np.ndarray
    tradability: np.ndarray


def candle_dynamism(open_: Sequence, high: Sequence, low: Sequence, close: Sequence, atr: Sequence[float], cost: float,
                    horizon: int = 1) -> CandleDynamism:
    """``open_`` … ``close``: (candles, k) one-minute bars in pips, oldest → newest (one candle may be 1-D); ``atr``: ATR of the
    parent candles in pips, this candle included; ``cost``: round turn in pips. NaN where the ATR or the range is not > 0."""
    o, h, l, c = (np.atleast_2d(np.asarray(v, float)) for v in (open_, high, low, close))
    a = np.atleast_1d(np.asarray(atr, float))
    k = c.shape[1]
    if k < 3 or cost <= 0 or horizon < 1:
        raise ValueError("needs at least 3 minutes per candle, a cost and a horizon")
    a = np.where(a > 0, a, np.nan)
    body = c - o[:, :1]
    step = np.diff(np.c_[o[:, 0], c], axis=1)
    w = 0.5 ** (np.arange(k)[::-1] / (k / 4))
    mr = (h - l).mean(1)
    x = TR_COEF[0] + TR_COEF[1] * np.log(a * horizon ** 0.5 / (TR_COSTS * cost)) \
        + TR_COEF[2] * np.log(np.where(mr > 0, mr, np.nan) * k ** 0.5 / a)
    return CandleDynamism(mr, (body[:, 1:] * body[:, :-1] < 0).sum(1).astype(float), (step[:, 1:] * step[:, :-1] < 0).mean(1),
                          body @ w / w.sum() / a, 1.0 / (1.0 + np.exp(-x)))


def live_tradability(atr, minute_range, usual, level, live_range, cost: float):
    """P(the next 15 minutes move >= 3 × cost, either way). Pips; scalars or arrays; NaN in, NaN out.

    ``atr`` ATR(21) of closed M5 candles as high − low, ``minute_range`` mean minute range of the last closed M5 candle, ``usual``
    RMS minute move usual for the next 15 minutes at this time of day, ``level`` RMS minute move of the last 4 h over its usual,
    ``live_range`` mean minute range of the live candle so far."""
    if cost <= 0:
        raise ValueError("cost must be > 0")
    ln = lambda v, c: np.log(np.maximum(np.asarray(v, float), 0.02) / c)
    b = LIVE_COEF
    x = b[0] + b[1] * ln(atr, cost) + b[2] * ln(minute_range, cost) + b[3] * ln(usual, cost) + b[4] * ln(level, 1.0) \
        + b[5] * ln(live_range, cost)
    return 1.0 / (1.0 + np.exp(-x))
