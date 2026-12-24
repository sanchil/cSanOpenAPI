"""Walk-forward evaluation of the boosted metric (TASK 136 / design_v1 V1-T164).

For each test year: fit capp.physics.ml.boosted.BoostedMetric on all earlier bars (from --train-start),
predict the test year, and report
  skill      1 − log-loss / log-loss of the training class rates (> 0 = better than base rates)
  auc_up     AUC of p_up for "up" vs rest;  auc_dn  the same for p_down / "down"
  auc_dir    direction only: AUC of p_up − p_down for up vs down (sideways bars left out)
  auc_move   size only: AUC of 1 − p_side for a move (up or down) vs sideways
  hit        share of trade bars whose H-bar move has the trade's sign
  trades     one position at a time: enter on a trade bar, hold H bars, repeat; side = sign(p_up − p_down);
             gross / net pips per trade (net = gross − cost; no swap) at p_trade thresholds
The first fit of a run also prints which indicators were kept and why the rest were dropped.

  python tools/boosted_eval.py logs/bars/4_M1_2020-12-09_2026-12-18.csv --horizons 100 1000 \
      --train-start 2021-01-04 --test-years 2024 2025 2026
  python tools/boosted_eval.py logs/bars/4_H1_2011-07-06_2026-12-10.csv --horizons 5 10 --test-years 2020 2021 2022
  python tools/boosted_eval.py logs/bars/4_M1_2020-12-09_2026-12-18.csv --timeframe M30 --horizons 10 100
"""

from __future__ import annotations

import argparse
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from capp.physics.ml.boosted import (BoostedMetric, DEFAULT_CATEGORIES, compute_features,  # noqa: E402
                                  make_labels, resample_ohlcv)

PAIRS = {"4": ("USDJPY", 0.01, 1.41), "1": ("EURUSD", 0.0001, 1.00)}   # pip, round-turn cost in pips (10 k)


def auc(score: np.ndarray, pos: np.ndarray) -> float:
    from sklearn.metrics import roc_auc_score
    return float(roc_auc_score(pos, score)) if 0 < pos.sum() < len(pos) else float("nan")


def one_position(k_idx: np.ndarray, side: np.ndarray, fwd_pips: np.ndarray, h: int) -> np.ndarray:
    """Gross pips of non-overlapping trades: take a signal, skip the next h bars."""
    out, nxt = [], -1
    for k, s in zip(k_idx, side):
        if k >= nxt and np.isfinite(fwd_pips[k]):
            out.append(s * fwd_pips[k])
            nxt = k + h
    return np.asarray(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("bars")
    ap.add_argument("--timeframe", default=None, help="resample to M5 … D1 first")
    ap.add_argument("--horizons", type=int, nargs="+", default=[5, 10, 100, 1000])
    ap.add_argument("--train-start", default=None)
    ap.add_argument("--test-years", type=int, nargs="+", required=True)
    ap.add_argument("--n-metrics", type=int, default=12)
    ap.add_argument("--max-per-category", type=int, default=3)
    ap.add_argument("--categories", nargs="+", default=list(DEFAULT_CATEGORIES))
    ap.add_argument("--band", type=float, default=0.43)
    ap.add_argument("--thresholds", type=float, nargs="+", default=[0.4, 0.5, 0.6])
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--pip", type=float, default=None)
    ap.add_argument("--cost", type=float, default=None, help="round-turn cost in pips")
    a = ap.parse_args()

    sym = os.path.basename(a.bars).split("_")[0]
    name, pip, cost = PAIRS.get(sym, (sym, a.pip, a.cost))
    pip, cost = a.pip or pip, a.cost if a.cost is not None else cost
    df = pd.read_csv(a.bars, usecols=["time", "open", "high", "low", "close", "volume"])
    df["time"] = pd.to_datetime(df["time"])
    if a.timeframe:
        df = resample_ohlcv(df, a.timeframe)
    if a.train_start:
        df = df[df["time"] >= pd.Timestamp(a.train_start) - pd.Timedelta(days=30)].reset_index(drop=True)
    X = compute_features(df, a.categories)
    year = df["time"].dt.year.values
    tf = a.timeframe or os.path.basename(a.bars).split("_")[1]
    print(f"{name} {tf} {os.path.basename(a.bars)}: {len(df)} bars {df.time.iloc[0]:%Y-%m-%d} … {df.time.iloc[-1]:%Y-%m-%d}, "
          f"cost {cost:.2f} p, band {a.band}, n_metrics {a.n_metrics} (≤ {a.max_per_category} per category)")
    for h in a.horizons:
        y, fwd, _ = make_labels(df["close"].values, h, a.band)
        fwd_p = fwd / pip
        print(f"\n== H {h} bars   class shares down / side / up: "
              + " / ".join(f"{(y[y >= 0] == c).mean():.2f}" for c in (0, 1, 2)))
        rows = []
        for ty in a.test_years:
            tr = year < ty
            te = np.flatnonzero(year == ty)
            # train rows must have their label resolved before the test year starts
            tr_idx = np.flatnonzero(tr)[:-h] if tr.sum() > h else np.flatnonzero(tr)
            if len(te) < 10 or len(tr_idx) < 1000:
                continue
            bm = BoostedMetric(horizon=h, n_metrics=a.n_metrics, max_per_category=a.max_per_category,
                               categories=a.categories, band=a.band, seed=a.seed)
            bm.fit(df.iloc[tr_idx], X.iloc[tr_idx])
            if ty == a.test_years[0]:
                rep = bm.selection
                print("  kept:", ", ".join(f"{k} ({rep.loc[k, 'mi']:.3f})" for k in bm.features))
                drop = rep[rep.decision.str.startswith("redundant")]
                print("  redundant:", "; ".join(f"{k}: {d}" for k, d in drop.decision.items()) or "none")
            P = bm.predict(df.iloc[te], X.iloc[te])
            yt = y[te]
            lab = yt >= 0
            Pt = P[["p_down", "p_side", "p_up"]].values
            ok = lab & np.isfinite(Pt).all(axis=1)
            base = np.bincount(y[tr_idx][y[tr_idx] >= 0], minlength=3) / max(1, (y[tr_idx] >= 0).sum())
            eps = 1e-9
            ll = -np.mean(np.log(Pt[ok, yt[ok]] + eps))
            ll0 = -np.mean(np.log(base[yt[ok]] + eps))
            r = dict(year=ty, n=int(ok.sum()), skill=1 - ll / ll0,
                     auc_up=auc(Pt[ok, 2], yt[ok] == 2), auc_dn=auc(Pt[ok, 0], yt[ok] == 0),
                     auc_dir=auc(Pt[ok & (yt != 1), 2] - Pt[ok & (yt != 1), 0], yt[ok & (yt != 1)] == 2),
                     auc_move=auc(1 - Pt[ok, 1], yt[ok] != 1))
            edge = P["p_up"].values - P["p_down"].values
            for th in a.thresholds:
                m = ok & (P["direction"].values != "sideways") & (P["p_trade"].values >= th)
                side = np.sign(edge[m])
                kk = te[m]
                hit = float((side * fwd_p[kk] > 0).mean()) if m.any() else np.nan
                g = one_position(kk, side, fwd_p, h)
                r[f"hit@{th}"] = hit
                r[f"n@{th}"] = len(g)
                r[f"gross@{th}"] = float(g.mean()) if len(g) else np.nan
                r[f"net@{th}"] = float((g - cost).sum()) if len(g) else 0.0
            rows.append(r)
        if not rows:
            continue
        t = pd.DataFrame(rows).set_index("year")
        with pd.option_context("display.width", 250, "display.max_columns", 50):
            print(t.round(3).to_string())


if __name__ == "__main__":
    main()
