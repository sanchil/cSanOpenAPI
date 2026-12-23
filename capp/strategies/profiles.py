"""
Strategy profiles (V1-T57, docs/design_v1.txt; user design 2026-12-02).

A profile is a named bundle of everything that makes one tradable strategy:
the strategy it runs (1 guard, 2 candle, 3 mq4; TASK 69; 4 kinetic, TASK 156), its signal mode, entry gate, exit rule
(``close_when``), market firewall (stages and policies) and profit trail.
"Instead of multiple switches we simply call a strategy which has a
combination of firewall switches loaded." The firewall and the exit rule are
owned by the strategy layer (CStrategies.from_profile), so the orchestrator
(CTraderApp) only selects a profile.

PROFILES is the single registry for live (main.py --profile) and replay
(tools/replay.py --profiles). DEFAULT_PROFILE is "guard" (named "s10_guard"
until TASK 69; default since 2026-12-07, tag v0.2-s10-guard). Before that it
was "candle" (then "s8_candle"), the live behaviour before V1-T57 (firewall
off, CLOSE always).

Names (TASK 69, 2026-12-08): profiles no longer carry the strategy number.
s10_<x> → <x> (s10_guard → guard, s10_touch_logit → touch_logit), s8_<x> →
<x> (s8_candle → candle, s8_swing → swing), s6 → mq4. The old names still
resolve through PROFILE_ALIASES (get_profile / resolve_profile_name) with a
deprecation note. Removed: s7 (Strategy_7) and the s8_peaks* / s8_structure*
profiles (pt_mode peaks / structure).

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
PT_MODES = ("candle", "swing")
SLOPE_MAS = (5, 14, 20, 30, 60, 120, 240, 500)
ENTRY_MIN_SCORE = 0.6                 # = strategies.ENTRY_MIN_SCORE (V1-T47)

# Strategy numbers (TASK 69): 1 guard, 2 candle, 3 MQ4 baseline. The old
# numbers (10 / 8 / 6) still resolve; the removed ones raise.
STRAT_GUARD = 1
STRAT_CANDLE = 2
STRAT_MQ4 = 3
STRAT_KINETIC = 4                     # KineticV4Sig (TASK 156, capp/strategies/kinetic.py)
STRATEGIES = {STRAT_GUARD: "guard", STRAT_CANDLE: "candle", STRAT_MQ4: "mq4", STRAT_KINETIC: "kinetic"}
KV4_EXITS = ("signal", "manual")
KV4_REENTRY = ("any", "fresh")
LEGACY_STRATEGY = {10: STRAT_GUARD, 8: STRAT_CANDLE, 6: STRAT_MQ4}


def strategy_number(n: int) -> int:
    """Current strategy number for ``n`` (1 / 2 / 3, or an old 10 / 8 / 6)."""
    n = int(n)
    if n in STRATEGIES:
        return n
    if n in LEGACY_STRATEGY:
        return LEGACY_STRATEGY[n]
    raise ValueError(f"unknown strategy {n}: use 1 (guard), 2 (candle), 3 (mq4) or 4 (kinetic); "
                     "old 10 / 8 / 6 map to them, 1–5 / 7 / 9 were removed (TASK 69)")


@dataclass(frozen=True)
class StrategyProfile:
    name: str
    description: str = ""
    strategy: int = 2                           # 1 guard, 2 candle, 3 mq4 (TASK 69)
    pt_mode: str = "candle"
    entry_min_score: float = ENTRY_MIN_SCORE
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
    # Strategy_1 (guard; V1-T61, TASK 36): guard phase length and retention signal (pips)
    guard_pips: float = 5.0
    retention_close_pips: float = 2.2
    retention_pct: float = 0.05
    # Strategy_1 touch guard (TASK 56 / 57): loss sensor k × ATR pips within
    # N closed candles, else CLOSE. k = 0 → off
    touch_k: float = 0.0
    touch_n: int = 20
    # touch-bayes pass (TASK 59, V1-T72): touch OR candle-body posterior >= hi;
    # 0 = off
    bayes_hi: float = 0.0
    bayes_kappa: float = 0.5
    candle_prob_method: str = "heuristic"     # capp.physics.candle_prob method (V1-T73)
    # logit pass in the touch window (TASK 63, V1-T75): 0 = off, -1 = auto min(1, 30 / TF min)
    logit_w: float = 0.0
    # loss-deepening sensor (TASK 52 / 62, V1-T74): pct 0 = off; arm pips; swing | step
    loss_pct: float = 0.0
    loss_arm: float = 10.0
    loss_mode: str = "swing"
    # entry MA gate (TASK 39 follow-up): (fast, mid) IMA periods; flat entries
    # need fast > mid for BUY, fast < mid for SELL. None = off
    entry_ma_gate: Optional[Tuple[int, int]] = None
    # zigzag guard window (TASK 95 / 96, V1-T107 / T108): ZigZagSensor(k) is the
    # window's only sensor (PASS once the k × ATR zigzag trend agrees with the trade,
    # else CLOSE after touch_n candles); 0 = off; needs touch_k = 0
    zigzag_k: float = 0.0
    # split exit (TASK 89 / 90 / 96, V1-T101 / T102 / T108): while the trade is in a
    # loss >= split_atr × entry ATR, peak_trough closes it: "any" = CLOSE / SIDEWAYS /
    # opposite, "opp" = opposite only; "off" = no split exit. A loss close (opt-in)
    # how the zigzag joins touch / bayes / logit in the window: "or" = one more pass
    # route, "and" = required together with them (TASK 96b, V1-T109)
    zigzag_join: str = "or"
    split_exit: str = "off"
    split_atr: float = 1.0          # -1 = auto by timeframe (H4 3, D1 1; TASK 101)
    # TASK 99: closed bars in a row the split condition must hold before the cut (1 = at once)
    split_confirm: int = 1
    # Strategy_4 kinetic (TASK 156; KineticV4Sig, TASK 154 / V1-T187, algo.txt §18). Levels in ATR21 units
    # per bar. kv4_exit: signal = the KineticV4 exit (all three slopes flat, or the opposite signal);
    # manual = no automatic exit (close by hand). kv4_trade_level 0 = adaptive (kv4_trade_q quantile of
    # |ss| over kv4_window_days). kv4_reentry: any = the rule (kv4_wait bars after an exit), fresh = the
    # signal must leave the trade zone once after an exit before a new entry.
    kv4_exit: str = "signal"
    kv4_trade_q: float = 0.9
    kv4_trade_level: float = 0.0
    kv4_flat: float = 0.05
    kv4_base_q: float = 0.8
    kv4_gate: float = 0.75
    kv4_window_days: float = 10.0
    kv4_wait: int = 1
    kv4_base_hours: float = 8.0
    kv4_reentry: str = "any"

    def kv4_config(self):
        """KineticV4Config for Strategy_4 (validated)."""
        from .kinetic import KineticV4Config
        return KineticV4Config(exit=self.kv4_exit, trade_q=self.kv4_trade_q,
                               trade_level=self.kv4_trade_level, flat_level=self.kv4_flat,
                               base_q=self.kv4_base_q, base_gate=self.kv4_gate,
                               window_days=self.kv4_window_days, wait_bars=int(self.kv4_wait),
                               base_hours=self.kv4_base_hours, reentry=self.kv4_reentry)

    def __post_init__(self) -> None:
        try:
            object.__setattr__(self, "strategy", strategy_number(self.strategy))
        except ValueError as e:
            raise ValueError(f"profile {self.name}: {e}") from None
        if self.guard_pips < 0 or self.retention_close_pips < 0 or not 0 <= self.retention_pct < 1:
            raise ValueError(f"profile {self.name}: guard_pips, retention_close_pips >= 0, "
                             "retention_pct in [0, 1)")
        if self.touch_k < 0 or int(self.touch_n) < 1:
            raise ValueError(f"profile {self.name}: touch_k >= 0, touch_n >= 1")
        if not (0 <= self.bayes_hi < 1 and 0 <= self.bayes_kappa <= 1):
            raise ValueError(f"profile {self.name}: bayes_hi in [0, 1), kappa in [0, 1]")
        from capp.physics.candle_prob import CANDLE_PROBS
        if self.candle_prob_method not in CANDLE_PROBS:
            raise ValueError(f"profile {self.name}: candle_prob_method must be one of "
                             f"{sorted(CANDLE_PROBS)}")
        if self.loss_pct < 0 or self.loss_arm < 0 or self.loss_mode not in ("swing", "step"):
            raise ValueError(f"profile {self.name}: loss_pct, loss_arm >= 0, mode swing | step")
        if not (self.logit_w == -1.0 or self.logit_w >= 0):
            raise ValueError(f"profile {self.name}: logit_w >= 0, or -1 (auto)")
        if self.logit_w != 0 and self.touch_k <= 0 and self.zigzag_k <= 0:
            raise ValueError(f"profile {self.name}: logit_w needs a guard window (touch_k or zigzag_k > 0)")
        if self.bayes_hi > 0 and self.touch_k <= 0:
            raise ValueError(f"profile {self.name}: bayes_hi needs the touch guard (touch_k > 0)")
        if self.zigzag_k < 0 or self.zigzag_join not in ("or", "and"):
            raise ValueError(f"profile {self.name}: zigzag_k >= 0, zigzag_join or | and")
        if self.split_exit not in ("off", "any", "opp") or (self.split_atr < 0 and self.split_atr != -1.0) \
                or int(self.split_confirm) < 1:
            raise ValueError(f"profile {self.name}: split_exit off | any | opp, split_atr >= 0 or -1 (auto)")
        if (self.zigzag_k > 0 or self.split_exit != "off") and self.strategy != STRAT_GUARD:
            raise ValueError(f"profile {self.name}: zigzag_k / split_exit need Strategy_1 (guard)")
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
        try:
            self.kv4_config()
        except ValueError as e:
            raise ValueError(f"profile {self.name}: {e}") from None

    @property
    def candle_close(self) -> bool:
        return self.close_when != "never"

    def summary(self) -> str:
        parts = [f"Strategy_{self.strategy}"]
        if self.strategy in (STRAT_GUARD, STRAT_CANDLE):
            parts.append(f"pt_mode={self.pt_mode}")
            if self.pt_mode == "candle":
                parts.append(f"min_score={self.entry_min_score:g}")
        if self.strategy == STRAT_KINETIC:
            p = self
            tl = f"{p.kv4_trade_level:g}" if p.kv4_trade_level > 0 else f"q{p.kv4_trade_q:g}/{p.kv4_window_days:g}d"
            parts.append(f"kv4 base={p.kv4_base_hours:g}h TL={tl} FL={p.kv4_flat:g} "
                         f"base q{p.kv4_base_q:g} gate={p.kv4_gate:g} wait={p.kv4_wait} "
                         f"exit={p.kv4_exit} reentry={p.kv4_reentry}")
        if self.strategy == STRAT_GUARD:
            parts.append(f"guard={self.guard_pips:g}p retain={1 - self.retention_pct:.0%}"
                         f"(arm {self.retention_close_pips:g}p)")
            if self.touch_k > 0:
                parts.append(f"touch={self.touch_k:g}ATR/{self.touch_n}bars")
            if self.touch_k > 0 or self.zigzag_k > 0:
                if self.bayes_hi > 0:
                    parts.append(f"|bayes>={self.bayes_hi:g}(κ{self.bayes_kappa:g})")
                if self.logit_w:
                    w = "min(1,30/TF)" if self.logit_w == -1.0 else f"{self.logit_w:g}"
                    parts.append(f"|logit>=0.7(w {w})")
            if self.zigzag_k > 0:
                j = ("&" if self.zigzag_join == "and" else "|") if (self.touch_k > 0 or self.logit_w or self.bayes_hi > 0) else ""
                parts.append(f"{j}zigzag={self.zigzag_k:g}ATR/{self.touch_n}bars")
            if self.split_exit != "off":
                depth = "auto(H4 3,D1 1)" if self.split_atr == -1.0 else f"{self.split_atr:g}"
                parts.append(f"split={self.split_exit}>={depth}ATR"
                             + (f"x{self.split_confirm}bars" if self.split_confirm > 1 else ""))
            if self.loss_pct > 0:
                parts.append(f"loss={self.loss_mode}{self.loss_pct:.0%}(arm {self.loss_arm:g}p)")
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
    # --- Strategy_1 profit guard (V1-T61, TASK 36 exit strategy 3) ---
    _p("guard", "guard: open on candle vote (gate 0.6); retention exit only until +5p peak, "
       "then also the candle CLOSE / opposite; no loss close", strategy=STRAT_GUARD),
    _p("touch", "guard + touch loss sensor: CLOSE if the trade has not moved "
       "0.1 ATR its way (candle high / low) within 20 closed candles (TASK 56 / 57; M1)",
       strategy=STRAT_GUARD, touch_k=0.1, touch_n=20),
    _p("touch_bayes", "touch + Bayesian pass: the trade also passes when the "
       "candle-body posterior reaches 0.7 (touch OR bayes >= 0.7; TASK 59; M1)",
       strategy=STRAT_GUARD, touch_k=0.1, touch_n=20, bayes_hi=0.7),
    _p("touch_logit", "touch + logit pass: the trade also passes when sigmoid(Σ w · logit("
       "candle P)) reaches 0.7, w = min(1, 30 / TF minutes) (1.0 on M1) (TASK 63; M1)",
       strategy=STRAT_GUARD, touch_k=0.1, touch_n=20, logit_w=-1.0),
    _p("loss", "guard + loss-deepening sensor: CLOSE when the loss passes 1.3 × the "
       "previous bar's max loss (floor 20 p) (TASK 52 step arm20 30 %; TASK 62)",
       strategy=STRAT_GUARD, loss_pct=0.30, loss_arm=20.0, loss_mode="step"),
    _p("zigzag", "guard + zigzag guard window: CLOSE if the k = 2 ATR zigzag trend has not "
       "agreed with the trade within 20 closed candles (TASK 95 / 96; D1 / H4 lead)",
       strategy=STRAT_GUARD, zigzag_k=2.0, touch_n=20),
    _p("touch_zigzag", "touch OR zigzag: the trade passes the 20-candle window when it moves "
       "0.1 ATR its way or the k = 2 ATR zigzag trend agrees (TASK 96b)",
       strategy=STRAT_GUARD, touch_k=0.1, touch_n=20, zigzag_k=2.0),
    _p("zigzag_logit", "zigzag OR logit: the trade passes when the k = 2 ATR zigzag trend agrees "
       "or sigmoid(Σ w · logit(candle P)) >= 0.7, w = min(1, 30 / TF min) (TASK 96b)",
       strategy=STRAT_GUARD, zigzag_k=2.0, touch_n=20, logit_w=-1.0),
    _p("zigzag_split", "zigzag + split exit: while the loss is >= k entry ATR, the opposite "
       "candle vote closes the trade; k by timeframe H4 3 / D1 1 (TASK 89 / 90 / 96 / 101; "
       "H4 / D1 only, a loss close)",
       strategy=STRAT_GUARD, zigzag_k=2.0, touch_n=20, split_exit="opp", split_atr=-1.0),
    _p("candle_split", "candle vote + split exit, no guard window: retention, the +5 p signal exit, and "
       "while the loss is >= k entry ATR the opposite candle vote closes the trade; k by timeframe "
       "H4 3 / D1 1 (TASK 101; H4 / D1 only, a loss close)",
       strategy=STRAT_GUARD, split_exit="opp", split_atr=-1.0),
    _p("touch_logit_split", "touch_logit + split exit: touch OR logit window (20 candles), and while "
       "the loss is >= k entry ATR the opposite candle vote closes the trade; k by timeframe "
       "H4 3 / D1 1 (H4 / D1 only, a loss close)",
       strategy=STRAT_GUARD, touch_k=0.1, touch_n=20, logit_w=-1.0, split_exit="opp", split_atr=-1.0),
    _p("guard3", "guard with a 3-pip guard phase", strategy=STRAT_GUARD, guard_pips=3.0),
    _p("guard10", "guard with a 10-pip guard phase", strategy=STRAT_GUARD, guard_pips=10.0),
    _p("guard_fm", "guard + entry gate: BUY only if ima5 > ima14, SELL only if "
       "ima5 < ima14 (TASK 39 follow-up; M1)", strategy=STRAT_GUARD, entry_ma_gate=(5, 14)),
    # --- Strategy_2 candle vote (peak_trough_sig_v2), exits on the vote ---
    _p("candle", "former default (until 2026-12-07): candle vote, entry gate 0.6, CLOSE always, no firewall"),
    _p("candle_raw", "no entry gate (V1-T46)", entry_min_score=0.0),
    _p("candle_opp", "exit on opposite signal only", close_when="never"),
    _p("candle_opp_raw", "opp, no entry gate", close_when="never", entry_min_score=0.0),
    _p("candle_opp_trail", "opp + ProfitTrail 3/2 ATR", close_when="never", profit_trail=True),
    _p("candle_opp_trail63", "opp + ProfitTrail 6/3 ATR", close_when="never", profit_trail=True,
       trail_atr=(6.0, 3.0)),
    _p("candle_sloping", "CLOSE only while |ima30 slope| > 0.1 pips/bar (hold in sideways)",
       close_when="sloping"),
    _p("candle_fwclose", "firewall dead|whipsaw on entries; CLOSE only on firewall NOTRADE",
       firewall=_FW, close_when="firewall"),
    _p("candle_fwclose_vol", "firewall dead|whipsaw + quiet; CLOSE only on firewall NOTRADE",
       firewall=_FWV, close_when="firewall"),
    # --- V1-T54 regime direction gates (replay reference) ---
    _p("candle_rg_consensus", "V1-T54 consensus entry gate", regime_gate="consensus"),
    _p("candle_rg_structure", "V1-T54 structure entry gate", regime_gate="lens:structure"),
    _p("candle_rg_struct_eff", "V1-T54 structure + efficiency entry gate",
       regime_gate="lens:structure+lens:efficiency"),
    _p("candle_opp_rg_consensus", "opp + V1-T54 consensus entry gate", close_when="never",
       regime_gate="consensus"),
    # --- firewall on entries (V1-T55 / V1-T56) ---
    _p("candle_fw_regime", "firewall: dead or whipsaw → no entry", firewall=_FW),
    _p("candle_fw_whipsaw", "firewall: whipsaw → no entry", firewall=_FW, firewall_policy="fw_whipsaw"),
    _p("candle_fw_dead", "firewall: dead → no entry", firewall=_FW, firewall_policy="fw_dead"),
    _p("candle_fw_trend", "firewall: |EMA15 slope| <= 0.1 → no entry", firewall=_FW,
       firewall_policy="fw_trend"),
    _p("candle_fw_trend_alive", "firewall: flat, dead or whipsaw → no entry", firewall=_FW,
       firewall_policy="fw_trend_alive"),
    _p("candle_fw_volume", "firewall: quiet for the hour → no entry", firewall="spread+volume"),
    _p("candle_fw_regime_vol", "firewall: dead, whipsaw or quiet → no entry", firewall=_FWV),
    _p("candle_fw_trend_alive_vol", "firewall: flat, dead, whipsaw or quiet → no entry",
       firewall=_FWV, firewall_policy="fw_trend_alive"),
    _p("candle_opp_fw_regime", "opp + firewall dead|whipsaw", close_when="never", firewall=_FW),
    _p("candle_opp_fw_regime_vol", "opp + firewall dead|whipsaw + quiet", close_when="never",
       firewall=_FWV),
    _p("candle_opp_fw_trend", "opp + firewall trend", close_when="never", firewall=_FW,
       firewall_policy="fw_trend"),
    _p("candle_opp_fw_trend_alive", "opp + firewall trend_alive", close_when="never", firewall=_FW,
       firewall_policy="fw_trend_alive"),
    # --- Strategy_2 on the swing signal mode ---
    _p("swing", "swing structure (V1-T44)", pt_mode="swing"),
    _p("swing_trail", "swing + ProfitTrail", pt_mode="swing", profit_trail=True),
    # --- Strategy_4 kinetic: KineticV4Sig (TASK 156; TASK 154 / V1-T187) ---
    _p("kinetic", "KineticV4 trend hugger: fs SMMA3 / ss SMMA5 entry pair + base SMMA ≈ 8 h on the trade's "
       "side; TL = 0.9 quantile of |ss| over 10 days, FL 0.05 ATR; exit when all three slopes are flat or on "
       "the opposite signal (TASK 156; replay: USDJPY M1–H4 positive, best M15–H1; EURUSD negative)",
       strategy=STRAT_KINETIC),
    _p("kinetic_manual", "kinetic with manual exit: the bot opens on the KineticV4 signal and never closes; "
       "close by hand; a new entry needs a fresh signal after each exit (TASK 156)",
       strategy=STRAT_KINETIC, kv4_exit="manual", kv4_reentry="fresh"),
    # --- Strategy_3 MQ4 parity baseline ---
    _p("mq4", "Strategy_3 MQ4 parity (sticky HSIG, profit close at 2.0)", strategy=STRAT_MQ4),
]
PROFILES: Dict[str, StrategyProfile] = {p.name: p for p in _ALL}
DEFAULT_PROFILE = "guard"
REPLAY_PROFILES: Tuple[str, ...] = tuple(PROFILES)
# Old names (before TASK 69) → current names. Still accepted with a note.
PROFILE_ALIASES: Dict[str, str] = {
    **{f"s10_{n}": n for n in ("guard", "guard3", "guard10", "guard_fm", "loss")},
    **{f"s10_{n}": n for n in ("touch", "touch_bayes", "touch_logit")},
    **{f"s8_{n}": n for n in PROFILES if n.startswith(("candle", "swing"))},
    "s6": "mq4",
}
REMOVED_PROFILES = ("s7", "s8_peaks", "s8_peaks_trail", "s8_structure", "s8_structure_trail")


def resolve_profile_name(name: str, *, warn: bool = True) -> str:
    """Current profile name for ``name`` (old names map through
    PROFILE_ALIASES with a deprecation note). Raises ValueError if unknown."""
    if name in PROFILES:
        return name
    if name in PROFILE_ALIASES:
        new = PROFILE_ALIASES[name]
        if warn:
            print(f"⚠️  profile {name!r} is now {new!r} (TASK 69); the old name still works")
        return new
    if name in REMOVED_PROFILES:
        raise ValueError(f"profile {name!r} was removed in TASK 69 (legacy strategy / signal mode)")
    raise ValueError(f"unknown profile {name!r}; known: {', '.join(PROFILES)}")


def get_profile(name: str, *, warn: bool = True) -> StrategyProfile:
    """The profile called ``name`` (current or old name)."""
    return PROFILES[resolve_profile_name(name, warn=warn)]
