"""
Market firewall — an outer shell that decides whether NEW trades may be
opened at all (TASKS.txt TASK 30, docs/design_v1.txt V1-T55; not MQ4).

Order: SPREAD → REGIME → VOLUME (volume stage: V1-T56). Output: SIG.TRADE or SIG.NOTRADE
plus a reason. Evaluated once per closed bar per symbol, after
CStrategies.evaluate and before ProfitTrail / OrderExecutor. The inner
signals stay pure: spread and regime are not passed to every function.

User decisions (2026-12-01):
  - The firewall never closes a trade. NOTRADE only drops an entry
    (flat book + BUY / SELL → NOSIG); CLOSE, NOSIG, same-side and an
    opposite signal while in a position pass unchanged (the executor still
    closes on the opposite signal). No execution-policy change.
  - Maximally permissive and direction-blind: no direction alignment with
    the regime. Regime SIDEWAYS / CLOSE → NOTRADE, everything else open.
  - Switchable off, so only the inner signal decides.
  - Regime warm-up (NOSIG) → NOTRADE (assumption, not yet confirmed).

Rules:
  off             → TRADE ("off"); the would-be decision of spread+regime is
                    still computed (``would``) for logging / paper books
  spread stage    spread_pips > max(FW_SPREAD_FLOOR_PIPS, FW_SPREAD_ATR ×
                  ATR_pips) → NOTRADE "spread_wide"; spread unknown → TRADE
                  "spread_unknown"; else TRADE "spread_ok"
  regime stage    FIREWALL_POLICIES[policy](t_sig.regime): TRADE / BUY /
                  SELL → open; SIDEWAYS / CLOSE → NOTRADE (the policy's
                  reason, e.g. "dead", "whipsaw"); NOSIG → NOTRADE
                  "regime_warmup". Persistence: TRADE only after
                  ``open_bars`` consecutive open bars (default 1 = at once;
                  NOTRADE "regime_opening k/n" before that).
  volume stage    (V1-T56) FW_VOLUME_POLICIES[volume_policy]: activity lens
                  quiet for this time of day → NOTRADE "quiet"; activity
                  warm-up (TodRVOL not ready) → TRADE "volume_unknown"
                  (permissive, like spread_unknown); else TRADE
                  "volume_open"
  modes           "off" or any "+"-joined subset of spread / regime /
                  volume, normalised to that order (e.g. regime+volume)
  result          TRADE only if every enabled stage says TRADE; the first
                  NOTRADE stage's reason is reported. TRADE reasons of the
                  enabled stages are joined with "+".

Units: spread, ATR and the limit are all in pips (user rule, 2026-12-01).
State: only the per-symbol open-bar count for ``open_bars``. A reseed
restarts the count (worst case one delayed entry). Call ``decide`` exactly
once per closed bar per symbol.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

from csys.ctypes import IndData, SIG, T_SIG

from capp.signals.regime import (DEFAULT_FIREWALL_POLICY, DEFAULT_FW_VOLUME_POLICY,
                                 FIREWALL_POLICIES, FW_VOLUME_POLICIES)
from capp.signals.stats import mql_at, resolve_pip

FW_SPREAD_FLOOR_PIPS = 0.5      # spread limit floor (pips)
FW_SPREAD_ATR = 0.25            # spread limit as a share of ATR (pips)
FW_OPEN_BARS = 1                # consecutive regime-open bars before TRADE

STAGES = ("spread", "regime", "volume")
MODES = ("off", "spread", "regime", "volume", "spread+regime", "spread+volume",
         "regime+volume", "spread+regime+volume")


def normalize_mode(mode: str) -> str:
    """'off' or a '+'-joined subset of STAGES in canonical order;
    ValueError otherwise (e.g. 'volume+spread' → 'spread+volume')."""
    m = (mode or "off").strip().lower()
    if m == "off":
        return m
    parts = {p.strip() for p in m.split("+") if p.strip()}
    if not parts or not parts <= set(STAGES):
        raise ValueError(f"firewall mode must be off or a '+'-joined subset of {STAGES}, got {mode!r}")
    return "+".join(x for x in STAGES if x in parts)
_NAN = float("nan")


def spread_pips_of(quote, pip: float) -> float:
    """(ask − bid) / pip from a cached (bid, ask); NaN when unknown."""
    try:
        bid, ask = float(quote[0]), float(quote[1])
    except (TypeError, ValueError, IndexError):
        return _NAN
    if bid <= 0 or ask <= 0 or ask < bid or pip <= 0:
        return _NAN
    return (ask - bid) / pip


def atr_pips_of(ind: IndData, shift: int = 1) -> float:
    """ATR of the closed bar (shift 1) in pips; NaN when unavailable."""
    try:
        pip = resolve_pip(getattr(ind, "pip_size", 0.0), getattr(ind, "point", 0.0))
        return float(mql_at(ind.atr, shift)) / pip
    except (IndexError, TypeError, ValueError, ZeroDivisionError):
        return _NAN


@dataclass
class FirewallDecision:
    """One bar's firewall answer plus what it was based on (for logging)."""

    sig: SIG = SIG.TRADE              # SIG.TRADE | SIG.NOTRADE (what is applied)
    reason: str = "off"
    would: SIG = SIG.TRADE            # spread+regime answer even when mode is off
    would_reason: str = ""
    spread_pips: float = _NAN
    limit_pips: float = _NAN
    regime: SIG = SIG.NOSIG           # firewall policy verdict (TRADE = open)
    regime_reason: str = ""
    volume: SIG = SIG.NOSIG           # volume policy verdict (TRADE = open, V1-T56)
    volume_reason: str = ""
    policy: str = ""
    mode: str = "off"

    def __iter__(self):               # sig, reason = firewall.decide(...)
        yield self.sig
        yield self.reason

    def short(self) -> str:
        return f"{self.sig.name}:{self.reason}"


class MarketFirewall:
    """SPREAD → REGIME firewall (V1-T55). See the module docstring."""

    def __init__(
        self,
        mode: str = "off",
        policy: str = DEFAULT_FIREWALL_POLICY,
        *,
        volume_policy: str = DEFAULT_FW_VOLUME_POLICY,
        spread_floor_pips: float = FW_SPREAD_FLOOR_PIPS,
        spread_atr: float = FW_SPREAD_ATR,
        open_bars: int = FW_OPEN_BARS,
    ) -> None:
        mode = normalize_mode(mode)
        if volume_policy not in FW_VOLUME_POLICIES:
            raise ValueError(f"firewall volume policy must be one of {tuple(FW_VOLUME_POLICIES)}, "
                             f"got {volume_policy!r}")
        self.volume_policy = volume_policy
        if policy not in FIREWALL_POLICIES:
            raise ValueError(f"firewall policy must be one of {tuple(FIREWALL_POLICIES)}, got {policy!r}")
        self.mode = mode
        self.policy = policy
        self.spread_floor_pips = float(spread_floor_pips)
        self.spread_atr = float(spread_atr)
        self.open_bars = max(1, int(open_bars))
        self._open_count: Dict[int, int] = {}
        self.last: Dict[int, FirewallDecision] = {}

    @property
    def enabled(self) -> bool:
        return self.mode != "off"

    @property
    def stages(self) -> tuple:
        return STAGES if self.mode == "off" else tuple(self.mode.split("+"))

    def reset(self, symbol_id: Optional[int] = None) -> None:
        if symbol_id is None:
            self._open_count.clear()
        else:
            self._open_count.pop(symbol_id, None)

    # ------------------------------------------------------------ stages
    def spread_limit(self, atr_pips: float) -> float:
        lim = self.spread_floor_pips
        if atr_pips == atr_pips and atr_pips > 0:
            lim = max(lim, self.spread_atr * atr_pips)
        return lim

    def spread_stage(self, spread_pips: Optional[float], atr_pips: float):
        lim = self.spread_limit(atr_pips)
        sp = _NAN if spread_pips is None else float(spread_pips)
        if sp != sp:
            return SIG.TRADE, "spread_unknown", sp, lim
        if sp > lim:
            return SIG.NOTRADE, "spread_wide", sp, lim
        return SIG.TRADE, "spread_ok", sp, lim

    def regime_stage(self, t_sig: Optional[T_SIG], symbol_id: int):
        mr = getattr(t_sig, "regime", None) if t_sig is not None else None
        if mr is None or not mr.views:
            verdict, why = SIG.NOSIG, "warmup"
        else:
            verdict, why = FIREWALL_POLICIES[self.policy](mr)
        if verdict in (SIG.TRADE, SIG.BUY, SIG.SELL):
            n = self._open_count.get(symbol_id, 0) + 1
            self._open_count[symbol_id] = n
            if n < self.open_bars:
                return SIG.NOTRADE, f"regime_opening {n}/{self.open_bars}", verdict, why
            return SIG.TRADE, "regime_open", verdict, why
        self._open_count[symbol_id] = 0
        if verdict == SIG.NOSIG:
            return SIG.NOTRADE, "regime_warmup", verdict, why
        return SIG.NOTRADE, why or verdict.name.lower(), verdict, why   # SIDEWAYS / CLOSE

    def volume_stage(self, t_sig: Optional[T_SIG]):
        mr = getattr(t_sig, "regime", None) if t_sig is not None else None
        if mr is None or not mr.views:
            verdict, why = SIG.NOSIG, "warmup"
        else:
            verdict, why = FW_VOLUME_POLICIES[self.volume_policy](mr)
        if verdict in (SIG.SIDEWAYS, SIG.CLOSE):
            return SIG.NOTRADE, why or "quiet", verdict, why
        if verdict == SIG.NOSIG:
            return SIG.TRADE, "volume_unknown", verdict, why
        return SIG.TRADE, "volume_open", verdict, why

    # ------------------------------------------------------------ API
    def decide(
        self,
        t_sig: Optional[T_SIG],
        spread_pips: Optional[float],
        atr_pips: float,
        symbol_id: int = 0,
    ) -> FirewallDecision:
        """TRADE / NOTRADE for one closed bar (pure apart from the
        open-bar count). Unpacks as ``sig, reason``."""
        d = FirewallDecision(mode=self.mode, policy=f"{self.policy}@v1")
        results = []
        s_sig, s_why, d.spread_pips, d.limit_pips = self.spread_stage(spread_pips, atr_pips)
        r_sig, r_why, d.regime, d.regime_reason = self.regime_stage(t_sig, symbol_id)
        v_sig, v_why, d.volume, d.volume_reason = self.volume_stage(t_sig)
        by_stage = {"spread": (s_sig, s_why), "regime": (r_sig, r_why), "volume": (v_sig, v_why)}
        for stage in self.stages:
            results.append(by_stage[stage])
        blocked = [w for s, w in results if s == SIG.NOTRADE]
        d.would = SIG.NOTRADE if blocked else SIG.TRADE
        d.would_reason = blocked[0] if blocked else "+".join(w for _, w in results)
        if self.enabled:
            d.sig, d.reason = d.would, d.would_reason
        else:
            d.sig, d.reason = SIG.TRADE, "off"
        self.last[symbol_id] = d
        return d

    @staticmethod
    def apply(sig: SIG, decision, position_side: Optional[SIG]) -> SIG:
        """NOTRADE drops only a flat-book BUY / SELL (→ NOSIG); everything
        else passes unchanged. The firewall never closes a position."""
        fw = decision.sig if isinstance(decision, FirewallDecision) else decision[0]
        flat = position_side not in (SIG.BUY, SIG.SELL)
        if fw == SIG.NOTRADE and flat and sig in (SIG.BUY, SIG.SELL):
            return SIG.NOSIG
        return sig

    @staticmethod
    def line(d: FirewallDecision) -> str:
        """Compact log text: decision, reason, spread, limit, regime verdict."""
        sp = f"{d.spread_pips:.2f}p" if d.spread_pips == d.spread_pips else "?"
        reg = "OPEN" if d.regime == SIG.TRADE else d.regime.name
        vol = "OPEN" if d.volume == SIG.TRADE else d.volume.name
        txt = (f"{d.sig.name} reason={d.reason} spread={sp} limit={d.limit_pips:.2f}p "
               f"regime={reg}:{d.regime_reason} volume={vol}:{d.volume_reason} "
               f"({d.policy}, mode={d.mode})")
        if d.mode == "off":
            txt += f" would={d.would.name}:{d.would_reason}"
        return txt

    @staticmethod
    def fields(d: Optional[FirewallDecision]) -> Dict[str, object]:
        """CSV columns (regime / ML CSV)."""
        if d is None:
            return {}
        return {
            "fw_mode": d.mode, "fw_decision": d.sig.name, "fw_reason": d.reason,
            "fw_would": d.would.name, "fw_would_reason": d.would_reason,
            "fw_regime": "OPEN" if d.regime == SIG.TRADE else d.regime.name,
            "fw_regime_reason": d.regime_reason, "fw_policy": d.policy,
            "fw_volume": "OPEN" if d.volume == SIG.TRADE else d.volume.name,
            "fw_volume_reason": d.volume_reason,
            "spread_pips": d.spread_pips, "spread_limit_pips": d.limit_pips,
        }
