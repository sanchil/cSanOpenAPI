"""
InflectionTurn signal ``InflectionTurnSig`` (TASK 119 / V1-T136; not MQ4).

Stay on the side of the current leg: when the InflectionTurn metric
(capp.physics.inflection, V1-T135; it reads the BreathSwing metric, V1-T134)
says a price turn has just happened, the new leg's side is ``turn_side``:
  - a position on the other side → CLOSE (the executor's opposite-signal rule)
  - flat → BUY / SELL on ``turn_side``
  - ``reenter=True``: after a CLOSE by this signal, open ``turn_side`` on the
    next bar even if the trigger has gone (always in the market).
No guard window, no profit exit (user, TASK 119: "a signal first without any
guard window"). An optional hard ATR close (``atr_stop`` × entry ATR, a loss
close) is for replay only; the live no-SL policy stands.

Thresholds (decoupled, V1-T136 follow-up): an entry needs p >= ``p_min``;
closing a held trade on an opposite turn needs only p >= ``p_exit`` (default
= p_min). p = p_recent (P(a zz4 turn in the last 3 bars)), or p_next5 with
``use="next5"``. A high entry bar with a lower exit bar keeps the entries
selective without holding through the turns the entry bar would miss.
Market-bound state is only the pending re-entry; position state belongs to the
caller (``position_side``, ``entry_price``, ``entry_atr``).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Sequence

from csys.ctypes import SIG
from capp.physics.inflection import InflectionTurnReading, inflection_turn


@dataclass(frozen=True)
class InflectionSigReading:
    sig: SIG                       # BUY / SELL / CLOSE / NOSIG
    reason: str
    turn: Optional[InflectionTurnReading]


class InflectionTurnSig:
    def __init__(self, p_min: float = 0.20, use: str = "recent", reenter: bool = False,
                 atr_stop: float = 0.0, n: int = 250, p_exit: Optional[float] = None) -> None:
        if use not in ("recent", "next5"):
            raise ValueError("use must be 'recent' or 'next5'")
        self.p_min, self.use, self.reenter, self.atr_stop, self.n = float(p_min), use, bool(reenter), float(atr_stop), int(n)
        self.p_exit = float(p_min if p_exit is None else p_exit)
        self.reset()

    def reset(self) -> None:
        self._pending: SIG = SIG.NOSIG

    def update(self, close: Sequence[float], sd_close: Sequence[float], sd_open: Sequence[float],
               atr: Sequence[float], stoch_k: Sequence[float], rsi: Sequence[float], adx: Sequence[float],
               di_plus: Sequence[float], di_minus: Sequence[float],
               position_side: SIG = SIG.NOSIG, entry_price: float = float("nan"),
               entry_atr: float = float("nan")) -> InflectionSigReading:
        """Feed the closed-bar series (pips, oldest → newest); returns the action for the next bar."""
        r = inflection_turn(close, sd_close, sd_open, atr, stoch_k, rsi, adx, di_plus, di_minus, n=self.n, model="v1")  # V1-T136 thresholds were set on v1
        p = r.p_recent if self.use == "recent" else r.p_next5
        ok = r.leg_dir != 0 and p == p
        fire = ok and p >= self.p_min                # entry bar
        fire_exit = ok and p >= self.p_exit          # exit bar (opposite turn)
        side = SIG.BUY if r.turn_side > 0 else SIG.SELL
        held = position_side in (SIG.BUY, SIG.SELL)
        if held and self.atr_stop > 0 and entry_price == entry_price and entry_atr == entry_atr and entry_atr > 0:
            d = 1.0 if position_side == SIG.BUY else -1.0
            if d * (float(close[-1]) - entry_price) <= -self.atr_stop * entry_atr:
                self._pending = SIG.NOSIG
                return InflectionSigReading(SIG.CLOSE, f"atr_stop {self.atr_stop:g}", r)
        if held:
            if fire_exit and side != position_side:
                self._pending = side if self.reenter else SIG.NOSIG
                return InflectionSigReading(SIG.CLOSE, f"turn {side.name} p={p:.2f}", r)
            return InflectionSigReading(SIG.NOSIG, "hold", r)
        if fire:
            self._pending = SIG.NOSIG
            return InflectionSigReading(side, f"turn {side.name} p={p:.2f}", r)
        if self._pending in (SIG.BUY, SIG.SELL):
            s, self._pending = self._pending, SIG.NOSIG
            return InflectionSigReading(s, "reenter", r)
        return InflectionSigReading(SIG.NOSIG, "wait", r)


inflection_turn_sig = InflectionTurnSig
inflectionTurnSIG = InflectionTurnSig
