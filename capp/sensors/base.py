"""Sensor contract (TASK 61, V1-T73).

Life cycle: start(side, ctx) at the first in-trade candle, then update(ci)
once per closed in-trade candle (CandleInput, oldest → newest). update
returns a SensorReading: value (sensor-specific, e.g. a posterior or a
touch ratio) and a verdict:
  HOLD   no decision yet
  PASS   the trade has shown enough life; the sensor's job is done
  FAIL   the sensor gives up on the trade (loss side; the caller closes)
  CLOSE  take the profit now (profit side; the caller closes) — TASK 62
A sensor that has decided keeps that verdict. observe(ci) feeds a candle
the strategy did not act on (missed bars after a reconnect): by default the
same as update(); profit / loss sensors only track their levels there. to_dict() /
sensor_from_dict() persist the state (e.g. strategy_state.json).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Callable, Dict, Sequence, Tuple

from capp.physics.candle_prob import CandleInput

_NAN = float("nan")


class Verdict(str, Enum):
    HOLD = "HOLD"
    PASS = "PASS"
    FAIL = "FAIL"
    CLOSE = "CLOSE"


@dataclass(frozen=True)
class SensorReading:
    value: float = _NAN
    verdict: Verdict = Verdict.HOLD


@dataclass
class EntryContext:
    """What a sensor may know at its start (pips unless noted)."""

    entry: float                  # fill price
    pip: float
    atr_pips: float = _NAN        # ATR of the first in-trade candle
    v_ref: float = _NAN           # mean tick volume before it
    # closed bars before the first in-trade candle, oldest → newest, as
    # (close pips, ATR pips): primes market-trend sensors (TASK 95). Not
    # persisted (to_dict drops it; the sensors save their primed state).
    history: Sequence[Tuple[float, float]] = field(default_factory=tuple)


class Sensor(ABC):
    kind: str = "sensor"
    cost: str = "O(1) per candle"

    def __init__(self) -> None:
        self.side = 0
        self.ctx: EntryContext | None = None
        self.bars = 0
        self.reading = SensorReading()

    def start(self, side: int, ctx: EntryContext) -> None:
        self.side, self.ctx, self.bars = (1 if side > 0 else -1), ctx, 0
        self.reading = SensorReading()
        self._start()

    def _start(self) -> None:
        """Sensor-specific reset."""

    def update(self, ci: CandleInput) -> SensorReading:
        if self.ctx is None:
            raise RuntimeError(f"{self.kind}: call start() first")
        self.bars += 1
        if self.reading.verdict != Verdict.HOLD:
            return self.reading
        self.reading = self._update(ci)
        return self.reading

    @abstractmethod
    def _update(self, ci: CandleInput) -> SensorReading:
        ...

    def observe(self, ci: CandleInput) -> None:
        """A candle seen late (no decision taken on it). Default: update()."""
        self.update(ci)

    def _curr_pips(self, ci: CandleInput) -> float:
        """Open profit at the candle's close, pips (side-signed)."""
        return self.side * (ci.c - self.ctx.entry) / self.ctx.pip

    @property
    def verdict(self) -> Verdict:
        return self.reading.verdict

    # persistence ------------------------------------------------------------
    def to_dict(self) -> Dict[str, Any]:
        d = {"kind": self.kind, "side": self.side, "bars": self.bars,
             "value": self.reading.value, "verdict": self.reading.verdict.value,
             "params": self.params(), "state": self._state()}
        if self.ctx is not None:
            d["ctx"] = {k: v for k, v in self.ctx.__dict__.items() if k != "history"}
        return d

    def params(self) -> Dict[str, Any]:
        return {}

    def _state(self) -> Dict[str, Any]:
        return {}

    def _load(self, state: Dict[str, Any]) -> None:
        pass


SENSORS: Dict[str, Dict[str, Any]] = {}   # kind → {"cls", "cost", "description"}


def register_sensor(cls: Callable, *, description: str = "") -> Callable:
    """Class decorator: list a sensor kind (and its cost) in SENSORS."""
    SENSORS[cls.kind] = {"cls": cls, "cost": cls.cost, "description": description}
    return cls
