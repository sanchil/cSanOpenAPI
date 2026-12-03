"""Offline dataset build (TASK 41): bar CSV(s) → the same DatasetBuilder as live.

  python tools/build_dataset.py logs/bars/4_M1_2026-10-02_2026-12-03.csv [--resample 5]
         [--preset std] [--out logs/datasets/offline] [--swing-pips 10 | --swing-k-atr 2] [--horizon 30]
         [--no-signals]

Bars go through IndData + compute_indicators exactly as in tools/replay.py, one
closed bar at a time. Offline there is no quote (bid / ask empty), no strategy
decision (sig) and no position; pt_sig comes from SanSignals (candle mode)
unless --no-signals (faster). Files rotate by bar day: <out>/<preset>_<day>.csv.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

import replay as R  # noqa: E402

from capp.dataset import PRESETS, DatasetBuilder, DatasetConfig  # noqa: E402
from capp.signals import SanSignals  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv", nargs="+")
    ap.add_argument("--resample", type=int, default=1, help="minutes per bar (M5: 5)")
    ap.add_argument("--warm", type=int, default=None, help="warm-up bars (default: 2000 / 600 / 200 for M1 / M5 / M15+)")
    ap.add_argument("--preset", default="std", choices=tuple(PRESETS))
    ap.add_argument("--out", default="logs/datasets/offline")
    ap.add_argument("--swing-pips", type=float, default=10.0)
    ap.add_argument("--swing-k-atr", type=float, default=None)
    ap.add_argument("--horizon", type=int, default=30)
    ap.add_argument("--no-signals", action="store_true")
    a = ap.parse_args()

    bars = R.resample(R.load_bars(a.csv), a.resample)
    warm = a.warm or {1: 2000, 5: 600}.get(a.resample, 200)
    b = DatasetBuilder(DatasetConfig(preset=a.preset, out_dir=a.out, swing_pips=a.swing_pips,
                                     swing_k_atr=a.swing_k_atr, horizon=a.horizon))
    ind = R._make_ind(warm, 0.01, 3, 4, 60 * a.resample)        # USDJPY (symbol 4), as replay.py
    ind.load_bars(bars[:warm])
    sig = None if a.no_signals else SanSignals(default_shift=1, pt_mode="candle")
    n = 0
    for k in range(warm, len(bars)):
        o = bars[k]["open"]
        ind.append_bar(o, o, o, o, 0.0, bars[k]["time"])        # forming bar; [-2] is the closed one
        R.compute_indicators(ind)
        t_sig = sig.init_sig(ind, shift=1) if sig else None
        n += b.on_bar(ind, 4, "USDJPY", t_sig=t_sig)
        b_ = bars[k]
        ind.update_last_bar(o, b_["high"], b_["low"], b_["close"], b_["volume"], b_["time"])
    n += b.close()
    print(f"✅ {n} rows ({len(bars) - warm} bars) → {a.out}/{a.preset}_<day>.csv")


if __name__ == "__main__":
    main()
