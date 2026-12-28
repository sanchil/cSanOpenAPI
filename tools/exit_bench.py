"""Exit bench (V1-T190; user, 2026-12-23): exit sensors judged against a matched random exit.

The user's view: exits come from many thin layers of intelligence, each only a little better than a coin-toss exit.
So each candidate exit sensor is judged on the same base trades against two references:
  base     the base strategy's own exit
  random   a causal random exit with the same number of early exits: at every eligible bar (in profit when the sensor
           is profit-gated) exit with a constant hazard h, h tuned by bisection so that the same number of trades are
           cut short; --seeds runs. A sensor carries information only if it beats this, not just the base.
Sensors only shorten the base trades (decide at a bar's close, exit at the next open, before the base exit); the
freed time stays flat (no re-entry), so the bench measures the exit itself.

Steps
  1. Base trades: --base rule8h (built in: the 8 h single-slope rule, V1-T185 follow-up 9: slow SMMA = --base-hours
     of bars with a 5-bar slope, fast = slow / 6 with a 3-bar slope, TL = 0.8 quantile of |slow| over 10 days, FL =
     TL / 6, BUY slow >= TL and fast > FL, close both flat or opposite, one bar wait), or --trades CSV (entry_time =
     the bar whose open is the fill, side ±1 / BUY / SELL, exit_time; tools/replay.py --trades-out writes it).
  2. Every in-trade bar is a decision row (side, bars held, unrealised pips at the close, running peak).
  3. Each sensor's raw condition per row → damping (k bars in a row inside the trade) → profit gate (unrealised >
     cost) → first firing bar cuts the trade. Variants per sensor (a small fixed grid, below).
  4. Per variant: net USD (costs, swap per calendar day), early exits, the matched random mean / SD / z and the gain
     over random, per year.
  5. Walk-forward per sensor: in each year after the first, the variant with the best gain over random on the earlier
     years; summed over those years (no variant chosen in hindsight).
  6. Vote: the sensors whose walk-forward pick beat random on the years before --split vote on the years from --split
     (exit when at least v of them fire at the same bar, v = 1 … 3), again against a matched random exit.

Sensors (raw condition; all profit-gated unless --any-pl adds the ungated twins)
  ds          double slope (capp/physics/double_slope.py, V1-T189): weakening or against the trade; pair scaled to the
              base horizon (slow = --ds-slow, default the rule's slow SMMA = --base-hours of bars; fast = 2/3);
              k 3 / 5 / 10
  retention   profit retention in ATR: the peak reached arm × ATR and the profit fell to keep × peak;
              arm 1 / 2, keep 0.5 / 0.7
  heartbeat   slope heartbeat (capp/physics/heartbeat.py, V1-T149; SMMA 5, gap 2, N 20, m 10): P(the beat is on the
              trade's side) < p; p 0.2 / 0.35, k 3 / 5
  coherence   bad correlation (capp/physics/correlation.py, V1-T151 / T152): coherence < 0.4; k 1 / 3
  rsi_fade    RSI 21 (weighted price) on the trade's side peaked >= hi since entry and is back to <= lo;
              hi / lo 65 / 55, 70 / 50
  breath      BreathSwing (capp/physics/breath.py, V1-T134): in an exhale at >= f of its estimated length; f 0.8 / 0.9
  inflection  InflectionTurn (capp/physics/inflection.py, V1-T135): a turn just past against the trade,
              p_recent >= p; p 0.2 / 0.3, k 1 / 3
  breath and inflection cost ≈ 0.1 ms a bar (--skip-slow drops them).

Examples
  python tools/exit_bench.py logs/bars/4_M1_2020-12-09_2026-12-18.csv --tf M15 --start 2021-01-04 --split 2024
  python tools/exit_bench.py logs/bars/1_M1_2023-12-14_2026-12-18.csv --tf M30 --start 2024-01-08 --split 2025
  python tools/exit_bench.py logs/bars/4_M1_2023-12-13_2026-12-18.csv --tf M1 --trades guard_trades.csv --split 2026
Prices in pips; costs = spread + commission / USD-per-pip (defaults 0.3 p + 0.70 USD: USDJPY 1.41 p, EURUSD 1.0 p);
swap from yearly policy rates + 1 % markup (V1-T103 model; --no-swap to drop it).
"""
from __future__ import annotations

import argparse
import math
import os
import sys
import time

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

SYMBOLS = {"4": ("USDJPY", 0.01, 0.633, 10000.0), "1": ("EURUSD", 0.0001, 1.0, 11500.0)}
TF_MIN = {"M1": 1, "M2": 2, "M3": 3, "M4": 4, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240}
RATES = {"US": {2020: .38, 2021: .08, 2022: 1.68, 2023: 5.02, 2024: 5.14, 2025: 4.20, 2026: 3.45},
         "JP": {2020: -.03, 2021: -.02, 2022: -.02, 2023: -.02, 2024: .09, 2025: .45, 2026: .60},
         "EU": {2020: -.50, 2021: -.50, 2022: .00, 2023: 3.30, 2024: 3.70, 2025: 2.20, 2026: 2.00}}


# ------------------------------------------------------------------ data
def load(path, tf, pip):
    df = pd.read_csv(path)
    df["time"] = pd.to_datetime(df["time"])
    if TF_MIN[tf] > 1:
        from capp.physics.ml.boosted import resample_ohlcv
        df = resample_ohlcv(df, tf)
        df["time"] = pd.to_datetime(df["time"])
    df = df.reset_index(drop=True)
    for k in ("open", "high", "low", "close"):
        df[k] = df[k] / pip
    return df


def smma(x, p):
    return pd.Series(x).ewm(alpha=1.0 / p, adjust=False).mean().to_numpy()


def slope(ma, bars):
    g = bars - 1
    s = np.full(ma.size, np.nan)
    s[g:] = (ma[g:] - ma[:-g]) / g
    return s


class Market:
    """Bars in pips plus lazily computed indicators."""

    def __init__(self, df, tf, name):
        self.tf, self.m, self.name = tf, TF_MIN[tf], name
        self.t = df["time"].to_numpy()
        self.o, self.h, self.l, self.c = (df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
        self.n = len(df)
        self.year = pd.DatetimeIndex(self.t).year.to_numpy()
        pc = np.r_[np.nan, self.c[:-1]]
        tr = np.nanmax(np.c_[self.h - self.l, np.abs(self.h - pc), np.abs(self.l - pc)], axis=1)
        a = pd.Series(tr).rolling(21).mean().to_numpy(copy=True)
        a[~(a > 0)] = np.nan
        self.atr = a
        self.bpd = int(1440 / self.m * 5 / 7)
        self.W = max(10 * self.bpd, 50)
        self._cache = {}

    def get(self, key):
        if key not in self._cache:
            self._cache[key] = getattr(self, "_" + key)()
        return self._cache[key]

    def _ind(self):
        from csys.cindicators import adx_bundle, applied_price, rsi, stddev, stochastic
        h, l, c, o, n = list(self.h), list(self.l), list(self.c), list(self.o), self.n
        ab = adx_bundle(h, l, c, 14, size=n)
        return dict(sd_close=np.asarray(stddev(c, 21, size=n, ma_method="ema"), float),
                    sd_open=np.asarray(stddev(o, 21, size=n, ma_method="ema"), float),
                    rsi=np.asarray(rsi(applied_price(c, h, l, o, "weighted"), 21, size=n), float),
                    stoch_k=np.asarray(stochastic(h, l, c, 5, 3, 3, size=n)[0], float),
                    adx=np.asarray(ab["adx"], float), di_plus=np.asarray(ab["di_plus"], float),
                    di_minus=np.asarray(ab["di_minus"], float))

    def _coherence(self):
        from capp.physics.correlation import coherence_series, correlation_pairs, indicator_panel
        panel = indicator_panel(self.o, self.h, self.l, self.c, 1.0)
        return coherence_series(correlation_pairs(panel))


def adapt(mk, x, q):
    v = pd.Series(np.abs(x)).rolling(mk.W, min_periods=mk.W // 2).quantile(q).shift(1).to_numpy()
    return np.where(np.isfinite(v), v, np.inf)


# ------------------------------------------------------------------ base trades
def base_rule8h(mk, hours, t0):
    pb = max(2, round(hours * 60 / mk.m))
    bs = slope(smma(mk.c, pb), 5) / mk.atr
    f8 = slope(smma(mk.c, max(2, round(pb / 6))), 3) / mk.atr
    TL = adapt(mk, bs, 0.8)
    FL = TL / 6
    ok = np.isfinite(f8) & np.isfinite(bs)
    sig = np.where(ok & (bs >= TL) & (f8 > 0) & (np.abs(f8) > FL), 1,
                   np.where(ok & (bs <= -TL) & (f8 < 0) & (np.abs(f8) > FL), -1, 0))
    flat = ok & (np.abs(f8) <= FL) & (np.abs(bs) <= FL)
    pos, tr, allow, e = 0, [], t0, 0
    for t in range(t0, mk.n - 1):
        if pos and (sig[t] == -pos or flat[t]):
            tr.append((e, t + 1, pos)); pos = 0; allow = t + 2; continue
        if not pos and sig[t] and t >= allow:
            pos, e = int(sig[t]), t + 1
    if pos:
        tr.append((e, mk.n - 1, pos))
    return tr, pb


def base_csv(mk, path, t0):
    d = pd.read_csv(path)
    if "profile" in d.columns and d["profile"].nunique() > 1:
        raise SystemExit(f"{path}: several profiles; filter one first")
    side = d["side"].map(lambda s: 1 if str(s).upper() in ("1", "BUY", "+1") else -1).to_numpy()
    et = pd.to_datetime(d["entry_time"]).dt.tz_localize(None).dt.floor(f"{mk.m}min").to_numpy()
    xt = pd.to_datetime(d["exit_time"]).dt.tz_localize(None).dt.floor(f"{mk.m}min").to_numpy()
    e = np.searchsorted(mk.t, et)
    x = np.searchsorted(mk.t, xt)
    ok = (e >= t0) & (x < mk.n) & (x > e)
    return [(int(a), int(b), int(s)) for a, b, s, k in zip(e, x, side, ok) if k]


# ------------------------------------------------------------------ the bench
class Bench:
    def __init__(self, mk, trades, cost, upp, swap_cfg, years, seeds):
        self.mk, self.trades, self.cost, self.upp, self.swap_cfg = mk, trades, cost, upp, swap_cfg
        self.years, self.seeds = list(years), seeds
        T, tid = [], []
        for i, (e, x, s) in enumerate(trades):
            ts = np.arange(e, x - 1)
            T.append(ts); tid.append(np.full(ts.size, i))
        self.T = np.concatenate(T) if T else np.zeros(0, int)
        self.tid = np.concatenate(tid) if tid else np.zeros(0, int)
        E = np.array([t[0] for t in trades]); S = np.array([t[2] for t in trades])
        self.E, self.S = E[self.tid], S[self.tid]
        self.up = self.S * (mk.c[self.T] - mk.o[self.E])
        self.peak = pd.Series(self.up).groupby(self.tid).cummax().to_numpy()
        self.prof = self.up > cost
        self.first = np.r_[True, self.tid[1:] != self.tid[:-1]]
        self.start = np.searchsorted(self.tid, np.arange(len(trades)))
        self.end = np.searchsorted(self.tid, np.arange(len(trades)), side="right")
        self.base_net = self._net(np.array([t[1] for t in trades]))

    def damp(self, cond, k):
        if k <= 1:
            return cond
        g = np.cumsum(~cond | self.first)            # new group at every break and every trade start
        run = pd.Series(cond.astype(int)).groupby(g).cumsum().to_numpy()
        return run >= k

    def _swap(self, e, x, s):
        if self.swap_cfg is None:
            return np.zeros(e.size)
        a, b, notional = self.swap_cfg
        days = (self.mk.t[x] - self.mk.t[e]) / np.timedelta64(1, "D")
        y = self.mk.year[e]
        d = np.array([RATES[a].get(v, np.nan) - RATES[b].get(v, np.nan) for v in y])
        r = np.where(s > 0, d - 1.0, -d - 1.0)
        return notional * r / 100 * days / 365

    def _net(self, X):
        e = np.array([t[0] for t in self.trades]); s = np.array([t[2] for t in self.trades])
        return (s * (self.mk.o[X] - self.mk.o[e]) - self.cost) * self.upp + self._swap(e, X, s)

    def exits(self, cond):
        """Exit fill bar per trade: open after the first firing row, else the base exit."""
        X = np.array([t[1] for t in self.trades])
        if not cond.any():
            return X, 0
        rows = np.flatnonzero(cond)
        tids, first = np.unique(self.tid[rows], return_index=True)
        X = X.copy()
        X[tids] = self.T[rows[first]] + 1
        return X, int(tids.size)

    def by_year(self, net):
        y = self.mk.year[np.array([t[0] for t in self.trades])]
        return {Y: float(net[y == Y].sum()) for Y in self.years}

    def random_ref(self, n_early, gate):
        """Per-year nets of matched causal random exits (constant hazard over the eligible rows)."""
        elig = gate if gate is not None else np.ones(self.T.size, bool)
        if n_early == 0:
            b = self.by_year(self.base_net)
            return [b] * self.seeds
        def cut(h, seed):
            r = np.random.default_rng(seed)
            return elig & (r.random(self.T.size) < h)
        lo, hi = 1e-7, 1.0
        for _ in range(22):
            mid = math.sqrt(lo * hi)
            if self.exits(cut(mid, 12345))[1] < n_early:
                lo = mid
            else:
                hi = mid
        return [self.by_year(self._net(self.exits(cut(mid, s))[0])) for s in range(self.seeds)]

    def evaluate(self, cond, gate):
        X, n_early = self.exits(cond)
        net = self.by_year(self._net(X))
        rnd = self.random_ref(n_early, gate)
        return dict(net=net, early=n_early, rnd=rnd)


def summarize(res, years):
    net = sum(res["net"][y] for y in years)
    r = np.array([sum(d[y] for y in years) for d in res["rnd"]])
    sd = r.std(ddof=1) if r.size > 1 else np.nan
    return dict(net=round(net, 1), rnd_mean=round(r.mean(), 1), rnd_sd=round(sd, 1),
                z=round((net - r.mean()) / sd, 2) if sd > 0 else np.nan, gain_vs_rnd=round(net - r.mean(), 1),
                pctile=round(float((r < net).mean()), 2))


# ------------------------------------------------------------------ sensors
def sensor_ds(b, mk, slow, k):
    from capp.physics.double_slope import FLAT, WEAKENING, classify
    fast = max(1, round(slow * 2 / 3))
    a = slope(smma(mk.c, fast), 5) / mk.atr
    s = slope(smma(mk.c, slow), 5) / mk.atr
    _, _, st = classify(a, s, 0.1, 0.05)
    T, S = b.T, b.S
    side_ok = S * np.sign(s[T])
    raw = ((st[T] == WEAKENING) & (side_ok > 0)) | ((side_ok < 0) & (st[T] != FLAT))
    return b.damp(raw, k)


def sensor_retention(b, mk, arm, keep):
    a = mk.atr[b.T]
    return (b.peak >= arm * a) & (b.up <= keep * b.peak)


def sensor_heartbeat(b, mk, p, k, n=20, gap=2, m=10):
    from scipy.stats import norm
    ma = smma(mk.c, 5)
    s = np.full(mk.n, np.nan); s[gap:] = (ma[gap:] - ma[:-gap]) / gap
    ser = pd.Series(s)
    base = ser.rolling(n).mean().to_numpy(); sd = ser.rolling(n).std(ddof=1).to_numpy()
    se = sd / math.sqrt(m) * math.sqrt((n - m) / (n - 1))
    with np.errstate(invalid="ignore", divide="ignore"):
        p_up = np.where(se > 0, norm.cdf(base / se), np.where(base > 0, 1.0, 0.0))
    ps = np.where(b.S > 0, p_up[b.T], 1 - p_up[b.T])
    return b.damp(ps < p, k)


def sensor_coherence(b, mk, thr, k):
    return b.damp(mk.get("coherence")[b.T] < thr, k)


def sensor_rsi_fade(b, mk, hi, lo):
    r = mk.get("ind")["rsi"][b.T]
    sr = 50 + b.S * (r - 50)
    pk = pd.Series(sr).groupby(b.tid).cummax().to_numpy()
    return (pk >= hi) & (sr <= lo)


def turn_readings(b, mk, lookback=300):
    """BreathSwing + InflectionTurn at every decision row (≈ 0.1 ms each)."""
    if "turn" in mk._cache and mk._cache["turn"][0] is b:
        return mk._cache["turn"][1]
    from capp.physics.inflection import inflection_turn
    ind = mk.get("ind")
    atr = mk.atr
    cols = [mk.c, ind["sd_close"], ind["sd_open"], atr, ind["stoch_k"], ind["rsi"], ind["adx"], ind["di_plus"], ind["di_minus"]]
    out = np.full((b.T.size, 5), np.nan)       # p_recent, turn_side, breath kind, age, total
    t0 = time.time()
    for i, t in enumerate(b.T):
        if t < lookback:
            continue
        sl = slice(t - lookback + 1, t + 1)
        r = inflection_turn(*[x[sl] for x in cols], model="v1")  # V1-T190 / T194 results are on v1
        br = r.breath
        out[i] = (r.p_recent, r.turn_side, br.kind if br else 0, br.age if br else np.nan, br.total if br else np.nan)
    mk._cache["turn"] = (b, out)
    print(f"  turn readings: {b.T.size} rows in {time.time() - t0:.0f} s", flush=True)
    return out


def sensor_breath(b, mk, f):
    r = turn_readings(b, mk)
    with np.errstate(invalid="ignore"):
        return (r[:, 2] == -1) & (r[:, 3] >= f * r[:, 4])


def sensor_inflection(b, mk, p, k):
    r = turn_readings(b, mk)
    with np.errstate(invalid="ignore"):
        raw = (r[:, 0] >= p) & (r[:, 1] == -b.S)
    return b.damp(raw, k)


def sensor_grid(ds_slow, slow_ok):
    g = [("ds", sensor_ds, dict(slow=ds_slow, k=k)) for k in (3, 5, 10)]
    g += [("retention", sensor_retention, dict(arm=a, keep=kp)) for a in (1, 2) for kp in (0.5, 0.7)]
    g += [("heartbeat", sensor_heartbeat, dict(p=p, k=k)) for p in (0.2, 0.35) for k in (3, 5)]
    g += [("coherence", sensor_coherence, dict(thr=0.4, k=k)) for k in (1, 3)]
    g += [("rsi_fade", sensor_rsi_fade, dict(hi=h, lo=l)) for h, l in ((65, 55), (70, 50))]
    if slow_ok:
        g += [("breath", sensor_breath, dict(f=f)) for f in (0.8, 0.9)]
        g += [("inflection", sensor_inflection, dict(p=p, k=k)) for p in (0.2, 0.3) for k in (1, 3)]
    return g


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("bars", help="M1 bar CSV (logs/bars/<sym>_M1_*.csv)")
    ap.add_argument("--tf", default="M1", choices=list(TF_MIN))
    ap.add_argument("--start", default=None, help="first entry date (default: after warm-up)")
    ap.add_argument("--base", default="rule8h", choices=["rule8h"])
    ap.add_argument("--base-hours", type=float, default=8.0)
    ap.add_argument("--trades", default=None, help="base trades CSV instead of --base (tools/replay.py --trades-out)")
    ap.add_argument("--ds-slow", type=int, default=None, help="double-slope slow SMMA in bars (default: the rule's slow period)")
    ap.add_argument("--split", type=int, default=None, help="vote members chosen on years < split, vote judged on years >= split")
    ap.add_argument("--seeds", type=int, default=20)
    ap.add_argument("--any-pl", action="store_true", help="also test every sensor without the profit gate")
    ap.add_argument("--skip-slow", action="store_true", help="skip breath / inflection")
    ap.add_argument("--spread", type=float, default=0.3)
    ap.add_argument("--commission", type=float, default=0.70)
    ap.add_argument("--no-swap", action="store_true")
    ap.add_argument("--out", default=None, help="CSV of every variant (per year)")
    a = ap.parse_args()

    sym = os.path.basename(a.bars).split("_")[0]
    if sym not in SYMBOLS:
        raise SystemExit(f"unknown symbol id {sym}")
    name, pip, upp, notional = SYMBOLS[sym]
    cost = a.spread + a.commission / upp
    swap_cfg = None if a.no_swap else (("US", "JP", 10000.0) if sym == "4" else ("EU", "US", 11500.0))
    mk = Market(load(a.bars, a.tf, pip), a.tf, name)
    pb = max(2, round(a.base_hours * 60 / mk.m))
    t0 = max(3 * pb + mk.W // 2, 300)
    if a.start:
        t0 = max(t0, int(np.searchsorted(mk.t, np.datetime64(a.start))))
    if a.trades:
        trades = base_csv(mk, a.trades, t0); label = os.path.basename(a.trades)
    else:
        trades, pb = base_rule8h(mk, a.base_hours, t0); label = f"rule8h ({a.base_hours:g} h, slow {pb} bars)"
    years = sorted(set(mk.year[[t[0] for t in trades]]))
    b = Bench(mk, trades, cost, upp, swap_cfg, years, a.seeds)
    print(f"{name} {a.tf} base {label}: {len(trades)} trades, {b.T.size} decision rows, years {years[0]}–{years[-1]}, "
          f"cost {cost:.2f} p, swap {'on' if swap_cfg else 'off'}")
    base_y = b.by_year(b.base_net)
    print(f"base net {sum(base_y.values()):+.0f} USD  " + "  ".join(f"{y} {v:+.0f}" for y, v in base_y.items()))

    ds_slow = a.ds_slow or pb
    rows, conds = [], {}
    for fam, fn, prm in sensor_grid(ds_slow, not a.skip_slow):
        raw = fn(b, mk, **prm)
        for gated in ((True, False) if a.any_pl else (True,)):
            cond = raw & b.prof if gated else raw
            key = f"{fam}(" + ",".join(f"{k}={v}" for k, v in prm.items()) + (")" if gated else ",anyPL)")
            res = b.evaluate(cond, b.prof if gated else None)
            conds[key] = (fam, cond, res, gated)
            s = summarize(res, years)
            rows.append(dict(sensor=fam, variant=key, early=res["early"], **s,
                             **{f"y{y}": round(res["net"][y], 0) for y in years},
                             **{f"g{y}": round(res["net"][y] - np.mean([d[y] for d in res["rnd"]]), 0) for y in years}))
    R = pd.DataFrame(rows)
    pd.set_option("display.width", 250); pd.set_option("display.max_columns", 40); pd.set_option("display.max_rows", 200)
    print("\nVariants (all years): net, matched random mean ± SD, z, gain over random, percentile among random seeds")
    print(R[["variant", "early", "net", "rnd_mean", "rnd_sd", "z", "gain_vs_rnd", "pctile"]].to_string(index=False))

    # walk-forward pick per sensor family
    print("\nWalk-forward per sensor (variant with the best gain over random on earlier years, applied to the next year)")
    wf = []
    for fam in R["sensor"].unique():
        keys = [k for k, v in conds.items() if v[0] == fam]
        tot = dict(net=0.0, base=0.0, rnd=0.0); picks = []
        for i, Y in enumerate(years[1:], 1):
            prev = years[:i]
            gain = {k: sum(conds[k][2]["net"][y] - np.mean([d[y] for d in conds[k][2]["rnd"]]) for y in prev) for k in keys}
            kbest = max(gain, key=gain.get); picks.append(kbest)
            res = conds[kbest][2]
            tot["net"] += res["net"][Y]; tot["rnd"] += np.mean([d[Y] for d in res["rnd"]]); tot["base"] += base_y[Y]
        wf.append(dict(sensor=fam, wf_net=round(tot["net"], 0), wf_base=round(tot["base"], 0), wf_rnd=round(tot["rnd"], 0),
                       wf_gain_vs_rnd=round(tot["net"] - tot["rnd"], 0), wf_gain_vs_base=round(tot["net"] - tot["base"], 0),
                       picks=" ".join(sorted(set(p.split("(")[1].rstrip(")") for p in picks)))))
    W = pd.DataFrame(wf)
    print(W.to_string(index=False))

    # vote
    if a.split and any(y < a.split for y in years) and any(y >= a.split for y in years):
        train = [y for y in years if y < a.split]; test = [y for y in years if y >= a.split]
        members = []
        for fam in R["sensor"].unique():
            keys = [k for k, v in conds.items() if v[0] == fam and v[3]]
            if not keys:
                continue
            g = {k: summarize(conds[k][2], train) for k in keys}
            kbest = max(g, key=lambda k: g[k]["gain_vs_rnd"])
            if g[kbest]["z"] >= 1.0:
                members.append(kbest)
        print(f"\nVote: members passing on {train[0]}–{train[-1]} (z >= 1 vs random): {', '.join(members) or 'none'}")
        bt = sum(base_y[y] for y in test)
        print(f"  test {test[0]}–{test[-1]} base {bt:+.0f}")
        for k in members:
            s = summarize(conds[k][2], test)
            print(f"  alone {k:40s} net {s['net']:+8.0f}  random {s['rnd_mean']:+8.0f} ± {s['rnd_sd']:.0f}  z {s['z']:+.2f}")
        if len(members) >= 2:
            M = np.vstack([conds[k][1] for k in members]).astype(int).sum(axis=0)
            for v in range(1, min(3, len(members)) + 1):
                s = summarize(b.evaluate(M >= v, b.prof), test)
                print(f"  vote >= {v} of {len(members)}{'':27s} net {s['net']:+8.0f}  random {s['rnd_mean']:+8.0f} ± {s['rnd_sd']:.0f}  z {s['z']:+.2f}")
    if a.out:
        R.to_csv(a.out, index=False)
        W.to_csv(os.path.splitext(a.out)[0] + "_wf.csv", index=False)
        print(f"\n→ {a.out}")


if __name__ == "__main__":
    main()
