"""Built-in sensors (TASK 61, V1-T73). Compute cost per closed in-trade candle
is listed on each class (`cost`) and in SENSORS; all are O(1) and cheap
(microseconds); the candle-probability method dominates (heuristic ≈ 6 µs).

  TouchSensor   raw metric: best high (BUY) / low (SELL) beyond entry vs
                k × ATR pips. PASS on the first touch. (TASK 53 / 56, V1-T70)
  BayesSensor   P(trade moves its way) updated per candle from a candle
                probability (capp.physics.candle_prob): P(e|H) = 0.5 + κ(p −
                0.5); optional time decay δ·t (TASK 60). PASS at >= hi, FAIL at
                <= lo. (TASK 59, V1-T71)
  LogitSensor   evidence sum in log-odds: score = Σ w · logit(p_side), value =
                sigmoid(bias + score) — a naive-Bayes / logistic form that
                trusts confident candles more than BayesSensor does. PASS at
                >= hi, FAIL at <= lo. New, untested in replay.
  ProfitRetentionSensor  closeOnProfitPercentageSIG (V1-T60) on the candle
                closes: tracks the peak profit, CLOSE once armed and the
                profit falls below (1 − pct) × peak. Profit sensor; the
                Strategy_1 (guard) retention exit. (TASK 62)
  LossDeepeningSensor    closeOnLossPercentageSIG + LossTracker (V1-T69):
                FAIL when the loss deepens past (1 + pct) × reference
                (swing / step reference, arm floor). Loss sensor. (TASK 62)
  ZigZagSensor / OracleTrendSensor  market trend (causal zigzag / forward
                oracle, k × ATR), primed from ctx.history: PASS once the trend
                side equals the trade side; FAIL only through a GuardWindow.
                (TASK 95, V1-T107)
  AnyOf / AllOf combine sensors (PASS on any / all; FAIL on all / any).
  GuardWindow   sensor + window: FAIL when the window ends (n candles)
                without a PASS. The Strategy_1 touch guard is
                GuardWindow(TouchSensor) or GuardWindow(AnyOf(Touch, Bayes)).
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional

from capp.physics.candle_bayes import _logit, _sigmoid, bayes_step, decay_for_window
from capp.physics.candle_prob import DEFAULT_CANDLE_PROB, CandleInput, candle_prob_side
from capp.signals.signals import (COLP_ARM_PIPS, COLP_PERCENTAGE, COPP_ARM_FACTOR,
                                  COPP_CLOSE_PIPS, COPP_PERCENTAGE, LossTracker, SanSignals)
from capp.signals.oracle_trend import OracleTrendSig
from capp.signals.zig_zag import ZigZagSig
from csys.ctypes import SIG
from capp.sensors.base import (SENSORS, EntryContext, Sensor, SensorReading, Verdict,
                               register_sensor)

_NAN = float("nan")


def _with_ctx(ci: CandleInput, ctx: EntryContext) -> CandleInput:
    """Fill the candle's ATR / V_ref from the entry context when unset."""
    if ci.atr_pips == ci.atr_pips and ci.v_ref == ci.v_ref:
        return ci
    return CandleInput(ci.o, ci.h, ci.l, ci.c, ci.pip, ci.v,
                       ci.atr_pips if ci.atr_pips == ci.atr_pips else ctx.atr_pips,
                       ci.v_ref if ci.v_ref == ci.v_ref else ctx.v_ref)


@register_sensor
class TouchSensor(Sensor):
    """value = best favourable excursion / threshold (1 = touched)."""

    kind = "touch"
    cost = "O(1) per candle, ≈ 0.5 µs"

    def __init__(self, k: float, fallback_pips: float = 1.0) -> None:
        super().__init__()
        self.k, self.fallback_pips = float(k), float(fallback_pips)
        self.thr = _NAN
        self.best = -math.inf

    def _start(self) -> None:
        a = self.ctx.atr_pips
        self.thr = self.k * a if a == a and a > 0 else self.fallback_pips
        self.best = -math.inf

    def _update(self, ci: CandleInput) -> SensorReading:
        ext = ci.h if self.side > 0 else ci.l
        fav = self.side * (ext - self.ctx.entry) / self.ctx.pip
        if fav == fav:
            self.best = max(self.best, fav)
        v = self.best / self.thr if self.thr > 0 else _NAN
        return SensorReading(v, Verdict.PASS if self.best >= self.thr else Verdict.HOLD)

    def params(self) -> Dict[str, Any]:
        return {"k": self.k, "fallback_pips": self.fallback_pips}

    def _state(self) -> Dict[str, Any]:
        return {"thr": self.thr, "best": self.best if self.best > -math.inf else None}

    def _load(self, s: Dict[str, Any]) -> None:
        self.thr = float(s.get("thr", _NAN))
        self.best = -math.inf if s.get("best") is None else float(s["best"])


@register_sensor
class BayesSensor(Sensor):
    """value = posterior P(trade moves its way)."""

    kind = "bayes"
    cost = "O(1) per candle, ≈ 7 µs (heuristic method)"

    def __init__(self, method: str = DEFAULT_CANDLE_PROB, kappa: float = 0.5, prior: float = 0.5,
                 hi: Optional[float] = 0.7, lo: Optional[float] = None,
                 decay_n: Optional[int] = None, floor: float = 0.3) -> None:
        super().__init__()
        self.method, self.kappa, self.prior = method, float(kappa), float(prior)
        self.hi, self.lo, self.decay_n, self.floor = hi, lo, decay_n, float(floor)
        self.decay = decay_for_window(decay_n, floor, prior) if decay_n else 0.0
        self.post = self.prior

    def _start(self) -> None:
        self.post = self.prior

    def _update(self, ci: CandleInput) -> SensorReading:
        p_side = candle_prob_side(_with_ctx(ci, self.ctx), self.side, self.method)
        prior = self.post
        if self.decay:
            prior = _sigmoid(_logit(prior) - self.decay * self.bars)
        self.post = bayes_step(prior, p_side, self.kappa).posterior
        if self.hi is not None and self.post >= self.hi:
            return SensorReading(self.post, Verdict.PASS)
        if self.lo is not None and self.post <= self.lo:
            return SensorReading(self.post, Verdict.FAIL)
        return SensorReading(self.post, Verdict.HOLD)

    def params(self) -> Dict[str, Any]:
        return {"method": self.method, "kappa": self.kappa, "prior": self.prior, "hi": self.hi,
                "lo": self.lo, "decay_n": self.decay_n, "floor": self.floor}

    def _state(self) -> Dict[str, Any]:
        return {"post": self.post}

    def _load(self, s: Dict[str, Any]) -> None:
        self.post = float(s.get("post", self.prior))


LOGIT_W_AUTO = -1.0     # profile value: take w from logit_w_for_tf


def logit_w_for_tf(tf_minutes: float) -> float:
    """LogitSensor weight per timeframe (TASK 63 follow-up, one-year replay
    grid of touch | logit): w = min(1, 30 / TF minutes) → M1–M30 1.0, H1 0.5,
    H4 0.125; pass point S* = logit(0.7) / w. Keeps 1.5× below the w at which
    the logit starts passing stuck trades (M30 1.5, H1 0.75)."""
    tf = float(tf_minutes)
    return min(1.0, 30.0 / tf) if tf > 0 else 1.0


@register_sensor
class LogitSensor(Sensor):
    """value = sigmoid(bias + Σ w · logit(p_side)), p clipped to [1 − clip, clip]."""

    kind = "logit"
    cost = "O(1) per candle, ≈ 7 µs (heuristic method)"

    def __init__(self, method: str = DEFAULT_CANDLE_PROB, weight: float = 0.5, bias: float = 0.0,
                 hi: Optional[float] = 0.7, lo: Optional[float] = None, clip: float = 0.95) -> None:
        super().__init__()
        self.method, self.weight, self.bias = method, float(weight), float(bias)
        self.hi, self.lo, self.clip = hi, lo, float(clip)
        self.score = 0.0

    def _start(self) -> None:
        self.score = 0.0

    def _update(self, ci: CandleInput) -> SensorReading:
        p = candle_prob_side(_with_ctx(ci, self.ctx), self.side, self.method)
        p = min(self.clip, max(1.0 - self.clip, p))
        self.score += self.weight * _logit(p)
        v = _sigmoid(self.bias + self.score)
        if self.hi is not None and v >= self.hi:
            return SensorReading(v, Verdict.PASS)
        if self.lo is not None and v <= self.lo:
            return SensorReading(v, Verdict.FAIL)
        return SensorReading(v, Verdict.HOLD)

    def params(self) -> Dict[str, Any]:
        return {"method": self.method, "weight": self.weight, "bias": self.bias, "hi": self.hi,
                "lo": self.lo, "clip": self.clip}

    def _state(self) -> Dict[str, Any]:
        return {"score": self.score}

    def _load(self, s: Dict[str, Any]) -> None:
        self.score = float(s.get("score", 0.0))


@register_sensor
class ProfitRetentionSensor(Sensor):
    """Profit sensor: value = open profit at the close (pips); CLOSE when
    SanSignals.close_on_profit_percentage_sig(curr, peak, …) says CLOSE."""

    kind = "profit_retention"
    cost = "O(1) per candle, ≈ 1 µs"

    def __init__(self, close_pips: float = COPP_CLOSE_PIPS, percentage: float = COPP_PERCENTAGE,
                 arm_factor: float = COPP_ARM_FACTOR, allowance_pips: float = 0.0) -> None:
        super().__init__()
        self.close_pips, self.percentage = float(close_pips), float(percentage)
        self.arm_factor, self.allowance_pips = float(arm_factor), float(allowance_pips)
        self.curr, self.peak = _NAN, -math.inf

    def _start(self) -> None:
        self.curr, self.peak = _NAN, -math.inf

    @property
    def armed(self) -> bool:
        thr = (1.0 - self.percentage) * (self.peak - self.allowance_pips)
        return thr > 0 and thr > self.arm_factor * self.close_pips

    def _track(self, ci: CandleInput) -> None:
        c = self._curr_pips(ci)
        if c == c:
            self.curr = c
            self.peak = max(self.peak, c)

    def _update(self, ci: CandleInput) -> SensorReading:
        self._track(ci)
        sig = SanSignals.close_on_profit_percentage_sig(
            self.curr, self.peak, self.close_pips, self.percentage,
            arm_factor=self.arm_factor, allowance_pips=self.allowance_pips)
        return SensorReading(self.curr, Verdict.CLOSE if sig == SIG.CLOSE else Verdict.HOLD)

    def observe(self, ci: CandleInput) -> None:
        """Missed candle: raise the peak only (the exit is judged live)."""
        self.bars += 1
        if self.reading.verdict == Verdict.HOLD:
            self._track(ci)

    def params(self) -> Dict[str, Any]:
        return {"close_pips": self.close_pips, "percentage": self.percentage,
                "arm_factor": self.arm_factor, "allowance_pips": self.allowance_pips}

    def _state(self) -> Dict[str, Any]:
        return {"curr": self.curr, "peak": self.peak if self.peak > -math.inf else None}

    def _load(self, s: Dict[str, Any]) -> None:
        self.curr = float(s.get("curr", _NAN))
        self.peak = -math.inf if s.get("peak") is None else float(s["peak"])


@register_sensor
class LossDeepeningSensor(Sensor):
    """Loss sensor: value = depth = loss / max(reference, arm); FAIL when
    SanSignals.close_on_loss_percentage_sig(curr, ref, pct, arm) says CLOSE."""

    kind = "loss_deepening"
    cost = "O(1) per candle, ≈ 2 µs"

    def __init__(self, percentage: float = COLP_PERCENTAGE, arm_pips: float = COLP_ARM_PIPS,
                 mode: str = "swing") -> None:
        super().__init__()
        self.percentage, self.arm_pips, self.mode = float(percentage), float(arm_pips), mode
        self.tracker = LossTracker(mode)
        self.ref = 0.0

    def _start(self) -> None:
        self.tracker = LossTracker(self.mode)
        self.ref = 0.0

    def _update(self, ci: CandleInput) -> SensorReading:
        c = self._curr_pips(ci)
        self.ref = self.tracker.update(c)
        sig = SanSignals.close_on_loss_percentage_sig(c, self.ref, self.percentage,
                                                      arm_pips=self.arm_pips)
        v = self.tracker.depth(self.arm_pips)
        return SensorReading(v, Verdict.FAIL if sig == SIG.CLOSE else Verdict.HOLD)

    def observe(self, ci: CandleInput) -> None:
        """Missed candle: track the loss only."""
        self.bars += 1
        if self.reading.verdict == Verdict.HOLD:
            self.ref = self.tracker.update(self._curr_pips(ci))

    def params(self) -> Dict[str, Any]:
        return {"percentage": self.percentage, "arm_pips": self.arm_pips, "mode": self.mode}

    def _state(self) -> Dict[str, Any]:
        t = self.tracker
        return {"loss": t.loss, "max_loss": t.max_loss, "ref_loss": t.ref_loss, "tbars": t.bars,
                "ref": self.ref}

    def _load(self, s: Dict[str, Any]) -> None:
        t = self.tracker = LossTracker(self.mode)
        t.loss, t.max_loss = float(s.get("loss", 0.0)), float(s.get("max_loss", 0.0))
        t.ref_loss, t.bars = float(s.get("ref_loss", 0.0)), int(s.get("tbars", 0))
        self.ref = float(s.get("ref", 0.0))


class _TrendSensor(Sensor):
    """Market-trend sensor (TASK 95): wraps a causal trend signal (oracle /
    zigzag, capp.signals), primes it at start() from ctx.history (closed bars
    before the trade) and feeds it every in-trade candle (close; ATR from the
    candle, else the entry ATR). PASS once the trend side equals the trade
    side; never FAILs by itself (a GuardWindow gives the FAIL: no agreement
    within n candles). value = +1 trend with the trade, −1 against, 0 none.
    Without history it starts blind and passes only after a pivot forms in
    the trade."""

    cost = "O(1) per candle (+ O(history) once at start)"

    def __init__(self, k: float = 2.0) -> None:
        super().__init__()
        self.k = float(k)
        self.sig = self._make()

    def _make(self):
        raise NotImplementedError

    def _start(self) -> None:
        self.sig = self._make()
        for c, a in self.ctx.history:
            self.sig.update(c, a)

    def _update(self, ci: CandleInput) -> SensorReading:
        ci = _with_ctx(ci, self.ctx)
        side = self.sig.update(ci.c / ci.pip, ci.atr_pips).side
        want = SIG.BUY if self.side > 0 else SIG.SELL
        if side == want:
            return SensorReading(1.0, Verdict.PASS)
        return SensorReading(0.0 if side == SIG.NOSIG else -1.0, Verdict.HOLD)

    def params(self) -> Dict[str, Any]:
        return {"k": self.k}

    def _state(self) -> Dict[str, Any]:
        return {k: (v.name if isinstance(v, SIG) else v) for k, v in self.sig.__dict__.items()}

    def _load(self, s: Dict[str, Any]) -> None:
        self.sig = self._make()
        for k, v in s.items():
            setattr(self.sig, k, SIG[v] if k == "side" else v)


@register_sensor
class ZigZagSensor(_TrendSensor):
    """Trend = ZigZagSig(k) side (causal zigzag, k × ATR; TASK 94 / 95)."""

    kind = "zigzag"

    def _make(self):
        return ZigZagSig(self.k)


@register_sensor
class OracleTrendSensor(_TrendSensor):
    """Trend = OracleTrendSig(k) side (forward oracle programme; TASK 93 / 95)."""

    kind = "oracle_trend"

    def _make(self):
        return OracleTrendSig(self.k)


class _Combo(Sensor):
    cost = "sum of the children"

    def __init__(self, *children: Sensor) -> None:
        super().__init__()
        if not children:
            raise ValueError(f"{self.kind} needs at least one sensor")
        self.children: List[Sensor] = list(children)

    def _start(self) -> None:
        for s in self.children:
            s.start(self.side, self.ctx)

    def params(self) -> Dict[str, Any]:
        return {"children": [s.to_dict() for s in self.children]}

    def _readings(self, ci: CandleInput) -> List[SensorReading]:
        return [s.update(ci) for s in self.children]


@register_sensor
class AnyOf(_Combo):
    """PASS when any child passes; FAIL when all children have failed.
    value = the highest child value."""

    kind = "any"

    def _update(self, ci: CandleInput) -> SensorReading:
        rs = self._readings(ci)
        v = max((r.value for r in rs if r.value == r.value), default=_NAN)
        if any(r.verdict == Verdict.PASS for r in rs):
            return SensorReading(v, Verdict.PASS)
        if all(r.verdict == Verdict.FAIL for r in rs):
            return SensorReading(v, Verdict.FAIL)
        return SensorReading(v, Verdict.HOLD)


@register_sensor
class AllOf(_Combo):
    """PASS when every child has passed; FAIL as soon as one fails.
    value = the lowest child value."""

    kind = "all"

    def _update(self, ci: CandleInput) -> SensorReading:
        rs = self._readings(ci)
        v = min((r.value for r in rs if r.value == r.value), default=_NAN)
        if any(r.verdict == Verdict.FAIL for r in rs):
            return SensorReading(v, Verdict.FAIL)
        if all(r.verdict == Verdict.PASS for r in rs):
            return SensorReading(v, Verdict.PASS)
        return SensorReading(v, Verdict.HOLD)


@register_sensor
class GuardWindow(Sensor):
    """A sensor on a window of n closed candles: its PASS / FAIL, or FAIL
    ("expired") when n candles pass without a PASS."""

    kind = "window"
    cost = "the sensor's"

    def __init__(self, sensor: Sensor, n: int) -> None:
        super().__init__()
        if int(n) < 1:
            raise ValueError("window n >= 1")
        self.sensor, self.n = sensor, int(n)
        self.expired = False

    def _start(self) -> None:
        self.sensor.start(self.side, self.ctx)
        self.expired = False

    def _update(self, ci: CandleInput) -> SensorReading:
        r = self.sensor.update(ci)
        if r.verdict != Verdict.HOLD:
            return r
        if self.bars >= self.n:
            self.expired = True
            return SensorReading(r.value, Verdict.FAIL)
        return r

    def params(self) -> Dict[str, Any]:
        return {"n": self.n, "sensor": self.sensor.to_dict()}

    def _state(self) -> Dict[str, Any]:
        return {"expired": self.expired}

    def _load(self, s: Dict[str, Any]) -> None:
        self.expired = bool(s.get("expired", False))


def sensor_from_dict(d: Dict[str, Any]) -> Sensor:
    """Rebuild a sensor (and its children) saved with to_dict()."""
    kind, p = d["kind"], dict(d.get("params", {}))
    if kind in ("any", "all"):
        s: Sensor = SENSORS[kind]["cls"](*[sensor_from_dict(c) for c in p["children"]])
    elif kind == "window":
        s = GuardWindow(sensor_from_dict(p["sensor"]), p["n"])
    else:
        s = SENSORS[kind]["cls"](**p)
    s.side, s.bars = int(d.get("side", 0)), int(d.get("bars", 0))
    if d.get("ctx"):
        s.ctx = EntryContext(**d["ctx"])
    s.reading = SensorReading(float(d.get("value", _NAN)), Verdict(d.get("verdict", "HOLD")))
    s._load(d.get("state", {}))
    return s
