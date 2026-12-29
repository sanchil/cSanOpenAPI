"""Boosted metric (TASK 136): P(up / down / sideways) over the next H bars from a boosted tree.

What it returns, per bar (closed bar t, causal):
  p_up, p_down, p_side   class probabilities (sum 1) that the close H bars later is above,
                         below or inside a band around the close at t
  direction              "up" / "down" / "sideways" (largest class)
  p_trade                max(p_up, p_down): the probability behind the best trade side
  trade                  True when direction is up / down and p_trade >= trade_threshold
                         (and p_up − p_down clears ``margin``); else NoTrade

Inputs (the user's knobs):
  horizon     H bars ahead (TASK 136: 5, 10, 100, 1000). Fast frames (M1–M30) take large H,
              slow frames (H1–D1) small H; that is a choice of the application, not of the metric.
  n_metrics   how many indicators the model keeps (after pruning), and ``max_per_category``
  categories  which indicator families to draw from (CATEGORIES below)
  timeframe   optional: resample the input bars (e.g. M1 → M30) before features and labels

Label (the sideways band): the H-bar move of the close against band · σ1 · √H, where σ1 is the
causal SD of 1-bar close changes over the last ``sigma_bars`` bars (scale free, any pair or
timeframe), floored at ``min_move_pips``. band 0.43 gives ≈ thirds for a random walk.

Indicator catalogue (all distances ATR-scaled or unitless; pips rule): one family per category,
redundant members are removed per fit (rank by mutual information with the label, then skip a
candidate whose |Spearman r| with one already kept is >= ``corr_max``):
  trend       IMA (SMMA) 5 / 15 / 30 / 60 / 120: slope over a gap (KineticV3 style) and distance
              of the close from the MA, both / ATR
  volatility  StdDev CP / OP (21, EMA centre) / ATR, StdDev CP / OP ratio, ATR / its 200-bar mean
  momentum    RSI 21 (weighted price), Stochastic %K / %D 5/3/3, ADX 14, DI+ − DI−, 5 / 20-bar
              return / ATR
  volume      OBV 10-bar change / volume, MFI 14, CMF 21, Chaikin oscillator 3/10 (normalised),
              relative volume (volume / 60-bar mean)
  oscillator  MACD 12/26/9 histogram / ATR, Bollinger z (20), Williams %R 14
  candle      body / range, close location value, upper / lower wick share, 1-bar return / ATR
  time        hour (sin / cos), weekday (off by default: calendar, not market state)
  heartbeat   slope heartbeat (capp.physics.heartbeat, V1-T203 / T204) over market views of 1, 2 and 5 hours: P(the present
              leg is up), flips against a random walk, slope size / ATR, skew of the weighted slopes (off by default;
              needs ``time``; a view of fewer than 12 bars is left out)

Indicators come from ``csys.cindicators`` (no second copy, G28). The model is sklearn's
HistGradientBoostingClassifier with a fixed random_state (the early-stopping split is random).
Not wired; evaluation: tools/boosted_eval.py (design_v1 V1-T164).
"""

from __future__ import annotations

import pickle
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence

import numpy as np
import pandas as pd

from capp.physics.heartbeat import heartbeat_series
from csys.cindicators.adx import adx
from csys.cindicators.atr import atr as atr_fn
from csys.cindicators.chaikin import chaikin_money_flow, chaikin_oscillator, close_location_value
from csys.cindicators.ma import ma
from csys.cindicators.mfi import mfi
from csys.cindicators.obv import obv
from csys.cindicators.rsi import applied_price, rsi
from csys.cindicators.stddev import stddev
from csys.cindicators.stochastic import stochastic

CATEGORIES = ("trend", "volatility", "momentum", "volume", "oscillator", "candle", "time", "heartbeat")
DEFAULT_CATEGORIES = ("trend", "volatility", "momentum", "volume", "oscillator", "candle")
IMA_PERIODS = (5, 15, 30, 60, 120)
IMA_GAPS = {5: 2, 15: 4, 30: 5, 60: 8, 120: 12}
HB_VIEWS_H = (1, 2, 5)              # heartbeat views in hours: the view, not the timeframe, sets the reading (V1-T202)
HB_MIN_BARS = 12
CLASSES = ("down", "sideways", "up")
TF_MINUTES = {"M1": 1, "M2": 2, "M3": 3, "M4": 4, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240, "D1": 1440}


# ------------------------------------------------------------------ bars
def resample_ohlcv(df: pd.DataFrame, timeframe: str) -> pd.DataFrame:
    """M1 (or finer) bars → ``timeframe`` bars, labelled by their start (UTC days for D1)."""
    m = TF_MINUTES[timeframe.upper()]
    d = df.set_index(pd.to_datetime(df["time"]))
    r = d.resample(f"{m}min", label="left", closed="left").agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna()
    return r.reset_index().rename(columns={"index": "time"})


def _arr(x) -> np.ndarray:
    return np.asarray(x, dtype=float)


def _shift(x: np.ndarray, g: int) -> np.ndarray:
    out = np.full_like(x, np.nan)
    out[g:] = x[:-g]
    return out


def _roll_mean(x: np.ndarray, w: int) -> np.ndarray:
    """Trailing mean over w bars (causal; NaN until full)."""
    c = np.cumsum(np.nan_to_num(x), dtype=float)
    out = np.full_like(x, np.nan)
    out[w - 1:] = (c[w - 1:] - np.r_[0.0, c[:-w]]) / w
    return out


def _roll_extreme(x: np.ndarray, w: int, take_max: bool) -> np.ndarray:
    s = pd.Series(x).rolling(w, min_periods=w)
    return (s.max() if take_max else s.min()).values


# ------------------------------------------------------------------ features
def compute_features(df: pd.DataFrame, categories: Sequence[str] = CATEGORIES) -> pd.DataFrame:
    """All candidate indicators of the chosen categories, one row per bar, causal (row t uses bars <= t)."""
    o, h, l, c = (_arr(df[k]) for k in ("open", "high", "low", "close"))
    v = _arr(df["volume"]) if "volume" in df else np.ones(len(c))
    n = len(c)
    a = _arr(atr_fn(h, l, c, 21, size=n, method="sma"))
    a = np.where(a > 0, a, np.nan)
    f: Dict[str, np.ndarray] = {}
    cats = set(categories)
    if "trend" in cats:
        for p in IMA_PERIODS:
            m = _arr(ma(c, p, size=n, method="smma"))
            g = IMA_GAPS[p]
            f[f"trend.ima{p}_slope"] = (m - _shift(m, g)) / g / a
            f[f"trend.ima{p}_dist"] = (c - m) / a
    if "volatility" in cats:
        sc = _arr(stddev(c, 21, size=n, ma_method="ema"))
        so = _arr(stddev(o, 21, size=n, ma_method="ema"))
        f["volatility.std_cp"] = sc / a
        f["volatility.std_op"] = so / a
        f["volatility.std_cp_op"] = sc / np.where(so > 0, so, np.nan)
        f["volatility.atr_ratio"] = a / _roll_mean(a, 200)
    if "momentum" in cats:
        f["momentum.rsi"] = _arr(rsi(applied_price(c, h, l), 21, size=n))
        k, d = stochastic(h, l, c, 5, 3, 3, size=n)
        f["momentum.stoch_k"], f["momentum.stoch_d"] = _arr(k), _arr(d)
        ax, dp, dm = adx(h, l, c, 14, size=n)
        f["momentum.adx"] = _arr(ax)
        f["momentum.di_diff"] = _arr(dp) - _arr(dm)
        f["momentum.ret5"] = (c - _shift(c, 5)) / a
        f["momentum.ret20"] = (c - _shift(c, 20)) / a
    if "volume" in cats:
        ob = _arr(obv(c, v, size=n))
        f["volume.obv_chg10"] = (ob - _shift(ob, 10)) / np.maximum(_roll_mean(v, 10) * 10, 1e-9)
        f["volume.mfi"] = _arr(mfi(h, l, c, v, 14, size=n))
        f["volume.cmf"] = _arr(chaikin_money_flow(h, l, c, v, 21, size=n))
        f["volume.chaikin_osc"] = _arr(chaikin_oscillator(h, l, c, v, 3, 10, normalize=True, size=n))
        f["volume.rvol"] = v / np.maximum(_roll_mean(v, 60), 1e-9)
    if "oscillator" in cats:
        e12, e26 = _arr(ma(c, 12, size=n, method="ema")), _arr(ma(c, 26, size=n, method="ema"))
        macd = e12 - e26
        sig = _arr(ma(np.nan_to_num(macd), 9, size=n, method="ema"))
        f["oscillator.macd_hist"] = (macd - sig) / a
        tp = (h + l + c) / 3.0
        sd20 = pd.Series(tp).rolling(20, min_periods=20).std(ddof=0).values
        f["oscillator.bb_z"] = (tp - _roll_mean(tp, 20)) / np.where(sd20 > 0, sd20, np.nan)
        hh, ll = _roll_extreme(h, 14, True), _roll_extreme(l, 14, False)
        f["oscillator.willr"] = (c - hh) / np.where(hh - ll > 0, hh - ll, np.nan) * 100.0
    if "candle" in cats:
        rng = np.where(h - l > 0, h - l, np.nan)
        f["candle.body"] = (c - o) / rng
        f["candle.clv"] = _arr(close_location_value(h, l, c, size=n))
        f["candle.wick_up"] = (h - np.maximum(o, c)) / rng
        f["candle.wick_dn"] = (np.minimum(o, c) - l) / rng
        f["candle.ret1"] = (c - _shift(c, 1)) / a
    if "time" in cats and "time" in df:
        t = pd.DatetimeIndex(pd.to_datetime(df["time"]))
        hr = t.hour.values + t.minute.values / 60.0
        f["time.hour_sin"], f["time.hour_cos"] = np.sin(2 * np.pi * hr / 24), np.cos(2 * np.pi * hr / 24)
        f["time.weekday"] = t.weekday.values.astype(float)
    if "heartbeat" in cats and "time" in df:
        t = pd.to_datetime(df["time"]).values.astype("datetime64[s]").astype(float)
        bar_min = float(np.median(np.diff(t))) / 60.0 if n > 1 else 1.0
        for hrs in HB_VIEWS_H:
            w = int(round(hrs * 60 / bar_min))
            if w < HB_MIN_BARS:
                continue
            hb = heartbeat_series(c, n=w)
            f[f"heartbeat.p_up_{hrs}h"] = hb["p_up"]
            f[f"heartbeat.flip_z_{hrs}h"] = hb["flip_z"]
            f[f"heartbeat.amp_{hrs}h"] = hb["amp"] / a
            f[f"heartbeat.skew_{hrs}h"] = hb["skew"]
    X = pd.DataFrame(f, index=df.index)
    return X.replace([np.inf, -np.inf], np.nan)


# ------------------------------------------------------------------ labels
def make_labels(close: np.ndarray, horizon: int, band: float = 0.43, sigma_bars: int = 1000,
                min_move: float = 0.0) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """(label 0 down / 1 sideways / 2 up (−1 = unknown), forward move, band width), price units."""
    c = _arr(close)
    n = len(c)
    d1 = np.r_[np.nan, np.diff(c)]
    s1 = pd.Series(d1).rolling(sigma_bars, min_periods=max(50, sigma_bars // 5)).std().values
    width = np.maximum(band * s1 * np.sqrt(horizon), min_move)
    fwd = np.full(n, np.nan)
    fwd[:n - horizon] = c[horizon:] - c[:n - horizon]
    y = np.full(n, -1, dtype=int)
    ok = np.isfinite(fwd) & np.isfinite(width)
    y[ok] = 1
    y[ok & (fwd > width)] = 2
    y[ok & (fwd < -width)] = 0
    return y, fwd, width


# ------------------------------------------------------------------ selection
def select_features(X: pd.DataFrame, y: np.ndarray, n_metrics: int = 12, max_per_category: int = 3,
                    corr_max: float = 0.85, sample: int = 60000, seed: int = 0) -> tuple[List[str], pd.DataFrame]:
    """Rank candidates by mutual information with y, keep at most ``max_per_category`` per family and
    ``n_metrics`` in all, skipping any whose |Spearman r| with a kept one is >= corr_max."""
    from sklearn.feature_selection import mutual_info_classif
    ok = (y >= 0) & X.notna().all(axis=1).values
    idx = np.flatnonzero(ok)
    rng = np.random.default_rng(seed)
    if len(idx) > sample:
        idx = np.sort(rng.choice(idx, sample, replace=False))
    Xs, ys = X.iloc[idx], y[idx]
    mi = mutual_info_classif(Xs.values, ys, random_state=seed)
    rank = pd.Series(mi, index=X.columns).sort_values(ascending=False)
    corr = Xs.rank().corr().abs()
    kept: List[str] = []
    per: Dict[str, int] = {}
    why: Dict[str, str] = {}
    for name in rank.index:
        cat = name.split(".")[0]
        twin = next((k for k in kept if corr.loc[name, k] >= corr_max), None)
        if twin:
            why[name] = f"redundant with {twin} (r {corr.loc[name, twin]:.2f})"
        elif per.get(cat, 0) >= max_per_category:
            why[name] = "category full"
        elif len(kept) >= n_metrics:
            why[name] = "n_metrics reached"
        else:
            kept.append(name)
            per[cat] = per.get(cat, 0) + 1
            why[name] = "kept"
    report = pd.DataFrame({"mi": rank, "decision": pd.Series(why)})
    return kept, report


# ------------------------------------------------------------------ metric
@dataclass
class BoostedReading:
    p_down: float
    p_side: float
    p_up: float
    direction: str
    p_trade: float
    trade: bool


@dataclass
class BoostedMetric:
    horizon: int = 100
    n_metrics: int = 12
    max_per_category: int = 3
    categories: Sequence[str] = DEFAULT_CATEGORIES
    timeframe: Optional[str] = None
    band: float = 0.43
    sigma_bars: int = 1000
    min_move: float = 0.0              # price units (e.g. cost in pips × pip size)
    corr_max: float = 0.85
    train_stride: Optional[int] = None  # sample every k-th labelled bar (overlapping labels); default ≈ H / 5
    trade_threshold: float = 0.5
    margin: float = 0.0
    seed: int = 0
    max_iter: int = 300
    features: List[str] = field(default_factory=list)
    selection: Optional[pd.DataFrame] = None
    model: object = None

    # bars → (bars on the metric's timeframe, candidate features)
    def prepare(self, df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
        b = resample_ohlcv(df, self.timeframe) if self.timeframe else df.reset_index(drop=True)
        return b, compute_features(b, self.categories)

    def fit(self, df: pd.DataFrame, X: Optional[pd.DataFrame] = None) -> "BoostedMetric":
        from sklearn.ensemble import HistGradientBoostingClassifier
        b, Xall = self.prepare(df) if X is None else (df.reset_index(drop=True), X.reset_index(drop=True))
        y, _, _ = make_labels(_arr(b["close"]), self.horizon, self.band, self.sigma_bars, self.min_move)
        self.features, self.selection = select_features(Xall, y, self.n_metrics, self.max_per_category,
                                                         self.corr_max, seed=self.seed)
        Xk = Xall[self.features]
        ok = np.flatnonzero((y >= 0) & Xk.notna().all(axis=1).values)
        stride = self.train_stride or max(1, self.horizon // 5)
        ok = ok[::stride]
        self.model = HistGradientBoostingClassifier(
            max_iter=self.max_iter, learning_rate=0.05, max_leaf_nodes=31, l2_regularization=1.0,
            min_samples_leaf=100, early_stopping=True, validation_fraction=0.15, n_iter_no_change=20,
            random_state=self.seed)
        self.model.fit(Xk.values[ok], y[ok])
        return self

    def predict(self, df: pd.DataFrame, X: Optional[pd.DataFrame] = None) -> pd.DataFrame:
        if self.model is None:
            raise RuntimeError("fit() or load() first")
        b, Xall = self.prepare(df) if X is None else (df.reset_index(drop=True), X.reset_index(drop=True))
        Xk = Xall[self.features].values
        P = np.full((len(Xk), 3), np.nan)
        ok = np.isfinite(Xk).all(axis=1)
        if ok.any():
            pr = self.model.predict_proba(Xk[ok])
            for j, cl in enumerate(self.model.classes_):
                P[ok, int(cl)] = pr[:, j]
        out = pd.DataFrame(P, columns=["p_down", "p_side", "p_up"])
        if "time" in b:
            out.insert(0, "time", b["time"].values)
        best = np.nan_to_num(P, nan=-1).argmax(axis=1)
        out["direction"] = np.where(ok, np.array(CLASSES)[best], "")
        out["p_trade"] = np.fmax(out["p_up"], out["p_down"])
        out["trade"] = ok & (out["direction"] != "sideways") & (out["p_trade"] >= self.trade_threshold) \
            & ((out["p_up"] - out["p_down"]).abs() >= self.margin)
        return out

    def reading(self, df: pd.DataFrame) -> BoostedReading:
        """The last closed bar's reading (``df`` ends at the closed bar)."""
        r = self.predict(df).iloc[-1]
        return BoostedReading(float(r.p_down), float(r.p_side), float(r.p_up), str(r.direction),
                              float(r.p_trade), bool(r.trade))

    def save(self, path: str) -> None:
        with open(path, "wb") as fh:
            pickle.dump(self, fh)

    @staticmethod
    def load(path: str) -> "BoostedMetric":
        with open(path, "rb") as fh:
            return pickle.load(fh)
