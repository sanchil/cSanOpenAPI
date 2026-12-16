"""
ChaikinSig (TASK 125 / V1-T146; not MQ4). L3 signal, one per symbol.

Inputs per closed bar: the oscillator score and the CMF score
(capp/physics/chaikin_metrics.py), both in [−1, 1] (sign = side, |value| =
strength).

Rule (user algo, TASK 125):
  agree   both scores have the same sign and |osc| >= osc_min and
          |cmf| >= cmf_min  → side = that sign
  flat    agree → BUY / SELL; else NOTRADE
  held    agree against the position → CLOSE (the executor's opposite rule;
          no reversal in the same bar); else NOSIG (hold)
  ``close_on_disagree=True`` also closes a held trade when the scores no
  longer agree with it (a faster exit; off by default).
Stateless apart from the thresholds: market-bound, nothing to persist.
Evaluation: docs/design_v1.txt V1-T146.
"""

from __future__ import annotations

from dataclasses import dataclass

from csys.ctypes import SIG


@dataclass(frozen=True)
class ChaikinSigReading:
    sig: SIG
    side: int          # +1 / −1 when the scores agree above the thresholds, else 0
    osc: float
    cmf: float
    reason: str


class ChaikinSig:
    def __init__(self, osc_min: float = 0.5, cmf_min: float = 0.5, close_on_disagree: bool = False) -> None:
        self.osc_min, self.cmf_min, self.close_on_disagree = float(osc_min), float(cmf_min), bool(close_on_disagree)

    def side(self, osc: float, cmf: float) -> int:
        if not (osc == osc and cmf == cmf):
            return 0
        if abs(osc) < self.osc_min or abs(cmf) < self.cmf_min:
            return 0
        if osc > 0 and cmf > 0:
            return 1
        if osc < 0 and cmf < 0:
            return -1
        return 0

    def update(self, osc: float, cmf: float, position_side: SIG = SIG.NOSIG) -> ChaikinSigReading:
        s = self.side(osc, cmf)
        tag = f"osc={osc:+.2f} cmf={cmf:+.2f}"
        if position_side in (SIG.BUY, SIG.SELL):
            held = 1 if position_side == SIG.BUY else -1
            if s == -held:
                return ChaikinSigReading(SIG.CLOSE, s, osc, cmf, f"against {tag}")
            if self.close_on_disagree and s != held:
                return ChaikinSigReading(SIG.CLOSE, s, osc, cmf, f"no agreement {tag}")
            return ChaikinSigReading(SIG.NOSIG, s, osc, cmf, f"hold {tag}")
        if s:
            return ChaikinSigReading(SIG.BUY if s > 0 else SIG.SELL, s, osc, cmf, f"agree {tag}")
        return ChaikinSigReading(SIG.NOTRADE, 0, osc, cmf, f"no agreement {tag}")


chaikinSIG = ChaikinSig
