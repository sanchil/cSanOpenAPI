"""
Exit ensemble (V1-T194; user, 2026-12-23; not MQ4). ml layer: a small model stacked on other metrics.

"Every tiny micro advantage is a push out of the random coin toss zone. On its own may be weak .. but with
several weak insights a strong ensemble for an EXIT may be designed."

Eight weak exit layers, each a 0/1 reading per in-trade bar, all profit-gated (a layer may fire only while the
trade's unrealised gain at the close is above the cost: no loss close), combined into one EXIT / HOLD reading:

  ds          double slope (capp.physics.double_slope, V1-T189) weakening or against the trade, pair scaled to the
              base horizon (slow = base_hours of bars, fast = 2/3 of it, 5-bar slopes / ATR); k bars in a row
  retention   profit retention in ATR: the peak reached arm × ATR and the gain fell to keep × peak
  heartbeat   slope heartbeat (V1-T149: SMMA 5, gap-2 slopes, N 20, m 10): P(beat on the trade's side) < p; k in a row
  coherence   bad correlation (capp.physics.correlation, V1-T151): coherence < thr; k in a row
  rsi_fade    RSI 21 (weighted price) on the trade's side peaked >= hi since entry and is back <= lo
  trend       trend state (capp.physics.trend_health.hold_or_exit, V1-T191) says EXIT; k in a row
  sdpeak_leg  at a confirmed SD(CP) peak (capp.physics.breath.breath_pivots, 10 %), the 12-bar move is more than
              leg × ATR against the trade (V1-T193 follow-up 2)
  inflection  InflectionTurn (capp.physics.inflection, V1-T135): a turn just past against the trade,
              p_recent >= p; k in a row (≈ 0.15 ms a bar; ``slow=False`` drops it)

Combiners (ExitEnsemble.method):
  vote        exit when at least k of the members fire (V1-T194: k 2 beat the 8 h rule's exit in 7 / 10 cells)
  weighted    exit when Σ w_i · fire_i >= theta (w = each member's gain over a matched random exit on train)
  logit       logistic on each member's fire and 'fired in the last 5 bars' → P(holding to the base exit pays);
              exit when P < theta
  The first firing bar of a trade is its exit (decided at the close, filled at the next open). An OR of the layers
  is the vote with k 1: it adds nothing past the first layer (the first to fire cuts the trade).

What is fitted where: the layer variants, members, weights and theta come from the train years of one base
strategy's trades, judged against a matched random exit (tools/exit_bench.py Bench, L6); the logistic is fitted
here (``fit_logit``). Defaults below = the variants picked most often on the 8 h rule's trades (USDJPY / EURUSD
M1–H1, V1-T194) and vote k 2 over all eight.

Use:
  offline   br = bar_readings(o, h, l, c, tf_minutes); rows = trade_rows(trades, n)
            F = layer_fires(br, rows, o, c, cost); ens.exits(F) → bool per row
  live      ens.reading(o, h, l, c, tf_minutes, side, entry_index, cost) → ExitEnsembleReading for the newest bar
Prices in pips (pips rule); bars oldest → newest, closed bars only. Not wired.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

LAYERS: Tuple[str, ...] = ("ds", "retention", "heartbeat", "coherence", "rsi_fade", "trend", "sdpeak_leg", "inflection")

DEFAULT_VARIANTS: Dict[str, Dict[str, float]] = {      # most frequent train picks on the 8 h rule (V1-T194)
    "ds": dict(k=3),
    "retention": dict(arm=1.0, keep=0.7),
    "heartbeat": dict(p=0.2, k=5),
    "coherence": dict(thr=0.4, k=1),
    "rsi_fade": dict(hi=65.0, lo=55.0),
    "trend": dict(k=3),
    "sdpeak_leg": dict(leg=0.25),
    "inflection": dict(p=0.3, k=1),
}

EXIT, HOLD = 1, 0


# ------------------------------------------------------------------ helpers
def _smma(x: np.ndarray, p: int) -> np.ndarray:
    return pd.Series(x).ewm(alpha=1.0 / p, adjust=False).mean().to_numpy()


def _slope(ma: np.ndarray, bars: int) -> np.ndarray:
    g = bars - 1
    s = np.full(ma.size, np.nan)
    s[g:] = (ma[g:] - ma[:-g]) / g
    return s


def _atr21(h: np.ndarray, l: np.ndarray, c: np.ndarray) -> np.ndarray:
    pc = np.r_[np.nan, c[:-1]]
    tr = np.nanmax(np.c_[h - l, np.abs(h - pc), np.abs(l - pc)], axis=1)
    a = pd.Series(tr).rolling(21).mean().to_numpy(copy=True)
    a[~(a > 0)] = np.nan
    return a


def base_slow(tf_minutes: float, base_hours: float = 8.0) -> int:
    """Bars in base_hours (the 8 h rule's slow SMMA)."""
    return max(2, round(base_hours * 60 / tf_minutes))


# ------------------------------------------------------------------ market readings (per bar)
@dataclass
class BarReadings:
    """Per-bar inputs of the layers (arrays of the bar count n)."""
    atr: np.ndarray
    ds_state: np.ndarray       # double-slope state (capp.physics.double_slope)
    ds_slow: np.ndarray        # the slow slope (sign = its side)
    hb_pup: np.ndarray         # heartbeat P(beat up)
    coherence: np.ndarray
    rsi: np.ndarray
    trend_dir: np.ndarray      # trend_health state direction / strength / health
    trend_strength: np.ndarray
    trend_health: np.ndarray
    peak_conf: np.ndarray      # bool: an SD(CP) peak is confirmed at this bar
    p_recent: np.ndarray       # InflectionTurn (NaN where not computed)
    turn_side: np.ndarray


def bar_readings(o: Sequence[float], h: Sequence[float], l: Sequence[float], c: Sequence[float], tf_minutes: float,
                 base_hours: float = 8.0, slow: bool = True, idx: Optional[np.ndarray] = None,
                 lookback: int = 300) -> BarReadings:
    """All per-bar readings. ``idx``: bars where InflectionTurn is needed (default all; it is the slow one)."""
    from scipy.stats import norm
    from csys.cindicators import adx_bundle, applied_price, rsi, stddev, stochastic
    from capp.physics.breath import breath_pivots
    from capp.physics.correlation import coherence_series, correlation_pairs, indicator_panel
    from capp.physics.double_slope import classify
    from capp.physics.trend_health import trend_reading

    o, h, l, c = (np.asarray(x, float) for x in (o, h, l, c))
    n = c.size
    atr = _atr21(h, l, c)
    pb = base_slow(tf_minutes, base_hours)
    fast = max(1, round(pb * 2 / 3))
    a_ = _slope(_smma(c, fast), 5) / atr
    s_ = _slope(_smma(c, pb), 5) / atr
    _, _, st = classify(a_, s_, 0.1, 0.05)
    # heartbeat (V1-T149)
    ma = _smma(c, 5)
    hs = np.full(n, np.nan); hs[2:] = (ma[2:] - ma[:-2]) / 2
    ser = pd.Series(hs); N, m = 20, 10
    base = ser.rolling(N).mean().to_numpy(); sd = ser.rolling(N).std(ddof=1).to_numpy()
    se = sd / math.sqrt(m) * math.sqrt((N - m) / (N - 1))
    with np.errstate(invalid="ignore", divide="ignore"):
        pup = np.where(se > 0, norm.cdf(base / se), np.where(base > 0, 1.0, 0.0))
    coh = coherence_series(correlation_pairs(indicator_panel(o, h, l, c, 1.0)))
    H, L, C, O = list(h), list(l), list(c), list(o)
    r = np.asarray(rsi(applied_price(C, H, L, O, "weighted"), 21, size=n), float)
    tr = trend_reading(o, h, l, c, tf_minutes)
    sdc = np.asarray(stddev(C, 21, size=n, ma_method="ema"), float)
    peak = np.zeros(n, bool)
    for _e, kd, cf in breath_pivots(sdc, 0.10):
        if kd == -1:
            peak[cf] = True
    prec = np.full(n, np.nan); tside = np.zeros(n)
    if slow:
        from capp.physics.inflection import inflection_turn
        ab = adx_bundle(H, L, C, 14, size=n)
        cols = [c, sdc, np.asarray(stddev(O, 21, size=n, ma_method="ema"), float), atr,
                np.asarray(stochastic(H, L, C, 5, 3, 3, size=n)[0], float), r,
                np.asarray(ab["adx"], float), np.asarray(ab["di_plus"], float), np.asarray(ab["di_minus"], float)]
        for t in (np.arange(n) if idx is None else np.unique(idx)):
            if t < lookback:
                continue
            sl = slice(t - lookback + 1, t + 1)
            it = inflection_turn(*[x[sl] for x in cols], model="v1")  # V1-T194 layer was tuned on v1
            prec[t], tside[t] = it.p_recent, it.turn_side
    return BarReadings(atr, st, s_, pup, np.asarray(coh, float), r, tr.state.direction, tr.strength.strength,
                       tr.health.health, peak, prec, tside)


# ------------------------------------------------------------------ trade rows
@dataclass
class TradeRows:
    """One row per in-trade decision bar (entry fill bar e .. exit fill bar x − 2), trades in order."""
    T: np.ndarray       # bar index of the row (decision at its close)
    tid: np.ndarray     # trade number
    side: np.ndarray    # +1 / −1
    entry: np.ndarray   # entry fill bar (filled at its open)
    first: np.ndarray   # first row of its trade


def trade_rows(trades: Sequence[Tuple[int, int, int]]) -> TradeRows:
    """trades: (entry fill bar, exit fill bar, side)."""
    T, tid = [], []
    for i, (e, x, s) in enumerate(trades):
        ts = np.arange(e, x - 1); T.append(ts); tid.append(np.full(ts.size, i))
    T = np.concatenate(T) if T else np.zeros(0, int)
    tid = np.concatenate(tid) if tid else np.zeros(0, int)
    E = np.array([t[0] for t in trades], int); S = np.array([t[2] for t in trades], int)
    return TradeRows(T, tid, S[tid] if T.size else np.zeros(0, int), E[tid] if T.size else np.zeros(0, int),
                     np.r_[True, tid[1:] != tid[:-1]] if T.size else np.zeros(0, bool))


def _damp(cond: np.ndarray, first: np.ndarray, k: int) -> np.ndarray:
    if k <= 1:
        return cond
    g = np.cumsum(~cond | first)
    return pd.Series(cond.astype(int)).groupby(g).cumsum().to_numpy() >= k


def layer_fires(br: BarReadings, rows: TradeRows, o: Sequence[float], c: Sequence[float], cost: float,
                variants: Optional[Dict[str, Dict[str, float]]] = None,
                layers: Sequence[str] = LAYERS) -> Dict[str, np.ndarray]:
    """Profit-gated 0/1 reading of each layer per row; also '_up', '_peak', '_prof' (unrealised pips, running peak,
    profit gate)."""
    from capp.physics.double_slope import FLAT, WEAKENING
    from capp.physics.trend_health import EXIT as TH_EXIT, hold_or_exit
    v = {**DEFAULT_VARIANTS, **(variants or {})}
    o = np.asarray(o, float); c = np.asarray(c, float)
    T, S, E, first = rows.T, rows.side, rows.entry, rows.first
    up = S * (c[T] - o[E])
    peak = pd.Series(up).groupby(rows.tid).cummax().to_numpy()
    prof = up > cost
    a = br.atr[T]
    out: Dict[str, np.ndarray] = {}
    for nm in layers:
        p = v[nm]
        if nm == "ds":
            side_ok = S * np.sign(br.ds_slow[T])
            raw = ((br.ds_state[T] == WEAKENING) & (side_ok > 0)) | ((side_ok < 0) & (br.ds_state[T] != FLAT))
            f = _damp(raw, first, int(p["k"]))
        elif nm == "retention":
            f = (peak >= p["arm"] * a) & (up <= p["keep"] * peak)
        elif nm == "heartbeat":
            ps = np.where(S > 0, br.hb_pup[T], 1 - br.hb_pup[T])
            f = _damp(ps < p["p"], first, int(p["k"]))
        elif nm == "coherence":
            f = _damp(br.coherence[T] < p["thr"], first, int(p["k"]))
        elif nm == "rsi_fade":
            sr = 50 + S * (br.rsi[T] - 50)
            pk = pd.Series(sr).groupby(rows.tid).cummax().to_numpy()
            f = (pk >= p["hi"]) & (sr <= p["lo"])
        elif nm == "trend":
            hx = hold_or_exit(br.trend_dir[T], S, br.trend_strength[T], br.trend_health[T]) == TH_EXIT
            f = _damp(hx, first, int(p["k"]))
        elif nm == "sdpeak_leg":
            leg12 = (c[T] - c[np.maximum(T - 12, 0)]) * S / a
            f = br.peak_conf[T] & (leg12 < -p["leg"])
        elif nm == "inflection":
            with np.errstate(invalid="ignore"):
                raw = (br.p_recent[T] >= p["p"]) & (br.turn_side[T] == -S)
            f = _damp(raw, first, int(p["k"]))
        else:
            raise ValueError(f"unknown layer {nm!r}")
        out[nm] = np.asarray(f, bool) & prof
    out["_up"], out["_peak"], out["_prof"] = up, peak, prof
    return out


def _recent(cond: np.ndarray, first: np.ndarray, k: int = 5) -> np.ndarray:
    g = np.cumsum(first)
    return pd.Series(cond.astype(int)).groupby(g).rolling(k, min_periods=1).max().to_numpy() > 0


# ------------------------------------------------------------------ the model
@dataclass
class ExitEnsembleReading:
    exit: bool                 # EXIT now (at this close; fill at the next open)
    score: float               # vote count, weighted score, or P(holding pays) (logit)
    fires: Dict[str, bool]     # each member's reading
    unrealised: float          # pips at the close
    in_profit: bool


@dataclass
class ExitEnsemble:
    method: str = "vote"                      # vote | weighted | logit
    members: Tuple[str, ...] = LAYERS
    k: int = 2                                # vote
    weights: Optional[Dict[str, float]] = None  # weighted (normalised to sum 1)
    theta: float = 0.35                       # weighted: score >= theta; logit: P(hold pays) < theta
    variants: Dict[str, Dict[str, float]] = field(default_factory=lambda: {k: dict(v) for k, v in DEFAULT_VARIANTS.items()})
    base_hours: float = 8.0
    coef: Optional[List[float]] = None        # logit: 2 per member (fire, fired in the last 5 bars) + intercept

    def _X(self, F: Dict[str, np.ndarray], first: np.ndarray) -> np.ndarray:
        return np.column_stack([np.column_stack([F[m], _recent(F[m], first)]) for m in self.members]).astype(float)

    def fit_logit(self, F: Dict[str, np.ndarray], rows: TradeRows, hold_pays: np.ndarray, mask: np.ndarray,
                  quantile: Optional[float] = None) -> "ExitEnsemble":
        """Fit P(holding to the base exit pays) on the rows in ``mask`` (e.g. train years, in profit). ``quantile``
        sets theta to that quantile of P on the fitted rows."""
        from sklearn.linear_model import LogisticRegression
        X = self._X(F, rows.first)
        lr = LogisticRegression(max_iter=1000).fit(X[mask], hold_pays[mask])
        self.coef = list(lr.coef_[0]) + [float(lr.intercept_[0])]
        self.method = "logit"
        if quantile is not None:
            self.theta = float(np.quantile(self.score(F, rows)[mask], quantile))
        return self

    def score(self, F: Dict[str, np.ndarray], rows: TradeRows) -> np.ndarray:
        if self.method == "vote":
            return np.vstack([F[m] for m in self.members]).astype(int).sum(0).astype(float)
        if self.method == "weighted":
            w = self.weights or {m: 1.0 for m in self.members}
            tw = sum(max(w.get(m, 0.0), 0.0) for m in self.members) or 1.0
            return sum(max(w.get(m, 0.0), 0.0) / tw * F[m].astype(float) for m in self.members)
        if self.method == "logit":
            if self.coef is None:
                raise ValueError("logit ensemble not fitted (fit_logit)")
            z = self._X(F, rows.first) @ np.asarray(self.coef[:-1]) + self.coef[-1]
            return 1.0 / (1.0 + np.exp(-np.clip(z, -30, 30)))
        raise ValueError(f"unknown method {self.method!r}")

    def exits(self, F: Dict[str, np.ndarray], rows: TradeRows) -> np.ndarray:
        """EXIT per row (profit-gated); the first True row of a trade is its exit."""
        s = self.score(F, rows)
        if self.method == "vote":
            e = s >= self.k
        elif self.method == "weighted":
            e = s >= self.theta
        else:
            e = s < self.theta
        return e & F["_prof"]

    def reading(self, o: Sequence[float], h: Sequence[float], l: Sequence[float], c: Sequence[float],
                tf_minutes: float, side: int, entry_index: int, cost: float) -> ExitEnsembleReading:
        """Live: the reading at the newest closed bar for one open trade (entered at the open of bar entry_index).
        Recomputes the bar readings over the given history (give at least ≈ 10 days of bars for the trend layer)."""
        n = len(c)
        br = bar_readings(o, h, l, c, tf_minutes, self.base_hours, slow="inflection" in self.members,
                          idx=np.arange(entry_index, n))
        rows = trade_rows([(int(entry_index), n + 1, int(side))])
        F = layer_fires(br, rows, o, c, cost, self.variants, self.members)
        s = self.score(F, rows); ex = self.exits(F, rows)
        return ExitEnsembleReading(bool(ex[-1]), float(s[-1]), {m: bool(F[m][-1]) for m in self.members},
                                   float(F["_up"][-1]), bool(F["_prof"][-1]))


exitEnsemble = ExitEnsemble
