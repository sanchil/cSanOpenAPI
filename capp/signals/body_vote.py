"""
peak_trough_sig_v2 — weighted candle-body vote (TASKS.txt TASK 27, V1-T46; not MQ4).

Every closed candle has a body top (its "peak", max(open, close): the open of
a red candle, the close of a green one) and a body bottom (its "trough",
min(open, close)). Wicks are ignored. The newest closed candle (t-1; the live
candle t-0 is never used) is compared with each of the ``lookback`` candles
before it (t-2 … t-(lookback+1)):

    top[t-1]    > top[t-k]    → peak vote   +w_k   (higher peak  → BUY)
    top[t-1]    < top[t-k]    → peak vote   −w_k   (lower peak   → SELL)
    bottom[t-1] > bottom[t-k] → trough vote +w_k   (higher trough → BUY)
    bottom[t-1] < bottom[t-k] → trough vote −w_k   (lower trough  → SELL)
    equal                     → no vote

Weights (exponential by candle position, newest comparison heaviest):
w_k = decay^(k-2) for the candle at t-k, i.e. 1, d, d², … from t-2 onward.
Scores are normalised by the sum of the weights, so each lies in [-1, +1].
Peak side = sign(peak score), trough side = sign(trough score).

Trend direction: sign of the slope of a moving average over the closed bars
(ima[t-1] − ima[t-1-span]; Strategy_1 / 2 use ima14). No ATR or other scaling.

Output:
    trend flat / unknown, or not enough candles        → NOSIG
    peak side != trough side (or either is 0)          → NOSIG  (momentum
                                                         fading / undecided:
                                                         hold)
    sides agree and match the trend                    → BUY / SELL
    sides agree against the trend                      → CLOSE  (counter-trend
                                                         push: exit, no entry)

Corrections to the TASK 27 draft (see docs/design_v1.txt V1-T46):
- The upward and downward blocks give identical votes (higher → BUY, lower →
  SELL in both), so the trend cannot change the vote. Its job here is a
  gate: an agreed vote is only traded in the trend's direction.
- w = α(1−α)^k with α = 0.7–0.75 makes the nearest comparison outweigh all
  the others combined (true for any α > 0.5), so the vote would collapse to
  "t-1 vs t-2". 0.7–0.75 is used as the per-candle decay d instead.
- Count-table typos: "(1xBUY, 5xSELL)" is (0xBUY, 5xSELL); the trough rows
  set the trough signal, not the peak signal. Ties cast no vote.
"""

from __future__ import annotations

from typing import Sequence, Tuple

from csys.ctypes import DTYPE, SIG

PT2_LOOKBACK = 5        # compare t-1 with t-2 … t-6
PT2_DECAY = 0.75        # weight multiplier per older candle
PT2_TREND_MA = 14       # ima period for the trend direction (14 or 30)
PT2_TREND_SPAN = 5      # trend slope = ima[t-1] − ima[t-1-span]


def _sign(x: float) -> int:
    return 1 if x > 0.0 else (-1 if x < 0.0 else 0)


def body_vote(
    opens: Sequence[float],
    closes: Sequence[float],
    lookback: int = PT2_LOOKBACK,
    decay: float = PT2_DECAY,
) -> Tuple[float, float]:
    """Normalised (peak score, trough score) in [-1, +1] for the last candle
    of ``opens`` / ``closes`` (oldest → newest, closed candles only).
    NaN when fewer than lookback + 1 candles or any price is NaN."""
    nan = float("nan")
    if lookback < 1 or not (0.0 < decay <= 1.0):
        raise ValueError("lookback must be >= 1 and 0 < decay <= 1")
    n = len(opens)
    if n != len(closes) or n < lookback + 1:
        return nan, nan
    o = list(opens[n - lookback - 1:])
    c = list(closes[n - lookback - 1:])
    if any(v != v for v in o) or any(v != v for v in c):
        return nan, nan
    top1, bot1 = max(o[-1], c[-1]), min(o[-1], c[-1])
    p = t = wsum = 0.0
    w = 1.0
    for j in range(2, lookback + 2):          # candle t-j is at index -j
        top, bot = max(o[-j], c[-j]), min(o[-j], c[-j])
        p += w * _sign(top1 - top)
        t += w * _sign(bot1 - bot)
        wsum += w
        w *= decay
    return p / wsum, t / wsum


def peak_trough_sig_v2(
    opens: Sequence[float],
    closes: Sequence[float],
    trend_slope: float,
    *,
    lookback: int = PT2_LOOKBACK,
    decay: float = PT2_DECAY,
) -> Tuple[SIG, DTYPE]:
    """Signal and data (val1 peak score, val2 trough score, val3 trend sign,
    val4 agreed side +1 / -1 / 0, val5 candles compared)."""
    d = DTYPE()
    p, t = body_vote(opens, closes, lookback, decay)
    d.val1, d.val2 = p, t
    if trend_slope == trend_slope:
        d.val3 = float(_sign(trend_slope))
    if p != p or t != t:
        return SIG.NOSIG, d
    d.val5 = float(lookback)
    side = _sign(p) if _sign(p) == _sign(t) else 0
    d.val4 = float(side)
    trend = 0 if d.val3 != d.val3 else int(d.val3)
    if trend == 0 or side == 0:
        return SIG.NOSIG, d
    if side == trend:
        return (SIG.BUY if side > 0 else SIG.SELL), d
    return SIG.CLOSE, d
