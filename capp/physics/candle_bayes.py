"""Candle-body Bayesian metric (TASKS.txt TASK 59, V1-T71; not MQ4, not wired).

A heuristic metric for a guard-window sensor: each closed candle (O, H, L, C,
V) is read as evidence for or against the open trade, and a posterior
P(trade moves its way) is updated candle by candle.

1. Candle pressure (one candle → P(buy pressure), 0..1)
   Built on candle_character (MQ4 struct CandleCharacter, V1-T58), all in
   pips. R = high − low.
     body dominates (body / R > limit):  the body speaks.
         green → BUY, red → SELL, strength = body / R
     tails dominate (body / R <= limit): the tails speak (rejection).
         long lower tail (sellers rejected) → BUY, long upper tail → SELL,
         strength = |lower − upper| / R
     doji / no range: no information.
   p_buy = 0.5 + 0.5 · signed strength.
   Tail reading: the standard one (hammer: a long lower tail is bullish;
   shooting star: a long upper tail is bearish). The opposite reading
   ("resistance") is not used.
   mode "clv": p_buy = 0.5 + 0.5 · CLV with CLV = (2C − H − L) / R. Note
   CLV = (C − O)/R + (lower − upper)/R exactly: body and tails added with
   equal weight (Chaikin's close location value). The default mode
   "heuristic" lets the dominant part speak instead.
   Shrinkage (never scaled up): a candle small against the ATR or quiet
   against a reference volume says less, so p_buy moves toward 0.5:
     p = 0.5 + (p_buy − 0.5) · w_size · w_vol,
     w_size = min(1, R / ATR), w_vol = min(1, V / V_ref) (1 when not given).

2. Bayesian update (per candle of the guard window)
   H = "the trade moves its way" (price pressure on the trade's side).
   p_side = p_buy (BUY) or 1 − p_buy (SELL).
   likelihood      P(e | H)  = 0.5 + κ · (p_side − 0.5)
   likelihood_alt  P(e | ¬H) = 0.5 − κ · (p_side − 0.5)
   evidence        P(e)      = P(e|H) · prior + P(e|¬H) · (1 − prior)
   posterior       P(H | e)  = P(e|H) · prior / P(e)
   The posterior becomes the next candle's prior. A neutral candle
   (p_side = 0.5) leaves it unchanged. κ (0..1, default 0.5) is the trust
   in one candle; with κ < 1 no single candle can force 0 or 1. Heuristic,
   not fitted: κ, limit and the prior should later come from replay trades.

3. Time decay (TASK 60, optional)
   Hope fades with time: before each candle's update the prior loses
   log-odds, a little at candle 1 and a little more each candle after:
     logit(prior_t) = logit(posterior_{t−1}) − δ · t        (t = 1, 2, …)
   The flaw is known (trades do recover); it is a deliberate assumption.
   decay_for_window(N, floor) picks δ so that a trade whose candles carry
   no information (p_side = 0.5) falls from the start prior to the floor
   exactly at candle N:  δ = 2 · (logit(prior0) − logit(floor)) / (N(N+1)).
   With floor = the sensor's fail bar this mirrors touch: silence for N
   candles fails at N; adverse candles fail sooner, supportive candles
   hold it up or pass it.

Use as a sensor (not built): pass when the posterior >= an upper bar (e.g.
0.7), fail when it falls <= a lower bar or the window ends; see
docs/algo.txt §12.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import List, Optional, Sequence, Union

from csys.ctypes import SIG

from capp.physics.metrics import candle_character

CB_LIMIT = 0.3          # body / range at or below which the tails dominate (MQ4 limit)
CB_KAPPA = 0.5          # trust in one candle (0 = ignore, 1 = take p_side at face value)
CB_PRIOR = 0.5          # neutral prior P(H)
CB_MODES = ("heuristic", "clv")


def _logit(p: float) -> float:
    p = min(max(p, 1e-12), 1.0 - 1e-12)
    return math.log(p / (1.0 - p))


def _sigmoid(x: float) -> float:
    if x >= 0:
        return 1.0 / (1.0 + math.exp(-x))
    z = math.exp(x)                      # x < 0: no overflow for large |x|
    return z / (1.0 + z)


def decay_for_window(n: int, floor: float = 0.3, prior: float = CB_PRIOR) -> float:
    """δ (log-odds per candle², TASK 60) that takes a no-information trade
    from ``prior`` to ``floor`` at candle ``n`` (cumulative δ·n(n+1)/2)."""
    if n < 1 or not 0.0 < floor < prior < 1.0:
        raise ValueError("need n >= 1 and 0 < floor < prior < 1")
    return 2.0 * (_logit(prior) - _logit(floor)) / (n * (n + 1))


@dataclass(frozen=True)
class CandlePressure:
    """One candle read as buy / sell pressure."""

    p_buy: float = 0.5           # after shrinkage, 0..1 (0.5 = no information)
    p_raw: float = 0.5           # before shrinkage
    reading: str = "none"        # body_green | body_red | tail_lower | tail_upper | doji | none | clv
    strength: float = 0.0        # signed −1..1 before shrinkage (+ = BUY)
    body_ratio: float = float("nan")
    clv: float = float("nan")    # (2C − H − L) / R, −1..1
    w_size: float = 1.0
    w_vol: float = 1.0


@dataclass(frozen=True)
class BayesStep:
    """One candle's Bayesian update."""

    bar: int                     # 1 = first candle of the window
    prior: float
    likelihood: float            # P(e | H)
    likelihood_alt: float        # P(e | ¬H)
    evidence: float              # P(e)
    posterior: float             # P(H | e)
    p_side: float                # candle pressure on the trade's side
    reading: str = "none"
    prior_raw: float = float("nan")   # last posterior before the time decay (TASK 60)
    decay: float = 0.0                # log-odds removed by the time decay this candle


def _side_sign(side: Union[int, SIG]) -> int:
    if side in (SIG.BUY, 1):
        return 1
    if side in (SIG.SELL, -1):
        return -1
    raise ValueError("side must be SIG.BUY / SIG.SELL or +1 / −1")


def candle_pressure(
    o: float, h: float, l: float, c: float, pip_size: float, *,
    v: Optional[float] = None, v_ref: Optional[float] = None,
    atr_pips: Optional[float] = None, limit: float = CB_LIMIT, mode: str = "heuristic",
) -> CandlePressure:
    """P(buy pressure) of one candle (see module docstring)."""
    if mode not in CB_MODES:
        raise ValueError(f"mode must be one of {CB_MODES}")
    cc = candle_character([o], [h], [l], [c], pip_size, limit=limit, shift=0)
    rng = cc.range_pips
    if not (rng == rng and rng > 0):
        return CandlePressure(reading="none")
    clv = 2.0 * cc.close_location - 1.0
    if mode == "clv":
        s, reading = clv, "clv"
    elif cc.color == "doji":
        s, reading = (cc.lower_tail_pips - cc.upper_tail_pips) / rng, "doji"
    elif cc.body_dominates:
        s = cc.body_ratio if cc.color == "green" else -cc.body_ratio
        reading = f"body_{cc.color}"
    else:
        s = (cc.lower_tail_pips - cc.upper_tail_pips) / rng
        reading = "tail_lower" if s > 0 else ("tail_upper" if s < 0 else "doji")
    s = max(-1.0, min(1.0, s))
    w_size = 1.0
    if atr_pips is not None and atr_pips == atr_pips and atr_pips > 0:
        w_size = min(1.0, rng / atr_pips)
    w_vol = 1.0
    if v is not None and v_ref is not None and v == v and v_ref == v_ref and v_ref > 0:
        w_vol = min(1.0, max(0.0, v / v_ref))
    p_raw = 0.5 + 0.5 * s
    return CandlePressure(p_buy=0.5 + (p_raw - 0.5) * w_size * w_vol, p_raw=p_raw,
                          reading=reading, strength=s, body_ratio=cc.body_ratio,
                          clv=clv, w_size=w_size, w_vol=w_vol)


def bayes_step(prior: float, p_side: float, kappa: float = CB_KAPPA, bar: int = 1,
               reading: str = "none") -> BayesStep:
    """One Bayesian update of P(H) with a candle whose side pressure is p_side."""
    if not 0.0 <= kappa <= 1.0:
        raise ValueError("kappa must be in [0, 1]")
    lh = 0.5 + kappa * (p_side - 0.5)
    la = 0.5 - kappa * (p_side - 0.5)
    ev = lh * prior + la * (1.0 - prior)
    post = lh * prior / ev if ev > 0 else prior
    return BayesStep(bar=bar, prior=prior, likelihood=lh, likelihood_alt=la,
                     evidence=ev, posterior=post, p_side=p_side, reading=reading)


class CandleBayes:
    """Running posterior over a trade's guard window: start(side), then
    update() once per closed in-trade candle."""

    def __init__(self, pip_size: float, *, prior: float = CB_PRIOR, kappa: float = CB_KAPPA,
                 limit: float = CB_LIMIT, mode: str = "heuristic", decay: float = 0.0) -> None:
        """``decay``: δ of the time decay (0 = off; see decay_for_window)."""
        self.pip_size, self.prior0, self.kappa = float(pip_size), float(prior), float(kappa)
        self.limit, self.mode, self.decay = float(limit), mode, float(decay)
        self.side = 0
        self.steps: List[BayesStep] = []

    def start(self, side: Union[int, SIG], prior: Optional[float] = None) -> None:
        self.side = _side_sign(side)
        if prior is not None:
            self.prior0 = float(prior)
        self.steps = []

    @property
    def posterior(self) -> float:
        return self.steps[-1].posterior if self.steps else self.prior0

    def update(self, o: float, h: float, l: float, c: float, *, v: Optional[float] = None,
               v_ref: Optional[float] = None, atr_pips: Optional[float] = None) -> BayesStep:
        if not self.side:
            raise RuntimeError("call start(side) first")
        cp = candle_pressure(o, h, l, c, self.pip_size, v=v, v_ref=v_ref, atr_pips=atr_pips,
                             limit=self.limit, mode=self.mode)
        p_side = cp.p_buy if self.side > 0 else 1.0 - cp.p_buy
        t = len(self.steps) + 1
        raw = self.posterior
        dec = self.decay * t
        prior = _sigmoid(_logit(raw) - dec) if dec else raw
        st = bayes_step(prior, p_side, self.kappa, t, cp.reading)
        st = BayesStep(**{**st.__dict__, "prior_raw": raw, "decay": dec})
        self.steps.append(st)
        return st


def candle_bayes(
    opens: Sequence[float], highs: Sequence[float], lows: Sequence[float],
    closes: Sequence[float], side: Union[int, SIG], pip_size: float, *,
    volumes: Optional[Sequence[float]] = None, v_ref: Optional[float] = None,
    atr_pips: Optional[float] = None, prior: float = CB_PRIOR, kappa: float = CB_KAPPA,
    limit: float = CB_LIMIT, mode: str = "heuristic", decay: float = 0.0,
) -> List[BayesStep]:
    """The guard window's candles (oldest → newest, first in-trade candle
    first) → one BayesStep per candle (prior, likelihood, evidence,
    posterior). ``atr_pips``: e.g. the ATR at entry; ``v_ref``: e.g. the
    mean tick volume of recent bars."""
    cb = CandleBayes(pip_size, prior=prior, kappa=kappa, limit=limit, mode=mode, decay=decay)
    cb.start(side)
    n = min(len(opens), len(highs), len(lows), len(closes))
    for i in range(n):
        v = volumes[i] if volumes is not None and i < len(volumes) else None
        vals = (opens[i], highs[i], lows[i], closes[i])
        if not all(math.isfinite(float(x)) for x in vals):
            continue
        cb.update(*vals, v=v, v_ref=v_ref, atr_pips=atr_pips)
    return cb.steps
