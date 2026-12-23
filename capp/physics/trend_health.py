"""
Trend strength, trend health and trend persistence (TASK 158 / V1-T191; not MQ4). L2: pure, causal, closed bars
oldest → newest, distances in ATR (any price unit works: every reading is a ratio or a rank).

Direction comes from the slope; these three readings describe the rest of a trend, all from information available now
(basic: closes, highs, lows; calculated: SMMAs, slopes, ATR, R²; derived: ranks, double slope, alignment):

  strength     how hard the trend pushes now                                        in [0, 1]
  health       whether the push is being kept up or is fading                       in [−1, +1]
  persistence  the probability that the trend state, as it reads now, persists      in [0, 1]
               through the next m bars (user, 2026-12-23: a probabilistic reading of the trend's present condition,
               not a prediction; it replaces the earlier name "longevity")

The question it serves (user): based on the current strength and health of this trend, do I hold the trade or exit?
``hold_or_exit`` gives that reading: EXIT when the trend is against the trade, or on its side with both strength and
health weak; HOLD while at least one of them is fine; NO_TREND when there is no trend state.

The trend (the object being measured) is the 8 h single-slope trend state (V1-T185 follow-up 9, the scale that pays on
USDJPY M1–H1): slow = SMMA of ``slow`` bars (default 8 h of bars) with a 5-bar slope bs in ATR per bar; a trend starts
when |bs| reaches the trailing 0.8 quantile of |bs| (window ``window`` bars ≈ 10 days) and lives while bs keeps its
sign and |bs| stays above 1/6 of that level. Direction d = the episode's side (0 outside a trend), age = bars since
its start.

Strength (mean of three trailing percentile ranks, so it normalises itself per pair and timeframe):
  speed      |bs|                                       how fast
  clean      efficiency ratio |c[t] − c[t−n]| / Σ|Δc| over n = slow bars    how straight (vs the chop around it)
  fit        R² of the close against time over n bars   how linear

Health (mean of three readings in [−1, 1], signed by the trend's side):
  accel      double slope (capp/physics/double_slope.py, V1-T189) of the pair (2/3 slow, slow), strength_n on the
             trend's side, −1 when the faster slope has turned against it: acceleration over speed
  pullback   1 − 2 × percentile rank of the distance from the trend's extreme over the last n bars (in ATR):
             +1 at a fresh extreme, −1 in an unusually deep pullback
  align      mean of sign agreement of a faster (slow / 4, 3-bar slope) and a parent (4 × slow, 5-bar slope) SMMA with
             the trend: the trend backed by its own fast swings and by the larger frame

Persistence (logistic):
  persistence = σ(b0 + b1·strength + b2·health + b3·log(1 + age / slow) + b4·strength·health + b5·speed_rank)
  = P(the trend state is still alive m bars from now), m = slow / 4 (≈ 2 h on the 8 h scale).
  ``TrendPersistence.fit`` refits the coefficients (IRLS, numpy only); the defaults (``PERSISTENCE_COEF``) are the
  pooled USDJPY M1–H1 2021–23 fit of V1-T191 (they rank on every pair / timeframe; refit the intercept per timeframe
  for a calibrated level).

Review of the concept (V1-T191; flaws the evaluation checks):
  * Circularity: the trend's end is defined by the same slope the strength reads (a slope near the flat level is near
    its end). So persistence is judged against the baselines "age only" and "speed rank only"; strength and health
    count only for what they add beyond them.
  * The definition of "trend" and "end" (scale, levels) decides what persistence means; it is set to the scale that
    trades (8 h) and the end that the 8 h rule exits on, and measured in multiples of that scale, not in bars.
  * Overlap: strength and health share inputs (an accelerating trend gains speed); the model's interaction term and
    the per-component AUCs show how much is shared.
  * Age matters on its own (duration dependence), so it is an input, not left out.
  * A long-lived slope is not a profitable trade (the price can give back while the slope lives): the money test is
    the exit bench (tools/exit_bench.py), against the base exit and a matched random exit.
  * Pair / regime dependence (EURUSD reverts at the hours scale): coefficients are fitted walk-forward, per pair if
    needed, and the probability is checked for calibration, not only ranking.
Evaluation (V1-T191): "ends within 2 h" (1 − persistence) AUC 0.77–0.93 walk-forward on USDJPY / EURUSD M1–H1, health adds beyond speed +
age; the pooled defaults rank well everywhere but their level (≈ 0.2) needs the intercept refit per timeframe for a
calibrated probability; the price after the reading is a coin (AUC 0.48–0.53): a state reading, not a profit forecast;
as an exit layer ≈ a matched random exit. Not wired.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Sequence

import numpy as np
import pandas as pd

TH_HOURS = 8.0
TH_WINDOW_DAYS = 10.0
TH_Q = 0.8
FEATURES = ("strength", "health", "log_age", "s_x_h", "speed_rank")
# P(persist) logistic, pooled USDJPY M1–H1 2021–23 fit (V1-T191); order: intercept + FEATURES
PERSISTENCE_COEF = (-1.923, 0.776, 0.360, 0.697, 0.805, 3.321)


def trend_scale(tf_minutes: float, hours: float = TH_HOURS) -> int:
    """Slow SMMA period in bars for a trend scale in hours (M1 480, M5 96, M15 32, M30 16, H1 8)."""
    return max(2, int(round(hours * 60.0 / tf_minutes)))


def trend_window(tf_minutes: float, days: float = TH_WINDOW_DAYS) -> int:
    """Trailing window in bars for the adaptive level and the percentile ranks (trading days of 5/7)."""
    return max(50, int(days * 1440.0 / tf_minutes * 5 / 7))


def _smma(x: np.ndarray, p: int) -> np.ndarray:
    return pd.Series(x).ewm(alpha=1.0 / p, adjust=False).mean().to_numpy()


def _slope(ma: np.ndarray, bars: int) -> np.ndarray:
    g = bars - 1
    s = np.full(ma.size, np.nan)
    s[g:] = (ma[g:] - ma[:-g]) / g
    return s


def _prank(x: np.ndarray, window: int) -> np.ndarray:
    """Trailing percentile rank in [0, 1] of x[t] among the last ``window`` values (NaN until half full)."""
    return pd.Series(x).rolling(window, min_periods=window // 2).rank(pct=True).to_numpy()


def _atr(high: np.ndarray, low: np.ndarray, close: np.ndarray, period: int = 21) -> np.ndarray:
    pc = np.r_[np.nan, close[:-1]]
    tr = np.nanmax(np.c_[high - low, np.abs(high - pc), np.abs(low - pc)], axis=1)
    a = pd.Series(tr).rolling(period).mean().to_numpy(copy=True)
    a[~(a > 0)] = np.nan
    return a


@dataclass
class TrendState:
    direction: np.ndarray   # +1 / −1 inside a trend, 0 outside
    age: np.ndarray         # bars since the trend's start (0 at the start bar; −1 outside)
    episode: np.ndarray     # episode id (−1 outside)
    bs: np.ndarray          # slow slope, ATR per bar
    level: np.ndarray       # adaptive trade level (trailing q of |bs|)


def trend_state(close, atr, slow: int, window: int, q: float = TH_Q) -> TrendState:
    c = np.asarray(close, float)
    a = np.asarray(atr, float)
    bs = _slope(_smma(c, slow), 5) / a
    lv = pd.Series(np.abs(bs)).rolling(window, min_periods=window // 2).quantile(q).shift(1).to_numpy()
    n = c.size
    d = np.zeros(n, int); age = np.full(n, -1); ep = np.full(n, -1)
    cur, start, eid = 0, 0, -1
    for t in range(n):
        b, L = bs[t], lv[t]
        if not (np.isfinite(b) and np.isfinite(L)):
            cur = 0
            continue
        if cur != 0 and (np.sign(b) != cur or abs(b) <= L / 6.0):
            cur = 0
        if cur == 0 and abs(b) >= L > 0:
            cur, start, eid = int(np.sign(b)), t, eid + 1
        if cur:
            d[t], age[t], ep[t] = cur, t - start, eid
    return TrendState(d, age, ep, bs, lv)


@dataclass
class TrendStrength:
    speed: np.ndarray       # percentile rank of |bs|
    clean: np.ndarray       # percentile rank of the efficiency ratio over n bars
    fit: np.ndarray         # percentile rank of R² over n bars
    strength: np.ndarray    # mean of the three, [0, 1]
    er: np.ndarray          # raw efficiency ratio
    r2: np.ndarray          # raw R²


def trend_strength(close, bs, slow: int, window: int) -> TrendStrength:
    c = np.asarray(close, float)
    n = slow
    s = pd.Series(c)
    path = s.diff().abs().rolling(n).sum().to_numpy()
    with np.errstate(invalid="ignore", divide="ignore"):
        er = np.abs(s.diff(n).to_numpy()) / path
    t = pd.Series(np.arange(c.size, dtype=float))
    my = s.rolling(n).mean(); mt = t.rolling(n).mean()
    cov = (s * t).rolling(n).mean() - my * mt
    vy = s.rolling(n).var(ddof=0); vt = t.rolling(n).var(ddof=0)
    with np.errstate(invalid="ignore", divide="ignore"):
        r2 = (cov * cov / (vy * vt)).to_numpy()
    r2 = np.where(np.isfinite(r2), np.clip(r2, 0, 1), np.nan)
    sp = _prank(np.abs(np.asarray(bs, float)), window)
    cl = _prank(er, window)
    ft = _prank(r2, window)
    return TrendStrength(sp, cl, ft, (sp + cl + ft) / 3.0, er, r2)


@dataclass
class TrendHealth:
    accel: np.ndarray
    pullback: np.ndarray
    align: np.ndarray
    health: np.ndarray      # mean of the three, [−1, 1]; 0 outside a trend


def trend_health(close, high, low, atr, direction, slow: int, window: int) -> TrendHealth:
    from capp.physics.double_slope import double_slope
    c = np.asarray(close, float); h = np.asarray(high, float); lo = np.asarray(low, float)
    a = np.asarray(atr, float); d = np.asarray(direction, int)
    ds = double_slope(c, max(1, round(slow * 2 / 3)), slow, 5)
    acc = np.where(np.sign(ds.d_slow) == d, ds.strength_n, -1.0)
    hi = pd.Series(h).rolling(slow, min_periods=1).max().to_numpy()
    lw = pd.Series(lo).rolling(slow, min_periods=1).min().to_numpy()
    depth = np.where(d > 0, (hi - c) / a, np.where(d < 0, (c - lw) / a, np.nan))
    # rank the pullback among in-trend bars of either side (both sides' depths are distances >= 0)
    dep_all = np.where(d != 0, depth, np.nan)
    pr = pd.Series(dep_all).rolling(window, min_periods=50).rank(pct=True).to_numpy()
    pb = 1.0 - 2.0 * pr
    f = _slope(_smma(c, max(2, slow // 4)), 3)
    p = _slope(_smma(c, 4 * slow), 5)
    al = d * (np.sign(f) + np.sign(p)) / 2.0
    hl = np.nanmean(np.vstack([acc, pb, al]), axis=0)
    inside = d != 0
    z = lambda x: np.where(inside, x, 0.0)
    return TrendHealth(z(acc), z(pb), z(al), z(hl))


def persistence_features(strength: TrendStrength, health: TrendHealth, state: TrendState, slow: int) -> np.ndarray:
    age = np.maximum(state.age, 0).astype(float)
    X = np.c_[strength.strength, health.health, np.log1p(age / slow), strength.strength * health.health, strength.speed]
    return X


def _sigmoid(z):
    return 1.0 / (1.0 + np.exp(-np.clip(z, -30, 30)))


@dataclass
class TrendPersistence:
    """P(the trend state persists through the next m bars | strength, health, age now): a present-state probability."""

    coef: Sequence[float] = field(default_factory=lambda: list(PERSISTENCE_COEF))

    def fit(self, X: np.ndarray, y_persist: np.ndarray, l2: float = 1e-3, iters: int = 50) -> "TrendPersistence":
        """Logistic fit (IRLS, numpy); ``y_persist`` = 1 where the trend state was still alive m bars later."""
        ok = np.isfinite(X).all(axis=1) & np.isfinite(y_persist)
        A = np.c_[np.ones(ok.sum()), X[ok]]; yy = y_persist[ok].astype(float)
        w = np.zeros(A.shape[1])
        for _ in range(iters):
            p = _sigmoid(A @ w)
            g = A.T @ (p - yy) + l2 * w
            H = (A * (p * (1 - p))[:, None]).T @ A + l2 * np.eye(A.shape[1])
            step = np.linalg.solve(H, g)
            w -= step
            if np.abs(step).max() < 1e-8:
                break
        self.coef = list(w)
        return self

    def persistence(self, X: np.ndarray) -> np.ndarray:
        w = np.asarray(self.coef, float)
        return _sigmoid(w[0] + X @ w[1:])


HOLD, EXIT, NO_TREND = 1, 0, -1


def hold_or_exit(direction, side, strength, health, strength_min: float = 0.3, health_min: float = 0.0) -> np.ndarray:
    """The hold / exit reading for a trade on ``side`` (+1 / −1) from the trend's present condition:
      EXIT      the trend state is against the trade, or it is on the trade's side but both weak (strength <
                strength_min and health < health_min)
      HOLD      the trend is on the trade's side and at least one of strength / health is fine
      NO_TREND  no trend state (the reading has nothing to say; the trade's own rule decides)
    Damping (exit only after k readings in a row, k 3 in V1-T191 follow-up 1) is the caller's. Persistence is not used
    here: a trend state that persists is not the same as holding paying (follow-up 1)."""
    d = np.asarray(direction); sd = np.broadcast_to(np.asarray(side), d.shape)
    sg = np.nan_to_num(np.asarray(strength, float), nan=1.0); hl = np.nan_to_num(np.asarray(health, float), nan=1.0)
    weak = (sg < strength_min) & (hl < health_min)
    out = np.where(d == 0, NO_TREND, np.where((d != sd) | weak, EXIT, HOLD))
    return out.astype(int)


@dataclass
class TrendReading:
    state: TrendState
    strength: TrendStrength
    health: TrendHealth
    persistence: np.ndarray  # P(the trend state persists through the next m bars); NaN outside a trend
    m: int
    slow: int


def trend_reading(open_, high, low, close, tf_minutes: float, hours: float = TH_HOURS,
                  window_days: float = TH_WINDOW_DAYS, model: Optional[TrendPersistence] = None) -> TrendReading:
    """All three metrics over whole arrays (oldest → newest)."""
    h = np.asarray(high, float); lo = np.asarray(low, float); c = np.asarray(close, float)
    slow = trend_scale(tf_minutes, hours); window = trend_window(tf_minutes, window_days)
    a = _atr(h, lo, c)
    st = trend_state(c, a, slow, window)
    sg = trend_strength(c, st.bs, slow, window)
    hl = trend_health(c, h, lo, a, st.direction, slow, window)
    m = max(1, slow // 4)
    X = persistence_features(sg, hl, st, slow)
    pr = (model or TrendPersistence()).persistence(X)
    pr = np.where(st.direction != 0, pr, np.nan)
    return TrendReading(st, sg, hl, pr, m, slow)


def persist_labels(state: TrendState, m: int) -> np.ndarray:
    """1 if the trend alive at t is still alive m bars later, 0 if it ended within them; NaN outside / unknown."""
    n = state.direction.size
    y = np.full(n, np.nan)
    ep = state.episode
    idx = np.flatnonzero(ep >= 0)
    if idx.size:
        last = pd.Series(idx).groupby(ep[idx]).max()
        end_of = last.loc[ep[idx]].to_numpy()
        left = end_of - idx                          # bars still in the trend after t
        y[idx] = np.where(left < m, 0.0, 1.0)
        y[idx[(end_of >= n - 1) & (left < m)]] = np.nan   # the last episode may be unfinished
    return y
