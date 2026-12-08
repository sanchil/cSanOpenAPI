"""
Trading strategies — migrated from cBot CStrategies / mq4 SanStrategies.

Each strategy consumes a once-per-cycle T_SIG snapshot from capp.signals and
returns a single SIG (BUY / SELL / HOLD / CLOSE / NOSIG).

CTraderApp calls ``evaluate(ind)`` once per bar after indicators + init_sig.

Strategy_7 is an intentional deviation from MQ4 (TASKS.txt TASK 3): it reads
kinetic_acceleration_sig_v1 and splits CLOSE into flat vs. deceleration.
Strategy_6 remains the MQ4-parity baseline.

Strategy_8 (V1-T30, not MQ4) trades peak_trough_sig: BUY / SELL enter,
SIDEWAYS / CLOSE → CLOSE. Since V1-T46 (TASKS.txt TASK 27) the signal runs
pt_mode="candle" (peak_trough_sig_v2: weighted candle-body vote of t-1
against t-2..t-6, peaks and troughs agreeing, gated by the ima14 slope).
pt_mode="swing" (V1-T44, ATR-zigzag swing regime), "structure" (V1-T31) and
"peaks" (V1-T29) stay selectable via CTraderApp / main.py --pt-mode.

Strategy_9 (V1-T32, not MQ4) trades kinetic_acceleration_sig_v2: any CLOSE
or SIDEWAYS closes (no PnL gate — quick exit), BUY / SELL enter.

ProfitTrail (V1-T38, not MQ4; TASKS.txt TASK 15) is a profit lock on top of
Strategy_8: once the open trade's best excursion reaches
S8_TRAIL_ACTIVATE_ATR × ATR, a close that gives back S8_TRAIL_ATR × ATR from
that best high / low turns the bar's signal into CLOSE. Structure exits alone
give back about one full swing. After a trail exit, same-side entries are
blocked until the strategy output leaves that side, so a still-BUY structure
does not re-buy the top. It only ever emits CLOSE (no SL/TP, policy I1–I10
unchanged). Off by default since V1-T44: on the swing regime it cut replay
net from +909 to +56 pips (Aug 5 – Oct 21) by exiting trends on pullbacks;
CTraderApp(profit_trail=True) opts in.

Strategy_10 (V1-T61, not MQ4; TASKS.txt TASK 36, "exit strategy 3") opens
on peak_trough_sig_v2 like Strategy_8 (same 0.6 entry gate) and exits by
profit only, in two phases keyed on the position's peak profit (pips, bar
closes): below s10_guard_pips only closeOnProfitPercentageSIG (V1-T60) may
close and the signal's CLOSE / opposite outputs are ignored; past it a
peak_trough CLOSE or opposite signal also closes. Never closes on a loss
(no stop). Per-symbol state: entry price (live / replay pass it; else the
close of the entry bar) and the peak. Persistence (V1-T61 rev 2): the
strategy does no I/O; s10_snapshot() / s10_load() hand the state to
CTraderApp, which keeps it in a JSON file, and s10_observe() folds bars
missed during a disconnect or restart into the peak. A state that sees a
flat book is stashed, not dropped, so a reseed cycle that runs before the
reconcile cannot erase the peak of a position that is still open.

Strategy_10 touch guard (TASK 53 / 56 / 57, opt-in, profile s10_touch): a
loss sensor on a fixed guard window. At the first in-trade closed candle the
sensor size is set to s10_touch_k × ATR pips (that candle's ATR; 1 pip if
unknown). The trade passes ("touch") once a closed candle's high (BUY) / low
(SELL) reaches entry ± size. If it has not touched after s10_touch_n
in-trade candles and nothing else closes it, Strategy_10 emits CLOSE
(reason "touch_fail"). After a touch the trade runs as plain s10_guard.
No cooling. This is a loss close: off by default (s10_touch_k = 0).
Since V1-T73 the guard is a capp.sensors GuardWindow(TouchSensor) (or
GuardWindow(AnyOf(TouchSensor, BayesSensor)) for the Bayesian pass), kept
in the position state and persisted with it.
Logit pass (TASK 63, V1-T75, profile s10_touch_logit): with
s10_touch_logit_w != 0 a LogitSensor (Σ w · logit(candle P), PASS at 0.7) is
OR-ed into the touch window; w = LOGIT_W_AUTO takes min(1, 30 / TF minutes)
from IndData.period (M1–M30 1.0, H1 0.5, H4 0.125).
Profit and loss sensors (TASK 62, V1-T74): the retention exit is a
ProfitRetentionSensor (closeOnProfitPercentageSIG on the candle closes;
CLOSE verdict); with s10_loss_pct > 0 a LossDeepeningSensor
(closeOnLossPercentageSIG + LossTracker; FAIL verdict, reason "loss") is
added (opt-in, profile s10_loss). Order each bar: retention → past-guard
signal → loss → touch guard. Missed bars feed sensor.observe (levels only).
Bayesian pass (TASK 59, V1-T72, profile s10_touch_bayes): with
s10_touch_bayes_hi > 0 the trade also passes when the candle-body posterior
(capp/physics/candle_bayes.py, κ = s10_touch_bayes_kappa, prior 0.5, no
decay; candles shrunk by the entry ATR and the mean tick volume of the 60
bars before the first in-trade candle) reaches that value: touch OR
posterior >= hi. A low posterior never closes.

Entry MA gate (TASK 39 follow-up, opt-in, any strategy): with
entry_ma_gate=(fast, mid) a flat-book BUY needs ima<fast> > ima<mid> at the
last closed bar, a SELL ima<fast> < ima<mid>; otherwise the entry becomes
NOSIG. Exits and in-position signals are untouched; unknown MA values
(warm-up) block the entry. Off by default; profile s10_guard_fm uses (5, 14).

V1-T57: the market firewall and the exit rule belong to the strategy layer.
CStrategies.from_profile(profile, signals) builds a strategy with its own
MarketFirewall and close_when rule; decide() = run_strategy → firewall
(entries only) → close_when; evaluate() = init_sig + decide. The
orchestrator only selects a profile (capp/strategies/profiles.py).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from csys.ctypes import IndData, SIG, T_SIG
from capp.physics.candle_prob import DEFAULT_CANDLE_PROB, CandleInput
from capp.sensors import (LOGIT_W_AUTO, AnyOf, BayesSensor, EntryContext, GuardWindow,
                          LogitSensor, LossDeepeningSensor, ProfitRetentionSensor, Sensor,
                          TouchSensor, Verdict, logit_w_for_tf)
from capp.sensors import sensor_from_dict
from capp.signals import SanSignals
from capp.signals.signals import COPP_CLOSE_PIPS, COPP_PERCENTAGE
from capp.signals.stats import mql_at, mql_index, resolve_pip

from .firewall import FirewallDecision, MarketFirewall, atr_pips_of
from .profiles import CLOSE_WHEN, StrategyProfile

# Strategy_8 candle entry gate (V1-T47, TASKS.txt follow-up to TASK 27):
# a flat book opens only when both peak_trough_sig_v2 scores (pt2_data
# val1 / val2, in [-1, 1]) reach this in the signal's direction. Exits are
# not gated. 0.6 with weights 1/.75/.56/.42/.32 = t-1 beats t-2 and t-3 and
# misses at most one of t-4..t-6.
S8_MIN_SCORE = 0.6

# Strategy_10 (V1-T61, TASK 36): profit-guard phase length (peak pips before
# the inner signal's exits count). Untuned; must exceed the retention arm
# level (COPP_ARM_FACTOR × COPP_CLOSE_PIPS / (1 − pct) ≈ 2.78 pips) or the
# first phase has no profit cover at all.
S10_GUARD_PIPS = 5.0
# Strategy_10 touch guard (TASK 56 / 57): sensor = k × ATR pips, window N
# closed candles; k = 0 → off (s10_guard). s10_touch uses k 0.1, N 20 (M1).
S10_TOUCH_K = 0.0
S10_TOUCH_N = 20
S10_TOUCH_FALLBACK_PIPS = 1.0
S10_TOUCH_BAYES_HI = 0.0          # 0 = off; s10_touch_bayes uses 0.7
S10_TOUCH_LOGIT_HI = 0.7          # logit pass level (V1-T75)
S10_TOUCH_BAYES_KAPPA = 0.5
S10_TOUCH_BAYES_VREF_BARS = 60

# ProfitTrail defaults (not MQ4; V1-T38). Checked on 2026-10-16 USDJPY M1
# only: A=3 / K=2 turned the 15:46 BUY from +11.8p into about +33.6p.
S8_TRAIL_ACTIVATE_ATR = 3.0   # best excursion (ATRs) before the trail arms
S8_TRAIL_ATR = 2.0            # giveback from the best price (ATRs) that closes


class CStrategies:
    """Strategy layer over SanSignals."""

    def __init__(
        self,
        signals: Optional[SanSignals] = None,
        *,
        active: int = 1,
        profit_close_threshold: float = 4.0,
        mq4_profit_close_threshold: float = 2.0,
        decel_profit_close_threshold: float = 2.0,
        s8_candle_close: bool = True,
        s8_min_score: float = S8_MIN_SCORE,
        regime_gate: str = "off",
        firewall: Optional[MarketFirewall] = None,
        close_when: Optional[str] = None,
        close_slope_ma: int = 30,
        close_slope_min: float = 0.10,
        close_slope_span: int = 5,
        profile: Optional[StrategyProfile] = None,
        s10_guard_pips: float = S10_GUARD_PIPS,
        s10_close_pips: float = COPP_CLOSE_PIPS,
        s10_percentage: float = COPP_PERCENTAGE,
        entry_ma_gate: Optional[Tuple[int, int]] = None,
        s10_touch_k: float = S10_TOUCH_K,
        s10_touch_n: int = S10_TOUCH_N,
        s10_touch_bayes_hi: float = S10_TOUCH_BAYES_HI,
        s10_touch_bayes_kappa: float = S10_TOUCH_BAYES_KAPPA,
        s10_touch_bayes_method: str = DEFAULT_CANDLE_PROB,
        s10_touch_logit_w: float = 0.0,
        s10_loss_pct: float = 0.0,
        s10_loss_arm: float = 10.0,
        s10_loss_mode: str = "swing",
    ) -> None:
        self.signals = signals or SanSignals()
        self.active = int(active)  # Strategy_1 .. Strategy_10
        self.profit_close_threshold = float(profit_close_threshold)
        # Strategy_6: HSIG::initSIG uses getTotalTradeProfits(1002) >= 2.0
        self.mq4_profit_close_threshold = float(mq4_profit_close_threshold)
        # Strategy_7: deceleration CLOSE only when avg PnL >= this
        self.decel_profit_close_threshold = float(decel_profit_close_threshold)
        # Strategy_8, pt_mode="candle": False → ignore CLOSE (counter-trend
        # agreement); exit only on a trend-confirmed opposite signal (V1-T46)
        self.s8_candle_close = bool(s8_candle_close)
        # Strategy_8, pt_mode="candle": entry strength gate (0 = off, V1-T47)
        self.s8_min_score = float(s8_min_score)
        # market regime entry gate (V1-T54): "off" | "consensus" |
        # "lens:<name>" | "lens:<a>+lens:<b>" — entries only, when flat
        self.regime_gate = self._parse_regime_gate(regime_gate)
        self.last_t_sig: Optional[T_SIG] = None
        self.last_sig: SIG = SIG.NOSIG
        # Strategy_6 sticky HSIG state per symbol_id (see strategy_6)
        self._hsig_state: Dict[int, _HSigState] = {}
        # V1-T57: the strategy's own market firewall (entries only) and exit
        # rule; default = firewall off, act on every CLOSE (pre-V1-T57)
        self.firewall = firewall if firewall is not None else MarketFirewall("off")
        cw = close_when if close_when is not None else ("always" if self.s8_candle_close else "never")
        if cw not in CLOSE_WHEN:
            raise ValueError(f"close_when must be one of {CLOSE_WHEN}")
        if cw == "firewall" and not self.firewall.enabled:
            raise ValueError("close_when='firewall' needs an enabled firewall")
        self.close_when = cw
        self.close_slope_ma, self.close_slope_min = int(close_slope_ma), float(close_slope_min)
        self.close_slope_span = int(close_slope_span)
        self.profile = profile
        self.last_raw_sig: Dict[int, SIG] = {}
        self.last_fw: Dict[int, FirewallDecision] = {}
        self.last_close_slope: Dict[int, float] = {}
        # Strategy_10 (V1-T61): profit guard settings and per-symbol position state
        self.s10_guard_pips = float(s10_guard_pips)
        self.s10_close_pips = float(s10_close_pips)
        self.s10_percentage = float(s10_percentage)
        self.s10_touch_k = float(s10_touch_k)          # 0 = touch guard off
        self.s10_touch_n = int(s10_touch_n)
        self.s10_touch_bayes_hi = float(s10_touch_bayes_hi)        # 0 = off
        self.s10_touch_bayes_kappa = float(s10_touch_bayes_kappa)
        self.s10_touch_bayes_method = str(s10_touch_bayes_method)
        # logit pass (TASK 63, V1-T75): 0 = off, LOGIT_W_AUTO = w from the timeframe
        self.s10_touch_logit_w = float(s10_touch_logit_w)
        # loss-deepening sensor (TASK 52 / 62, V1-T69 / T74): 0 = off
        self.s10_loss_pct = float(s10_loss_pct)
        self.s10_loss_arm = float(s10_loss_arm)
        self.s10_loss_mode = str(s10_loss_mode)
        self._s10: Dict[int, _S10State] = {}
        self._s10_pending_entry: Dict[int, float] = {}
        self._s10_stash: Dict[int, _S10State] = {}    # last state seen flat / loaded from file
        self.last_s10: Dict[int, "_S10State"] = {}
        # entry MA gate (TASK 39 follow-up): (fast, mid) IMA periods or None = off
        self.entry_ma_gate: Optional[Tuple[int, int]] = (
            (int(entry_ma_gate[0]), int(entry_ma_gate[1])) if entry_ma_gate else None)
        self.last_entry_gate: Dict[int, str] = {}

    @classmethod
    def from_profile(cls, profile: StrategyProfile, signals: Optional[SanSignals] = None,
                     **kw) -> "CStrategies":
        """Strategy with the profile's firewall, exit rule and gates
        (V1-T57). ``signals`` should run pt_mode = profile.pt_mode."""
        fw = MarketFirewall(profile.firewall, profile.firewall_policy,
                            volume_policy=profile.firewall_volume_policy)
        return cls(signals, active=profile.strategy, s8_candle_close=profile.s8_candle_close,
                   s8_min_score=profile.s8_min_score, regime_gate=profile.regime_gate,
                   firewall=fw, close_when=profile.close_when,
                   close_slope_ma=profile.close_slope_ma, close_slope_min=profile.close_slope_min,
                   close_slope_span=profile.close_slope_span, profile=profile,
                   s10_guard_pips=profile.s10_guard_pips, s10_close_pips=profile.s10_close_pips,
                   s10_percentage=profile.s10_percentage,
                   entry_ma_gate=profile.entry_ma_gate,
                   s10_touch_k=profile.s10_touch_k, s10_touch_n=profile.s10_touch_n,
                   s10_touch_bayes_hi=profile.s10_touch_bayes_hi,
                   s10_touch_bayes_kappa=profile.s10_touch_bayes_kappa,
                   s10_touch_bayes_method=profile.s10_touch_bayes_method,
                   s10_touch_logit_w=profile.s10_touch_logit_w,
                   s10_loss_pct=profile.s10_loss_pct, s10_loss_arm=profile.s10_loss_arm,
                   s10_loss_mode=profile.s10_loss_mode, **kw)

    # ------------------------------------------------------------------ API
    def evaluate(
        self,
        ind: IndData,
        *,
        total_trade_profits: float = 0.0,
        strategy: Optional[int] = None,
        shift: Optional[int] = None,
        position_side: Optional[SIG] = None,
        entry_price: float = float("nan"),
    ) -> SIG:
        """
        Full cycle: init_sig(ind) → Strategy_N(t_sig).

        Call once per bar after ``compute_indicators(ind)``.
        ``position_side`` (BUY / SELL / NOSIG = flat; None = unknown, treated
        as flat) feeds Strategy_8's entry gate. ``entry_price`` (NaN = unknown)
        is the open position's fill price, read by Strategy_10.
        """
        t_sig = self.signals.init_sig(ind, shift=shift)
        self.last_t_sig = t_sig
        sig = self.decide(ind, t_sig, total_trade_profits=total_trade_profits, strategy=strategy,
                          position_side=position_side, entry_price=entry_price)
        t_sig.strategy_sig = sig
        t_sig.open_sig = sig
        self.last_sig = sig
        return sig

    def decide(
        self,
        ind: IndData,
        t_sig: T_SIG,
        *,
        total_trade_profits: float = 0.0,
        strategy: Optional[int] = None,
        position_side: Optional[SIG] = None,
        spread_pips: Optional[float] = None,
        entry_price: float = float("nan"),
    ) -> SIG:
        """Strategy_N → market firewall (entries only) → close_when (V1-T57).
        Call once per closed bar per symbol (the firewall keeps a per-symbol
        open-bar count). ``spread_pips`` defaults to ind.spread_pips (NaN =
        unknown). last_raw_sig / last_fw hold the pre-firewall output and the
        decision for logging."""
        sid = int(getattr(ind, "symbol_id", 0) or 0)
        n = self.active if strategy is None else int(strategy)
        open_pips = (self._s10_open_pips(ind, sid, position_side, entry_price)
                     if n == 10 else float("nan"))
        raw = self.run_strategy(n, t_sig, total_trade_profits, symbol_id=sid,
                                position_side=position_side, open_pips=open_pips)
        if (self.entry_ma_gate and raw in (SIG.BUY, SIG.SELL)
                and position_side not in (SIG.BUY, SIG.SELL)):
            ok, why = self._entry_ma_allows(ind, raw)
            self.last_entry_gate[sid] = why
            if not ok:
                raw = SIG.NOSIG
        if n == 10 and raw in (SIG.BUY, SIG.SELL) and position_side not in (SIG.BUY, SIG.SELL):
            self._s10_pending_entry[sid] = self._closed_close(ind)   # entry fallback
        self.last_raw_sig[sid] = raw
        sig, d = raw, None
        try:
            sp = getattr(ind, "spread_pips", float("nan")) if spread_pips is None else spread_pips
            d = self.firewall.decide(t_sig, sp, atr_pips_of(ind, 1), sid)
            self.last_fw[sid] = d
            sig = MarketFirewall.apply(raw, d, position_side)
        except Exception as e:  # noqa: BLE001 — a firewall bug must not stop exits
            print(f"⚠️  firewall failed for {sid}: {e} — signal passed unchanged")
        if sig == SIG.CLOSE and position_side in (SIG.BUY, SIG.SELL):
            if self.close_when == "never":
                sig = SIG.NOSIG              # exit on an opposite signal only
            elif self.close_when == "sloping":
                slope = self._close_slope(ind)
                self.last_close_slope[sid] = slope
                if not (slope == slope and abs(slope) > self.close_slope_min):
                    sig = SIG.NOSIG          # sideways: hold through the counter-candle CLOSE
            elif self.close_when == "firewall" and d is not None and d.sig == SIG.TRADE:
                sig = SIG.NOSIG              # market still tradable: hold
        return sig

    def _entry_ma_allows(self, ind: IndData, side: SIG) -> Tuple[bool, str]:
        """Entry MA gate: BUY needs fast IMA > mid IMA at the last closed
        bar, SELL fast < mid. Unknown values block (returns ok, reason)."""
        fp, mp = self.entry_ma_gate
        try:
            f = float(mql_at(getattr(ind, f"ima{fp}"), 1))
            m = float(mql_at(getattr(ind, f"ima{mp}"), 1))
        except (IndexError, TypeError, ValueError, AttributeError):
            return False, f"ima{fp}/ima{mp} unknown"
        if f != f or m != m:
            return False, f"ima{fp}/ima{mp} unknown"
        d = 1.0 if side == SIG.BUY else -1.0
        ok = d * (f - m) > 0.0
        rel = ">" if f > m else ("<" if f < m else "=")
        return ok, f"ima{fp}{rel}ima{mp} {'pass' if ok else 'block'} {side.name}"

    @staticmethod
    def _closed_close(ind: IndData) -> float:
        try:
            return float(mql_at(ind.close, 1))
        except (IndexError, TypeError, ValueError, AttributeError):
            return float("nan")

    def _s10_open_pips(self, ind: IndData, sid: int, position_side: Optional[SIG],
                       entry_price: float) -> float:
        """Open profit in pips at the last closed bar's close (Strategy_10).
        Flat → clears the symbol's state and returns NaN. Unknown side
        (None, e.g. a shadow call) → NaN, state untouched. Entry price:
        ``entry_price`` when given (> 0), else the state's, else the close of
        the bar that issued the entry, else the first close seen."""
        if position_side is None:
            return float("nan")
        if position_side not in (SIG.BUY, SIG.SELL):
            old = self._s10.pop(sid, None)
            if old is not None:
                self._s10_stash[sid] = old       # may be a reseed before the reconcile
            return float("nan")
        known = entry_price == entry_price and entry_price > 0.0
        st = self._s10.get(sid)
        if st is None or st.side != position_side:
            pend = self._s10_pending_entry.pop(sid, float("nan"))
            st = self._s10_adopt(sid, position_side, entry_price if known else float("nan"),
                                 new_trade=pend == pend)
            if st is None:
                st = _S10State(side=position_side)
                st.entry = pend if pend == pend else self._closed_close(ind)
            self._s10[sid] = st
        if known:
            st.entry = float(entry_price)
        close = self._closed_close(ind)
        try:
            pip = resolve_pip(getattr(ind, "pip_size", 0.0), getattr(ind, "point", 0.0))
        except (TypeError, ValueError):
            return float("nan")
        if close != close or st.entry != st.entry or not pip:
            return float("nan")
        st.pip = float(pip)
        try:
            st.last_time = ind.time[mql_index(len(ind.time), 1)]   # closed bar time
        except (IndexError, TypeError, AttributeError):
            pass
        d = 1.0 if position_side == SIG.BUY else -1.0
        # sensors (V1-T73 / T74), started at the first in-trade candle with
        # that candle's ATR and the mean tick volume before it
        self._s10_start_sensors(st, int(d), float(pip), ind)
        self._s10_sync_entry(st)
        try:
            o, h, l = (float(mql_at(x, 1)) for x in (ind.open, ind.high, ind.low))
        except (IndexError, TypeError, ValueError, AttributeError):
            o = h = l = close
        try:
            v = float(mql_at(ind.tick_volume, 1))
        except (IndexError, TypeError, ValueError, AttributeError):
            v = float("nan")
        ci = CandleInput(o, h, l, close, float(pip), v)
        for s in st.sensors():
            s.update(ci)
        return d * (close - st.entry) / pip

    def _s10_start_sensors(self, st: "_S10State", d: int, pip: float, ind: IndData) -> None:
        """Create the position's sensors once: profit retention (always),
        loss deepening (if s10_loss_pct > 0), guard window (if s10_touch_k > 0).
        A state restored without a profit sensor (older file) seeds its peak."""
        new = [x for x in ("profit", "loss", "guard") if getattr(st, x) is None]
        if not new:
            return
        ctx = EntryContext(st.entry, pip, atr_pips_of(ind, 1), self._s10_vref(ind))
        if st.profit is None:
            st.profit = ProfitRetentionSensor(self.s10_close_pips, self.s10_percentage)
            st.profit.start(d, ctx)
            if st.peak > float("-inf"):
                st.profit.peak = st.peak
        if st.loss is None and self.s10_loss_pct > 0.0:
            st.loss = LossDeepeningSensor(self.s10_loss_pct, self.s10_loss_arm, self.s10_loss_mode)
            st.loss.start(d, ctx)
        if st.guard is None and self.s10_touch_k > 0.0:
            st.guard = self._s10_make_guard(ind)
            st.guard.start(d, ctx)

    @staticmethod
    def _s10_sync_entry(st: "_S10State") -> None:
        """Keep every sensor on the state's entry (the fill price can arrive
        after the first in-trade candle)."""
        for top in st.sensors():
            for s in _walk(top):
                if s.ctx is not None and s.ctx.entry != st.entry:
                    s.ctx.entry = st.entry

    def _s10_make_guard(self, ind: Optional[IndData] = None) -> Sensor:
        """The profile's guard window: touch, OR-ed with bayes and / or logit
        passes (V1-T70 / T72 / T75)."""
        parts: List[Sensor] = [TouchSensor(self.s10_touch_k, S10_TOUCH_FALLBACK_PIPS)]
        if self.s10_touch_bayes_hi > 0.0:
            parts.append(BayesSensor(self.s10_touch_bayes_method, self.s10_touch_bayes_kappa,
                                     hi=self.s10_touch_bayes_hi))
        if self.s10_touch_logit_w != 0.0:
            parts.append(LogitSensor(self.s10_touch_bayes_method, self.s10_logit_w(ind),
                                     hi=S10_TOUCH_LOGIT_HI))
        s = parts[0] if len(parts) == 1 else AnyOf(*parts)
        return GuardWindow(s, self.s10_touch_n)

    def s10_logit_w(self, ind: Optional[IndData] = None) -> float:
        """The logit weight: the profile's, or min(1, 30 / TF minutes) for auto."""
        if self.s10_touch_logit_w != LOGIT_W_AUTO:
            return self.s10_touch_logit_w
        try:
            tf = int(getattr(ind, "period", 60) or 60) / 60.0
        except (TypeError, ValueError):
            tf = 1.0
        return logit_w_for_tf(tf)

    @staticmethod
    def _s10_vref(ind: IndData) -> float:
        try:
            tv = list(ind.tick_volume)[-(S10_TOUCH_BAYES_VREF_BARS + 1):-1]
            return sum(tv) / len(tv) if tv else float("nan")
        except (TypeError, AttributeError):
            return float("nan")

    def _s10_adopt(self, sid: int, side: SIG, entry_price: float,
                   new_trade: bool) -> Optional["_S10State"]:
        """Take the stashed state back for the same position: same side, and
        the same fill price when it is known (within 0.1 pip); with an
        unknown fill price only when this cycle is not a fresh entry. The
        stash is consumed either way."""
        old = self._s10_stash.pop(sid, None)
        if old is None or old.side != side:
            return None
        if entry_price == entry_price:
            tol = 0.1 * (old.pip if old.pip == old.pip and old.pip > 0 else 0.0)
            if old.entry != old.entry or abs(old.entry - entry_price) > tol + 1e-12:
                return None
        elif new_trade:
            return None
        return old

    # ---- Strategy_10 persistence hooks (no I/O here; CTraderApp owns the file)
    def s10_snapshot(self) -> Dict[str, Dict[str, Any]]:
        """JSON-ready open-position states, keyed by symbol id (str)."""
        out: Dict[str, Dict[str, Any]] = {}
        for sid, st in self._s10.items():
            if st.peak == float("-inf") or st.entry != st.entry:
                continue
            out[str(sid)] = st.to_dict()
        return out

    def s10_load(self, records: Dict[str, Dict[str, Any]]) -> int:
        """Stash states saved by s10_snapshot (startup). Each one is adopted
        only by a matching live position (_s10_adopt). Returns the count."""
        n = 0
        for key, rec in (records or {}).items():
            try:
                self._s10_stash[int(key)] = _S10State.from_dict(rec)
                n += 1
            except (KeyError, TypeError, ValueError):
                continue
        return n

    def s10_observe(self, symbol_id: int, bars: Iterable[Tuple[datetime, float]]) -> int:
        """Raise the peak with closed bars (time, close) newer than the
        state's last bar (bars missed while disconnected or stopped). Acts
        on the live state, else the stash. Returns the number of bars used."""
        sid = int(symbol_id)
        st = self._s10.get(sid) or self._s10_stash.get(sid)
        if (st is None or st.last_time is None or st.entry != st.entry
                or not (st.pip == st.pip and st.pip > 0)):
            return 0
        d = 1.0 if st.side == SIG.BUY else -1.0
        n = 0
        for t, c in bars:
            if t is None or t <= st.last_time or c != c:
                continue
            st.peak = max(st.peak, d * (float(c) - st.entry) / st.pip)
            flat = CandleInput(float(c), float(c), float(c), float(c), st.pip)
            self._s10_sync_entry(st)
            for s in st.sensors():           # missed candles: closes only (flat candle)
                s.observe(flat)
            st.last_time = t
            n += 1
        return n

    def _close_slope(self, ind: IndData) -> float:
        """ima<close_slope_ma> slope of the closed bar in pips per bar."""
        try:
            pip = resolve_pip(getattr(ind, "pip_size", 0.0), getattr(ind, "point", 0.0))
            s = getattr(ind, f"ima{self.close_slope_ma}")
            k = self.close_slope_span
            return (float(mql_at(s, 1)) - float(mql_at(s, 1 + k))) / k / pip
        except (IndexError, TypeError, ValueError, ZeroDivisionError, AttributeError):
            return float("nan")

    def run_strategy(
        self,
        n: int,
        t_sig: T_SIG,
        total_trade_profits: float = 0.0,
        *,
        symbol_id: int = 0,
        position_side: Optional[SIG] = None,
        open_pips: float = float("nan"),
    ) -> SIG:
        dispatch = {
            1: self.strategy_1,
            2: self.strategy_2,
            3: self.strategy_3,
            4: self.strategy_4,
            5: self.strategy_5,
            6: self.strategy_6,
            7: self.strategy_7,
            8: self.strategy_8,
            9: self.strategy_9,
            10: self.strategy_10,
        }
        fn = dispatch.get(int(n), self.strategy_1)
        if n == 1:
            return fn(t_sig)
        if n == 6:
            return fn(t_sig, total_trade_profits, symbol_id=symbol_id)
        if n == 8:
            return fn(t_sig, total_trade_profits, position_side=position_side)
        if n == 10:
            return fn(t_sig, total_trade_profits, symbol_id=symbol_id,
                      position_side=position_side, open_pips=open_pips)
        return fn(t_sig, total_trade_profits)

    # -------------------------------------------------------------- strategies
    def strategy_1(self, t_sig: T_SIG) -> SIG:
        """
        micWave strategy (CStrategies.Strategy_1).

        BUY/SELL when fsig5 == fsig30 == microWaveSIG and directional.
        Else CLOSE.
        """
        if (
            t_sig.fsig5 == t_sig.fsig30
            and t_sig.fsig30 == t_sig.micro_wave_sig
            and t_sig.fsig30 in (SIG.BUY, SIG.SELL)
        ):
            return t_sig.fsig30
        return SIG.CLOSE

    Strategy_1 = strategy_1

    def strategy_2(self, t_sig: T_SIG, total_trade_profits: float = 0.0) -> SIG:
        """
        baseSlope strategy — close when baseSlope != CLOSE path
        (CStrategies.Strategy_2).
        """
        if t_sig.base_slope_sig != SIG.CLOSE and t_sig.fast_sig == SIG.HOLD:
            return SIG.CLOSE
        if (
            t_sig.base_slope_sig == SIG.CLOSE
            and total_trade_profits >= self.profit_close_threshold
        ):
            return SIG.CLOSE
        if (
            t_sig.fsig5 == t_sig.fsig30
            and t_sig.fsig30 == t_sig.fast_sig
            and t_sig.fsig30 in (SIG.BUY, SIG.SELL)
            and t_sig.fsig30 == t_sig.base_slope_sig
        ):
            return t_sig.fsig30
        return SIG.NOSIG

    Strategy_2 = strategy_2

    def strategy_3(self, t_sig: T_SIG, total_trade_profits: float = 0.0) -> SIG:
        """
        baseSlope strategy — close when baseSlope == CLOSE
        (CStrategies.Strategy_3).
        """
        if t_sig.base_slope_sig == SIG.CLOSE and t_sig.fast_sig == SIG.HOLD:
            return SIG.CLOSE
        if (
            t_sig.base_slope_sig == SIG.CLOSE
            and total_trade_profits >= self.profit_close_threshold
        ):
            return SIG.CLOSE
        if (
            t_sig.fsig5 == t_sig.fsig30
            and t_sig.fsig30 == t_sig.fast_sig
            and t_sig.fsig30 in (SIG.BUY, SIG.SELL)
            and t_sig.fsig30 == t_sig.base_slope_sig
        ):
            return t_sig.fsig30
        return SIG.NOSIG

    Strategy_3 = strategy_3

    def strategy_4(self, t_sig: T_SIG, total_trade_profits: float = 0.0) -> SIG:
        """
        slope30 strategy (CStrategies.Strategy_4).
        """
        if t_sig.slope30_sig == SIG.CLOSE and t_sig.fast_sig == SIG.HOLD:
            return SIG.CLOSE
        if (
            t_sig.slope30_sig == SIG.CLOSE
            and total_trade_profits >= self.profit_close_threshold
        ):
            return SIG.CLOSE
        if t_sig.slope30_sig in (SIG.BUY, SIG.SELL):
            return t_sig.slope30_sig
        return SIG.NOSIG

    Strategy_4 = strategy_4

    def strategy_5(self, t_sig: T_SIG, total_trade_profits: float = 0.0) -> SIG:
        """
        slope30 + profit-exit strategy (CStrategies.Strategy_5).

        - CLOSE when slope30_sig is CLOSE (any fast_sig).
        - CLOSE when total_trade_profits >= profit_close_threshold (any slope).
        - BUY/SELL when slope30_sig is directional.
        - Else NOSIG.
        """
        if t_sig.slope30_sig == SIG.CLOSE:
            return SIG.CLOSE
        if total_trade_profits >= self.profit_close_threshold:
            return SIG.CLOSE
        if t_sig.slope30_sig in (SIG.BUY, SIG.SELL):
            return t_sig.slope30_sig
        return SIG.NOSIG

    Strategy_5 = strategy_5

    def strategy_6(
        self,
        t_sig: T_SIG,
        total_trade_profits: float = 0.0,
        *,
        symbol_id: int = 0,
    ) -> SIG:
        """
        MQ4 live path — HSIG::initSIG "baseSlopeSIG Strategy"
        → setSIGForStrategy_v3 → SanStrategies::dominantSIG (code_base_v98).

        Composite (compositeSIG_1 / composite_CloseSIG_1):
          - baseSlope != CLOSE and fastSIG == HOLD        → close
          - baseSlope == CLOSE and avg PnL >= threshold   → close (2.0)
          - baseSlope BUY/SELL                            → open baseSlope
            (no fsig alignment gate, unlike Strategy_2/3)
          - otherwise                                     → unchanged
        setSIGForStrategy_v3: close wins, else directional open, else unchanged.
        dominantSIG: SIDEWAYS > CLOSE > directional open > NOSIG.

        Sticky state: in MQ4 the HSIG object lives for the EA's lifetime and
        baseInit() only runs in its constructor, so when no branch matches the
        previous composite / open / close values persist. Kept per symbol here.

        Executor maps the result like imaSt3 + OnEntryExit_3: CLOSE or a signal
        opposite the position closes; directional while flat opens.

        Intentional deviations: evaluated once per closed bar (MQ4: every tick);
        avg PnL is the multi-asset label average (TASK 7) rather than MQ4's
        per-symbol sum / OrdersTotal(); single position, no pyramid (TASK 2).
        """
        st = self._hsig_state.setdefault(int(symbol_id), _HSigState())
        base = t_sig.base_slope_sig

        # HSIG::initSIG — baseSlopeSIG Strategy (composite)
        if base != SIG.CLOSE and t_sig.fast_sig == SIG.HOLD:
            st.composite_open, st.composite_close = SIG.NOSIG, SIG.CLOSE
        elif base == SIG.CLOSE and total_trade_profits >= self.mq4_profit_close_threshold:
            st.composite_open, st.composite_close = SIG.NOSIG, SIG.CLOSE
        elif base in (SIG.BUY, SIG.SELL):
            st.composite_open, st.composite_close = base, SIG.NOSIG

        # HSIG::setSIGForStrategy_v3
        if st.composite_close == SIG.CLOSE:
            st.open_sig, st.close_sig = SIG.NOSIG, SIG.CLOSE
        elif st.composite_open in (SIG.BUY, SIG.SELL):
            st.open_sig, st.close_sig = st.composite_open, SIG.NOSIG

        # SanStrategies::dominantSIG
        if st.open_sig == SIG.SIDEWAYS:
            return SIG.SIDEWAYS
        if st.close_sig == SIG.CLOSE:
            return SIG.CLOSE
        if st.open_sig in (SIG.BUY, SIG.SELL):
            return st.open_sig
        return SIG.NOSIG

    Strategy_6 = strategy_6

    def strategy_7(self, t_sig: T_SIG, total_trade_profits: float = 0.0) -> SIG:
        """
        Clean baseSlope strategy on kinetic_acceleration_sig_v1 (TASK 3).

          - base v1 SIDEWAYS (flat)                         → CLOSE, always
          - base v1 CLOSE (deceleration), avg PnL >= thr    → CLOSE
          - base v1 BUY/SELL (convex, trending)             → BUY/SELL
          - otherwise                                       → NOSIG (hold)

        Stateless: NOSIG already means "hold" in the executor, so no sticky
        HSIG state is needed. Deliberately drops Strategy_6's
        "fastSIG == HOLD → close" branch, which chattered on any fsig5/14/30
        disagreement. A losing trade in a decelerating (not flat) market is
        held until the market goes flat or base v1 turns opposite.
        """
        base = t_sig.base_slope_sig_v2
        if base == SIG.SIDEWAYS:
            return SIG.CLOSE
        if base == SIG.CLOSE:
            if total_trade_profits >= self.decel_profit_close_threshold:
                return SIG.CLOSE
            return SIG.NOSIG
        if base in (SIG.BUY, SIG.SELL):
            return base
        return SIG.NOSIG

    Strategy_7 = strategy_7

    def strategy_8(
        self,
        t_sig: T_SIG,
        total_trade_profits: float = 0.0,
        *,
        position_side: Optional[SIG] = None,
    ) -> SIG:
        """
        Peak/trough strategy on peak_trough_sig (V1-T29/T30/T44/T46).

          - BUY / SELL                                     → BUY / SELL
          - CLOSE (candle: bodies agree against the trend;
            swing: trend broken, no opposite structure yet)
            or SIDEWAYS (structure / peaks: flat or conflicting) → CLOSE
          - otherwise (warm-up, peaks / troughs disagree, NOSIG) → NOSIG (hold)

        Default pt_mode="candle" (V1-T46, peak_trough_sig_v2): enters when
        t-1's body top and bottom both beat the last five candles' (weighted)
        in the ima14 trend direction; exits when they both lose against it
        or on an opposite signal. pt_mode="swing" (V1-T44) / "structure"
        (V1-T31) / "peaks" (V1-T29) are selectable.
        Regime gate (V1-T54, any pt_mode): CStrategies(regime_gate=
        "consensus" | "lens:<name>[+lens:<name>]") blocks a flat book's
        BUY / SELL unless the selected regime verdicts equal that side.
        Default "off". Exits are never gated.
        CStrategies(s8_candle_close=False) drops the candle CLOSE exit
        (hold until an opposite BUY / SELL; replay variant "S8 candle opp").
        Entry gate (V1-T47, candle only): with no open position
        (``position_side`` not BUY / SELL), BUY / SELL pass only when both
        pt2 scores are >= s8_min_score (default 0.6) in that direction,
        else NOSIG. With a position the signal passes unchanged, so a weak
        opposite agreement still closes and a same-side one is a no-op.

        No state here (the swing regime lives in SanSignals). An opposite
        signal closes via the executor policy (no reversal in the same
        cycle). ``total_trade_profits`` is unused (no PnL gate) and kept for
        the shared dispatch signature.
        """
        _ = total_trade_profits
        pt = t_sig.peak_trough_sig
        if (pt == SIG.CLOSE and not self.s8_candle_close
                and t_sig.peak_trough_mode == "candle"):
            return SIG.NOSIG
        if pt in (SIG.SIDEWAYS, SIG.CLOSE):
            return SIG.CLOSE
        if (pt in (SIG.BUY, SIG.SELL) and t_sig.peak_trough_mode == "candle"
                and self.s8_min_score > 0.0
                and position_side not in (SIG.BUY, SIG.SELL)
                and not self._s8_strong(t_sig, pt)):
            return SIG.NOSIG
        if (pt in (SIG.BUY, SIG.SELL) and self.regime_gate
                and position_side not in (SIG.BUY, SIG.SELL)
                and not self.regime_allows(t_sig, pt)):
            return SIG.NOSIG                 # V1-T54: entry blocked by the regime gate
        if pt in (SIG.BUY, SIG.SELL):
            return pt
        return SIG.NOSIG

    Strategy_8 = strategy_8

    @staticmethod
    def _parse_regime_gate(gate: str) -> tuple:
        g = (gate or "off").strip()
        if g == "off":
            return ()
        if g == "consensus":
            return ("consensus",)
        parts = tuple(p.strip() for p in g.split("+"))
        if not parts or not all(p.startswith("lens:") and len(p) > 5 for p in parts):
            raise ValueError('regime_gate must be "off", "consensus" or "lens:<name>[+lens:<name>…]"')
        return parts

    def regime_allows(self, t_sig: T_SIG, side: SIG) -> bool:
        """True when every verdict selected by regime_gate equals ``side``
        (always True with the gate off). Shared by strategies (V1-T54)."""
        if not self.regime_gate:
            return True
        for g in self.regime_gate:
            if g == "consensus":
                state = getattr(t_sig, "market_regime", SIG.NOSIG)
            else:
                v = t_sig.regime.views.get(g[5:]) if getattr(t_sig, "regime", None) else None
                state = v.state if v is not None else SIG.NOSIG
            if state != side:
                return False
        return True

    def _s8_strong(self, t_sig: T_SIG, side: SIG) -> bool:
        """Both peak_trough_sig_v2 scores >= s8_min_score toward ``side``."""
        d = 1.0 if side == SIG.BUY else -1.0
        p, t = t_sig.pt2_data.val1, t_sig.pt2_data.val2
        if p != p or t != t:
            return False
        return min(d * p, d * t) >= self.s8_min_score - 1e-12

    def strategy_9(self, t_sig: T_SIG, total_trade_profits: float = 0.0) -> SIG:
        """
        Kinetic v2 strategy on base_slope_sig_v2 (V1-T32, TASKS.txt TASK 9).

          - v2 SIDEWAYS (dead) or CLOSE (stalled / decelerating) → CLOSE
          - v2 BUY / SELL (tail accelerating past history)      → that side
          - otherwise (dead band, steady trend, NOSIG)           → NOSIG (hold)

        Stateless, no PnL gate: Strategy_7's "hold losers on deceleration"
        gate made v1 slow to exit; v2's stall dead band already absorbs the
        noise the gate was hiding. ``total_trade_profits`` is unused and kept
        for the shared dispatch signature.
        """
        _ = total_trade_profits
        v2 = t_sig.base_slope_sig_v2
        if v2 in (SIG.SIDEWAYS, SIG.CLOSE):
            return SIG.CLOSE
        if v2 in (SIG.BUY, SIG.SELL):
            return v2
        return SIG.NOSIG

    Strategy_9 = strategy_9

    def strategy_10(
        self,
        t_sig: T_SIG,
        total_trade_profits: float = 0.0,
        *,
        symbol_id: int = 0,
        position_side: Optional[SIG] = None,
        open_pips: float = float("nan"),
    ) -> SIG:
        """
        Profit-guard strategy (V1-T61, TASKS.txt TASK 36 "exit strategy 3").

        Flat (or side unknown): Strategy_8's entry — peak_trough_sig BUY /
        SELL past the s8_min_score gate (and the regime gate if set) →
        that side, else NOSIG (no CLOSE while flat).

        In a position, with ``open_pips`` = open profit in pips at the last
        closed bar and peak = the highest such value since entry:
          1. close_on_profit_percentage_sig(open_pips, peak) CLOSE → CLOSE
             (keep 95 % of the peak once armed; any phase)
          2. peak < s10_guard_pips (guard phase)                 → NOSIG:
             the signal's CLOSE / SIDEWAYS / opposite are ignored
          3. past the guard: peak_trough CLOSE / SIDEWAYS or the opposite
             side → CLOSE
          4. otherwise → NOSIG (hold)
        No loss exit: a trade that never reaches the retention arm level
        (≈ 2.8 pips) is held until it does. Unknown ``open_pips`` (NaN)
        → NOSIG. ``total_trade_profits`` (avg USD) is unused. The last
        decision is kept in last_s10[symbol_id] (phase, peak, reason).

        Note: peak and profit are sampled at bar closes, not ticks (MQ4
        sampled every tick), so the 95 % retention reads one pullback bar.
        """
        _ = total_trade_profits
        pt = t_sig.peak_trough_sig
        if position_side not in (SIG.BUY, SIG.SELL):
            if pt not in (SIG.BUY, SIG.SELL):
                return SIG.NOSIG
            if (t_sig.peak_trough_mode == "candle" and self.s8_min_score > 0.0
                    and not self._s8_strong(t_sig, pt)):
                return SIG.NOSIG
            if self.regime_gate and not self.regime_allows(t_sig, pt):
                return SIG.NOSIG
            return pt
        st = self._s10.get(int(symbol_id))
        if st is None or open_pips != open_pips:
            return SIG.NOSIG
        st.curr = float(open_pips)
        st.peak = max(st.peak, st.curr)
        st.bars += 1
        self.last_s10[int(symbol_id)] = st
        if st.profit is not None and st.profit.verdict == Verdict.CLOSE:
            st.reason = "retention"          # profit sensor (closeOnProfitPercentageSIG)
            return SIG.CLOSE
        opposite = SIG.SELL if position_side == SIG.BUY else SIG.BUY
        if st.peak >= self.s10_guard_pips and pt in (SIG.CLOSE, SIG.SIDEWAYS, opposite):
            st.reason = f"signal {pt.name}"
            return SIG.CLOSE
        if st.loss is not None and st.loss.verdict == Verdict.FAIL:
            st.reason = "loss"               # loss sensor (closeOnLossPercentageSIG)
            return SIG.CLOSE
        if st.guard is not None and st.guard.verdict == Verdict.FAIL:
            st.reason = "touch_fail"         # loss sensor: no pass within the window
            return SIG.CLOSE
        st.reason = "guard" if st.peak < self.s10_guard_pips else "hold"
        return SIG.NOSIG

    Strategy_10 = strategy_10

    def s10_close_reason(self, symbol_id: int) -> Optional[str]:
        """Journal reason for a Strategy_10 CLOSE on this bar (None if not)."""
        st = self.last_s10.get(int(symbol_id))
        if st is None or st.reason in ("guard", "hold", ""):
            return None
        extra = ""
        if st.reason == "touch_fail" and st.guard is not None:
            extra = f", no pass in {st.guard.bars} bars"
            for s in _walk(st.guard):
                if isinstance(s, TouchSensor):
                    extra += f", touch {s.thr:.2f}p (best {s.best:+.2f}p)"
                elif isinstance(s, BayesSensor):
                    extra += f", posterior {s.post:.2f} < {s.hi:g}"
        return (f"CLOSE (s10 {st.reason}: {st.curr:+.1f}p, peak {st.peak:+.1f}p, "
                f"guard {self.s10_guard_pips:g}p{extra})")

    def reset_state(self, symbol_id: Optional[int] = None) -> None:
        """Clear Strategy_6 sticky state and the v1 flat regime (Strategy_7)
        for one symbol, or all — MQ4 baseInit()."""
        if symbol_id is None:
            self._hsig_state.clear()
            self._s10.clear()
            self._s10_pending_entry.clear()
            self._s10_stash.clear()
        else:
            self._hsig_state.pop(int(symbol_id), None)
            self._s10.pop(int(symbol_id), None)
            self._s10_pending_entry.pop(int(symbol_id), None)
            self._s10_stash.pop(int(symbol_id), None)
        self.signals.reset_state(symbol_id)


def _walk(s: Sensor):
    """A sensor and all its children."""
    yield s
    for c in getattr(s, "children", []):
        yield from _walk(c)
    if hasattr(s, "sensor"):
        yield from _walk(s.sensor)


@dataclass
class _S10State:
    """Strategy_10 per-symbol open-position state (V1-T61)."""

    side: SIG
    entry: float = float("nan")
    curr: float = float("nan")
    peak: float = float("-inf")
    bars: int = 0
    reason: str = ""
    pip: float = float("nan")
    last_time: Optional[datetime] = None     # last closed bar folded into peak
    guard: Optional[Sensor] = None           # guard window (V1-T70/T72/T73 sensors)
    profit: Optional[Sensor] = None          # profit retention sensor (V1-T74)
    loss: Optional[Sensor] = None            # loss deepening sensor (V1-T74, opt-in)

    def sensors(self) -> List[Sensor]:
        return [s for s in (self.profit, self.loss, self.guard) if s is not None]

    @property
    def touched(self) -> bool:
        return self.guard is not None and self.guard.verdict == Verdict.PASS

    def to_dict(self) -> Dict[str, Any]:
        return {"side": self.side.name, "entry": self.entry, "peak": self.peak,
                "bars": self.bars, "pip": self.pip,
                "last_time": self.last_time.isoformat() if self.last_time else None,
                "guard": self.guard.to_dict() if self.guard is not None else None,
                "profit": self.profit.to_dict() if self.profit is not None else None,
                "loss": self.loss.to_dict() if self.loss is not None else None}

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "_S10State":
        side = SIG[d["side"]]
        if side not in (SIG.BUY, SIG.SELL):
            raise ValueError("side")
        lt = d.get("last_time")
        return cls(side=side, entry=float(d["entry"]), peak=float(d["peak"]),
                   bars=int(d.get("bars", 0)), pip=float(d.get("pip", float("nan"))),
                   last_time=datetime.fromisoformat(lt) if lt else None,
                   guard=sensor_from_dict(d["guard"]) if d.get("guard") else None,
                   profit=sensor_from_dict(d["profit"]) if d.get("profit") else None,
                   loss=sensor_from_dict(d["loss"]) if d.get("loss") else None)


@dataclass
class _HSigState:
    """Per-symbol mirror of the HSIG members Strategy_6 reads/writes."""

    composite_open: SIG = SIG.NOSIG   # compositeSIG_1
    composite_close: SIG = SIG.NOSIG  # composite_CloseSIG_1
    open_sig: SIG = SIG.NOSIG         # HSIG.openSIG
    close_sig: SIG = SIG.NOSIG        # HSIG.closeSIG

def trail_exit(
    side: SIG,
    entry_price: float,
    best: float,
    close: float,
    atr: float,
    activate_atr: float = S8_TRAIL_ACTIVATE_ATR,
    trail_atr: float = S8_TRAIL_ATR,
) -> bool:
    """True when an armed ATR trail is hit (V1-T38).

    ``best`` is the highest high (BUY) / lowest low (SELL) since entry. The
    trail arms once best is ``activate_atr`` ATRs in profit and fires when
    ``close`` is ``trail_atr`` ATRs back from best. NaN inputs → False.
    """
    if side not in (SIG.BUY, SIG.SELL) or not (atr > 0.0):
        return False
    if not (entry_price == entry_price and best == best and close == close):
        return False
    s = 1.0 if side == SIG.BUY else -1.0
    return s * (best - entry_price) >= activate_atr * atr and s * (best - close) >= trail_atr * atr


@dataclass
class _Trail:
    side: SIG
    entry_price: float
    best: float


class ProfitTrail:
    """Per-symbol ATR trailing profit lock over a strategy's output (V1-T38).

    Feed once per closed bar with the live position side. Returns the signal
    to execute: the strategy's own, CLOSE when the trail fires, or NOSIG for a
    same-side re-entry right after a trail exit.
    """

    def __init__(
        self,
        activate_atr: float = S8_TRAIL_ACTIVATE_ATR,
        trail_atr: float = S8_TRAIL_ATR,
    ) -> None:
        self.activate_atr = float(activate_atr)
        self.trail_atr = float(trail_atr)
        self._open: Dict[int, _Trail] = {}
        self._blocked: Dict[int, SIG] = {}
        self.last_fired: Dict[int, bool] = {}

    def apply(
        self,
        symbol_id: int,
        sig: SIG,
        position_side: SIG,
        *,
        entry_price: float,
        high: float,
        low: float,
        close: float,
        atr: float,
    ) -> SIG:
        """``entry_price`` <= 0 or NaN falls back to ``close`` on the first
        tracked bar (broker fill price not known yet)."""
        self.last_fired[symbol_id] = False
        blocked = self._blocked.get(symbol_id)
        if blocked is not None:
            if sig == blocked:
                sig = SIG.NOSIG
            else:
                del self._blocked[symbol_id]

        if position_side not in (SIG.BUY, SIG.SELL):
            self._open.pop(symbol_id, None)
            return sig

        tr = self._open.get(symbol_id)
        if tr is None or tr.side != position_side:
            entry = entry_price if entry_price == entry_price and entry_price > 0.0 else close
            tr = _Trail(position_side, entry, high if position_side == SIG.BUY else low)
            self._open[symbol_id] = tr
        elif position_side == SIG.BUY:
            tr.best = max(tr.best, high)
        else:
            tr.best = min(tr.best, low)

        if trail_exit(tr.side, tr.entry_price, tr.best, close, atr, self.activate_atr, self.trail_atr):
            self._open.pop(symbol_id, None)
            self._blocked[symbol_id] = tr.side
            self.last_fired[symbol_id] = True
            return SIG.CLOSE
        return sig

    def observe(self, symbol_id: int, highs: Sequence[float], lows: Sequence[float]) -> None:
        """Extend an open trail's best price with bars it did not see (e.g.
        bars reloaded after a host sleep). No-op when nothing is tracked."""
        tr = self._open.get(symbol_id)
        if tr is None:
            return
        vals = [v for v in (highs if tr.side == SIG.BUY else lows) if v == v]
        if vals:
            tr.best = max(tr.best, max(vals)) if tr.side == SIG.BUY else min(tr.best, min(vals))

    def reset(self, symbol_id: Optional[int] = None) -> None:
        if symbol_id is None:
            self._open.clear()
            self._blocked.clear()
            self.last_fired.clear()
        else:
            self._open.pop(symbol_id, None)
            self._blocked.pop(symbol_id, None)
            self.last_fired.pop(symbol_id, None)
