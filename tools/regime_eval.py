#!/usr/bin/env python3
"""
Rank the market-regime lenses and consensus policies as classifiers (V1-T54).

Runs the live code path (compute_indicators → SanSignals.init_sig, which
builds the regime panel) over bar CSVs, like tools/replay.py. Bar k-1 is
the closed bar; the label is judged from open[k] onward (when a strategy
could act). For every lens and every policy in capp.signals.regime.POLICIES:

  %UP %DN %SIDE %NA      share of bars per verdict (NA = NOSIG / abstains)
  drift p, hit%          for UP / DOWN labels: pips moved in the label's
                         direction over the next K bars, and how often the
                         sign agreed
  side |mv| / range      mean |move| and range (pips) over the next K bars
  trend |mv| / range     after SIDEWAYS vs after UP / DOWN labels; a useful
                         SIDEWAYS label is followed by smaller moves
Forward windows that cross a time gap are skipped. All values in pips.

Usage (from the repo root):
  python tools/regime_eval.py logs/bars/4_M1_2026-10-05_2026-10-21.csv
  python tools/regime_eval.py logs/bars/*.csv --resample 5 --warm 600 --horizons 15 30
  python tools/regime_eval.py logs/bars/*.csv --regime-er 0.25 0.25 --out logs/regime_eval.csv
"""

from __future__ import annotations

import argparse
import csv
import glob
import os
import sys
import time
from typing import Dict, List

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

import replay as R  # noqa: E402
from csys.cindicators.snapshot import compute_indicators  # noqa: E402
from csys.ctypes import SIG  # noqa: E402
from capp.signals import SanSignals  # noqa: E402
from capp.signals.regime import POLICIES, REG_ER_OFF, REG_ER_ON  # noqa: E402

_VAL = {SIG.BUY: 1, SIG.SELL: -1, SIG.SIDEWAYS: 0}


def collect(bars: List[dict], *, pip: float, digits: int, warm: int, period_s: int,
            regime_er) -> Dict[str, np.ndarray]:
    """Per closed bar: label per lens and per policy (+1 / -1 / 0 / NaN = NA)."""
    sig = SanSignals(default_shift=1, pt_mode="candle", regime_er=tuple(regime_er))
    ind = R._make_ind(warm, pip, digits, 4, period_s)
    ind.load_bars(bars[:warm])
    cols: Dict[str, List[float]] = {}
    opens: List[float] = []
    times = []
    t0 = time.time()
    for k in range(warm, len(bars)):
        b = bars[k]
        o = b["open"]
        ind.append_bar(o, o, o, o, 0.0, b["time"])
        compute_indicators(ind)
        mr = sig.init_sig(ind, shift=1).regime
        for name, v in mr.views.items():
            cols.setdefault(f"lens:{name}", []).append(_VAL.get(v.state, np.nan))
        for pname, fn in POLICIES.items():
            st, _ = fn(mr)
            cols.setdefault(f"policy:{pname}", []).append(_VAL.get(st, np.nan))
        opens.append(o)
        times.append(b["time"])
        ind.update_last_bar(o, b["high"], b["low"], b["close"], b["volume"], b["time"])
        if (k - warm) % 3000 == 0:
            print(f"   … {k - warm}/{len(bars) - warm} bars ({time.time() - t0:.0f}s)", file=sys.stderr)
    out = {k: np.array(v, dtype=float) for k, v in cols.items()}
    out["_open"] = np.array(opens)
    out["_time"] = np.array(times, dtype=object)
    return out


def forward(opens: np.ndarray, times, k: int, pip: float, period_s: int):
    n = len(opens)
    fwd, rng = np.full(n, np.nan), np.full(n, np.nan)
    for i in range(n - k):
        if (times[i + k] - times[i]).total_seconds() != period_s * k:
            continue
        w = opens[i:i + k + 1]
        fwd[i] = (w[-1] - w[0]) / pip
        rng[i] = (w.max() - w.min()) / pip
    return fwd, rng


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv", nargs="+", help="bar CSVs (logs/bars/*.csv)")
    ap.add_argument("--pip", type=float, default=0.01)
    ap.add_argument("--digits", type=int, default=3)
    ap.add_argument("--warm", type=int, default=2000)
    ap.add_argument("--resample", type=int, default=1, metavar="MIN")
    ap.add_argument("--horizons", nargs="+", type=int, default=[30])
    ap.add_argument("--regime-er", nargs=2, type=float, default=[REG_ER_ON, REG_ER_OFF], metavar=("ON", "OFF"))
    ap.add_argument("--out", help="also write the table as CSV")
    a = ap.parse_args()
    paths = sorted({p for pat in a.csv for p in glob.glob(pat)})
    if not paths:
        ap.error("no CSV files matched")
    bars = R.resample(R.load_bars(paths), a.resample)
    if len(bars) <= a.warm:
        ap.error(f"need more than {a.warm} bars, got {len(bars)}")
    period_s = 60 * max(a.resample, 1)
    print(f"{len(bars)} bars (M{max(a.resample, 1)}) {bars[0]['time']} → {bars[-1]['time']}; "
          f"labels from {bars[a.warm]['time']}; efficiency hysteresis {a.regime_er}")
    d = collect(bars, pip=a.pip, digits=a.digits, warm=a.warm, period_s=period_s, regime_er=a.regime_er)
    rows = []
    for k in a.horizons:
        fwd, rng = forward(d["_open"], d["_time"], k, a.pip, period_s)
        ok = np.isfinite(fwd)
        print(f"\nnext {k} bars: all bars mean |move| {np.nanmean(np.abs(fwd)):.2f}p, range {np.nanmean(rng):.2f}p")
        print(f"  {'lens / policy':32s} {'%UP':>5} {'%DN':>5} {'%SIDE':>6} {'%NA':>5} | {'drift p':>8} {'hit%':>5}"
              f" | {'side |mv|':>9} {'range':>6} | {'trend |mv|':>10} {'range':>6}")
        for name, lab in d.items():
            if name.startswith("_"):
                continue
            tr = ok & np.isfinite(lab) & (lab != 0)
            sd = ok & (lab == 0)
            drift = float(np.mean(lab[tr] * fwd[tr])) if tr.any() else np.nan
            hit = 100 * float(np.mean(np.sign(fwd[tr]) == lab[tr])) if tr.any() else np.nan
            r = dict(name=name, k=k, up=100 * np.mean(lab == 1), down=100 * np.mean(lab == -1),
                     side=100 * np.mean(lab == 0), na=100 * np.mean(~np.isfinite(lab)),
                     drift=drift, hit=hit,
                     side_move=float(np.mean(np.abs(fwd[sd]))) if sd.any() else np.nan,
                     side_range=float(np.mean(rng[sd])) if sd.any() else np.nan,
                     trend_move=float(np.mean(np.abs(fwd[tr]))) if tr.any() else np.nan,
                     trend_range=float(np.mean(rng[tr])) if tr.any() else np.nan)
            rows.append(r)
            print(f"  {name:32s} {r['up']:5.1f} {r['down']:5.1f} {r['side']:6.1f} {r['na']:5.1f} | "
                  f"{r['drift']:+8.2f} {r['hit']:5.1f} | {r['side_move']:9.2f} {r['side_range']:6.2f} | "
                  f"{r['trend_move']:10.2f} {r['trend_range']:6.2f}")
    if a.out:
        with open(a.out, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        print(f"\n✅ table → {a.out}")


if __name__ == "__main__":
    main()
