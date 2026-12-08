"""
Strategy profiles (V1-T57, docs/design_v1.txt; user design 2026-12-02).

A profile is a named bundle of everything that makes one tradable strategy:
the Strategy_N it runs, its signal mode, entry gate, exit rule
(``close_when``), market firewall (stages and policies) and profit trail.
"Instead of multiple switches we simply call a strategy which has a
combination of firewall switches loaded." The firewall and the exit rule are
owned by the strategy layer (CStrategies.from_profile), so the orchestrator
(CTraderApp) only selects a profile.

PROFILES is the single registry for live (main.py --profile) and replay
(tools/replay.py --profiles). DEFAULT_PROFILE is "s10_guard" since
2026-12-07 (tag v0.2-s10-guard; the live bot had run it via --profile since
2026-12-03). Before that it was "s8_candle", the live behaviour before V1-T57
(firewall off, CLOSE always).

close_when (a Strategy CLOSE while a position is open; entries and opposite
signals are unaffected, exits stay signal-driven):
  always    act on every CLOSE
  never     ignore CLOSE; exit on an opposite signal only ("opp")
  sloping   act on CLOSE only while |ima<close_slope_ma> slope| >
            close_slope_min pips per bar (over close_slope_span bars):
            counter-candle CLOSEs in a sideways market are held through
  firewall  act on CLOSE only when the profile's firewall says NOTRADE
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Dict, Optional, Tuple

from capp.signals.regime import (DEFAULT_FIREWALL_POLICY, DEFAULT_FW_VOLUME_POLICY,
                                 FIREWALL_POLICIES, FW_VOLUME_POLICIES)

from .firewall import normalize_mode

CLOSE_WHEN = ("always", "never", "sloping", "firewall")
PT_MODES = ("candle", "swing", "structure", "peaks")
SLOPE_MAS = (5, 14, 20, 30, 60, 120, 240, 500)
S8_MIN_SCORE = 0.6                 # = strategies.S8_MIN_SCORE (V1-T47)


@dataclass(frozen=True)
class StrategyProfile:
    name: str
    description: str = ""
    strategy: int = 8
    pt_mode: str = "candle"
    s8_min_score: float = S8_MIN_SCORE
    regime_gate: str = "off"                    # V1-T54 direction gate (kept for replay)
    close_when: str = "always"
    close_slope_ma: int = 30
    close_slope_min: float = 0.10               # pips per bar
    close_slope_span: int = 5                   # bars
    firewall: str = "off"                       # off | '+' subset of spread / regime / volume
    firewall_policy: str = DEFAULT_FIREWALL_POLICY
    firewall_volume_policy: str = DEFAULT_FW_VOLUME_POLICY
    profit_trail: bool = False
    trail_atr: Tuple[float, float] = field(default=(3.0, 2.0))   # (activate, giveback) ATRs
    # Strategy_10 (V1-T61, TASK 36): guard phase length and retention signal (pips)
    s10_guard_pips: float = 5.0
    s10_close_pips: float = 2.2
    s10_percentage: float = 0.05
    # Strategy_10 touch guard (TASK 56 / 57): loss sensor k × ATR pips within
    # N closed candles, else CLOSE. k = 0 → off
    s10_touch_k: float = 0.0
    s10_touch_n: int = 20
    # touch-bayes pass (TASK 59, V1-T72): touch OR candle-body posterior >= hi;
    # 0 = off
    s10_touch_bayes_hi: float = 0.0
    s10_touch_bayes_kappa: float = 0.5
    s10_touch_bayes_method: str = "heuristic"     # capp.physics.candle_prob method (V1-T73)
    # logit pass in the touch window (TASK 63, V1-T75): 0 = off, -1 = auto min(1, 30 / TF min)
    s10_touch_logit_w: float = 0.0
    # loss-deepening sensor (TASK 52 / 62, V1-T74): pct 0 = off; arm pips; swing | step
    s10_loss_pct: float = 0.0
    s10_loss_arm: float = 10.0
    s10_loss_mode: str = "swing"
    # entry MA gate (TASK 39 follow-up): (fast, mid) IMA periods; flat entries
    # need fast > mid for BUY, fast < mid for SELL. None = off
    entry_ma_gate: Optional[Tuple[int, int]] = None

    def __post_init__(self) -> None:
        if not 1 <= int(self.strategy) <= 10:
            raise ValueError(f"profile {self.name}: strategy must be 1..10")
        if self.s10_guard_pips < 0 or self.s10_close_pips < 0 or not 0 <= self.s10_percentage < 1:
            raise ValueError(f"profile {self.name}: s10_guard_pips, s10_close_pips >= 0, "
                             "s10_percentage in [0, 1)")
        if self.s10_touch_k < 0 or int(self.s10_touch_n) < 1:
            raise ValueError(f"profile {self.name}: s10_touch_k >= 0, s10_touch_n >= 1")
        if not (0 <= self.s10_touch_bayes_hi < 1 and 0 <= self.s10_touch_bayes_kappa <= 1):
            raise ValueError(f"profile {self.name}: s10_touch_bayes_hi in [0, 1), kappa in [0, 1]")
        from capp.physics.candle_prob import CANDLE_PROBS
        if self.s10_touch_bayes_method not in CANDLE_PROBS:
            raise ValueError(f"profile {self.name}: s10_touch_bayes_method must be one of "
                             f"{sorted(CANDLE_PROBS)}")
        if self.s10_loss_pct < 0 or self.s10_loss_arm < 0 or self.s10_loss_mode not in ("swing", "step"):
            raise ValueError(f"profile {self.name}: s10_loss_pct, s10_loss_arm >= 0, mode swing | step")
        if not (self.s10_touch_logit_w == -1.0 or self.s10_touch_logit_w >= 0):
            raise ValueError(f"profile {self.name}: s10_touch_logit_w >= 0, or -1 (auto)")
        if self.s10_touch_logit_w != 0 and self.s10_touch_k <= 0:
            raise ValueError(f"profile {self.name}: s10_touch_logit_w needs the touch guard (s10_touch_k > 0)")
        if self.s10_touch_bayes_hi > 0 and self.s10_touch_k <= 0:
            raise ValueError(f"profile {self.name}: s10_touch_bayes_hi needs the touch guard (s10_touch_k > 0)")
        if self.entry_ma_gate is not None:
            g = tuple(int(x) for x in self.entry_ma_gate)
            if len(g) != 2 or g[0] not in SLOPE_MAS or g[1] not in SLOPE_MAS or g[0] >= g[1]:
                raise ValueError(f"profile {self.name}: entry_ma_gate must be (fast, mid) "
                                 f"from {SLOPE_MAS} with fast < mid")
            object.__setattr__(self, "entry_ma_gate", g)
        if self.pt_mode not in PT_MODES:
            raise ValueError(f"profile {self.name}: pt_mode must be one of {PT_MODES}")
        if self.close_when not in CLOSE_WHEN:
            raise ValueError(f"profile {self.name}: close_when must be one of {CLOSE_WHEN}")
        if int(self.close_slope_ma) not in SLOPE_MAS:
            raise ValueError(f"profile {self.name}: close_slope_ma must be one of {SLOPE_MAS}")
        if self.close_slope_span < 1 or self.close_slope_min < 0:
            raise ValueError(f"profile {self.name}: close_slope_span >= 1, close_slope_min >= 0")
        object.__setattr__(self, "firewall", normalize_mode(self.firewall))
        if self.firewall_policy not in FIREWALL_POLICIES:
            raise ValueError(f"profile {self.name}: unknown firewall_policy {self.firewall_policy!r}")
        if self.firewall_volume_policy not in FW_VOLUME_POLICIES:
            raise ValueError(f"profile {self.name}: unknown firewall_volume_policy "
                             f"{self.firewall_volume_policy!r}")
        if self.close_when == "firewall" and self.firewall == "off":
            raise ValueError(f"profile {self.name}: close_when='firewall' needs a firewall")

    @property
    def s8_candle_close(self) -> bool:
        return self.close_when != "never"

    def summary(self) -> str:
        parts = [f"Strategy_{self.strategy}"]
        if self.strategy in (8, 10):
            parts.append(f"pt_mode={self.pt_mode}")
            if self.pt_mode == "candle":
                parts.append(f"min_score={self.s8_min_score:g}")
        if self.strategy == 10:
            parts.append(f"guard={self.s10_guard_pips:g}p retain={1 - self.s10_percentage:.0%}"
                         f"(arm {self.s10_close_pips:g}p)")
            if self.s10_touch_k > 0:
                parts.append(f"touch={self.s10_touch_k:g}ATR/{self.s10_touch_n}bars")
                if self.s10_touch_bayes_hi > 0:
                    parts.append(f"|bayes>={self.s10_touch_bayes_hi:g}(κ{self.s10_touch_bayes_kappa:g})")
                if self.s10_touch_logit_w:
                    w = "min(1,30/TF)" if self.s10_touch_logit_w == -1.0 else f"{self.s10_touch_logit_w:g}"
                    parts.append(f"|logit>=0.7(w {w})")
            if self.s10_loss_pct > 0:
                parts.append(f"loss={self.s10_loss_mode}{self.s10_loss_pct:.0%}(arm {self.s10_loss_arm:g}p)")
        if self.entry_ma_gate:
            parts.append(f"entry=ima{self.entry_ma_gate[0]}>ima{self.entry_ma_gate[1]}")
        close = self.close_when
        if close == "sloping":
            close += f"(ima{self.close_slope_ma} > {self.close_slope_min:g}p/bar over {self.close_slope_span})"
        parts.append(f"close={close}")
        fw = self.firewall
        if fw != "off":
            fw += f"({self.firewall_policy}" + (f", {self.firewall_volume_policy}" if "volume" in fw else "") + ")"
        parts.append(f"firewall={fw}")
        if self.regime_gate != "off":
            parts.append(f"regime_gate={self.regime_gate}")
        parts.append("trail=" + (f"{self.trail_atr[0]:g}/{self.trail_atr[1]:g}" if self.profit_trail else "off"))
        return " ".join(parts)


def with_overrides(profile: StrategyProfile, **kw) -> StrategyProfile:
    """Copy with the non-None keyword overrides applied (validated)."""
    kw = {k: v for k, v in kw.items() if v is not None}
    return replace(profile, **kw) if kw else profile


_FW = "spread+regime"
_FWV = "spread+regime+volume"


def _p(name: str, description: str, **kw) -> StrategyProfile:
    return StrategyProfile(name=name, description=description, **kw)


_ALL = [
    # --- S8 candle (peak_trough_sig_v2) ---
    _p("s8_candle", "former default (until 2026-12-07): candle vote, entry gate 0.6, CLOSE always, no firewall"),
    _p("s8_candle_raw", "no entry gate (V1-T46)", s8_min_score=0.0),
    _p("s8_candle_opp", "exit on opposite signal only", close_when="never"),
    _p("s8_candle_opp_raw", "opp, no entry gate", close_when="never", s8_min_score=0.0),
    _p("s8_candle_opp_trail", "opp + ProfitTrail 3/2 ATR", close_when="never", profit_trail=True),
    _p("s8_candle_opp_trail63", "opp + ProfitTrail 6/3 ATR", close_when="never", profit_trail=True,
       trail_atr=(6.0, 3.0)),
    _p("s8_candle_sloping", "CLOSE only while |ima30 slope| > 0.1 pips/bar (hold in sideways)",
       close_when="sloping"),
    _p("s8_candle_fwclose", "firewall dead|whipsaw on entries; CLOSE only on firewall NOTRADE",
       firewall=_FW, close_when="firewall"),
    _p("s8_candle_fwclose_vol", "firewall dead|whipsaw + quiet; CLOSE only on firewall NOTRADE",
       firewall=_FWV, close_when="firewall"),
    # --- V1-T54 regime direction gates (replay reference) ---
    _p("s8_candle_rg_consensus", "V1-T54 consensus entry gate", regime_gate="consensus"),
    _p("s8_candle_rg_structure", "V1-T54 structure entry gate", regime_gate="lens:structure"),
    _p("s8_candle_rg_struct_eff", "V1-T54 structure + efficiency entry gate",
       regime_gate="lens:structure+lens:efficiency"),
    _p("s8_candle_opp_rg_consensus", "opp + V1-T54 consensus entry gate", close_when="never",
       regime_gate="consensus"),
    # --- firewall on entries (V1-T55 / V1-T56) ---
    _p("s8_candle_fw_regime", "firewall: dead or whipsaw → no entry", firewall=_FW),
    _p("s8_candle_fw_whipsaw", "firewall: whipsaw → no entry", firewall=_FW, firewall_policy="fw_whipsaw"),
    _p("s8_candle_fw_dead", "firewall: dead → no entry", firewall=_FW, firewall_policy="fw_dead"),
    _p("s8_candle_fw_trend", "firewall: |EMA15 slope| <= 0.1 → no entry", firewall=_FW,
       firewall_policy="fw_trend"),
    _p("s8_candle_fw_trend_alive", "firewall: flat, dead or whipsaw → no entry", firewall=_FW,
       firewall_policy="fw_trend_alive"),
    _p("s8_candle_fw_volume", "firewall: quiet for the hour → no entry", firewall="spread+volume"),
    _p("s8_candle_fw_regime_vol", "firewall: dead, whipsaw or quiet → no entry", firewall=_FWV),
    _p("s8_candle_fw_trend_alive_vol", "firewall: flat, dead, whipsaw or quiet → no entry",
       firewall=_FWV, firewall_policy="fw_trend_alive"),
    _p("s8_candle_opp_fw_regime", "opp + firewall dead|whipsaw", close_when="never", firewall=_FW),
    _p("s8_candle_opp_fw_regime_vol", "opp + firewall dead|whipsaw + quiet", close_when="never",
       firewall=_FWV),
    _p("s8_candle_opp_fw_trend", "opp + firewall trend", close_when="never", firewall=_FW,
       firewall_policy="fw_trend"),
    _p("s8_candle_opp_fw_trend_alive", "opp + firewall trend_alive", close_when="never", firewall=_FW,
       firewall_policy="fw_trend_alive"),
    # --- other Strategy_8 signal modes and older strategies ---
    _p("s8_swing", "swing structure (V1-T44)", pt_mode="swing"),
    _p("s8_swing_trail", "swing + ProfitTrail", pt_mode="swing", profit_trail=True),
    _p("s8_peaks", "peaks (V1-T29)", pt_mode="peaks"),
    _p("s8_peaks_trail", "peaks + ProfitTrail", pt_mode="peaks", profit_trail=True),
    _p("s8_structure", "structure (V1-T31)", pt_mode="structure"),
    _p("s8_structure_trail", "structure + ProfitTrail", pt_mode="structure", profit_trail=True),
    # --- Strategy_10 profit guard (V1-T61, TASK 36 exit strategy 3) ---
    _p("s10_guard", "S10: open on candle vote (gate 0.6); retention exit only until +5p peak, "
       "then also the candle CLOSE / opposite; no loss close", strategy=10),
    _p("s10_touch", "S10 guard + touch loss sensor: CLOSE if the trade has not moved "
       "0.1 ATR its way (candle high / low) within 20 closed candles (TASK 56 / 57; M1)",
       strategy=10, s10_touch_k=0.1, s10_touch_n=20),
    _p("s10_touch_bayes", "s10_touch + Bayesian pass: the trade also passes when the "
       "candle-body posterior reaches 0.7 (touch OR bayes >= 0.7; TASK 59; M1)",
       strategy=10, s10_touch_k=0.1, s10_touch_n=20, s10_touch_bayes_hi=0.7),
    _p("s10_touch_logit", "s10_touch + logit pass: the trade also passes when sigmoid(Σ w · logit("
       "candle P)) reaches 0.7, w = min(1, 30 / TF minutes) (1.0 on M1) (TASK 63; M1)",
       strategy=10, s10_touch_k=0.1, s10_touch_n=20, s10_touch_logit_w=-1.0),
    _p("s10_loss", "S10 guard + loss-deepening sensor: CLOSE when the loss passes 1.3 × the "
       "previous bar's max loss (floor 20 p) (TASK 52 step arm20 30 %; TASK 62)",
       strategy=10, s10_loss_pct=0.30, s10_loss_arm=20.0, s10_loss_mode="step"),
    _p("s10_guard3", "S10 with a 3-pip guard phase", strategy=10, s10_guard_pips=3.0),
    _p("s10_guard10", "S10 with a 10-pip guard phase", strategy=10, s10_guard_pips=10.0),
    _p("s10_guard_fm", "S10 guard + entry gate: BUY only if ima5 > ima14, SELL only if "
       "ima5 < ima14 (TASK 39 follow-up; M1)", strategy=10, entry_ma_gate=(5, 14)),
    _p("s7", "Strategy_7 kinetic v1", strategy=7, pt_mode="peaks"),
    _p("s6", "Strategy_6 MQ4 parity", strategy=6, pt_mode="peaks"),
]
PROFILES: Dict[str, StrategyProfile] = {p.name: p for p in _ALL}
DEFAULT_PROFILE = "s10_guard"
REPLAY_PROFILES: Tuple[str, ...] = tuple(PROFILES)


def get_profile(name: str) -> StrategyProfile:
    try:
        return PROFILES[name]
    except KeyError:
        raise ValueError(f"unknown profile {name!r}; known: {', '.join(PROFILES)}") from None
