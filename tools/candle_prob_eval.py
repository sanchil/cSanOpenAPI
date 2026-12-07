"""Rank candle-probability methods by accuracy (TASK 61, V1-T73).

For every closed candle t, each method in capp.physics.candle_prob gives
P(buy). Accuracy = AUC of that value for "price is higher N candles later"
(close[t+N] > close[t]); 0.5 = no skill. Also reports the time per candle.

    python tools/candle_prob_eval.py logs/bars/4_M1_*.csv [--resample 5] [--horizons 1 5 20]
"""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import replay as R  # noqa: E402
from capp.physics.candle_prob import CANDLE_PROBS, CandleInput, candle_prob  # noqa: E402


def auc(score: np.ndarray, y: np.ndarray) -> float:
    y = y.astype(bool)
    if y.all() or (~y).all():
        return float("nan")
    r = score.argsort(kind="mergesort").argsort() + 1.0
    return float((r[y].sum() - y.sum() * (y.sum() + 1) / 2) / (y.sum() * (~y).sum()))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("csv", nargs="+")
    ap.add_argument("--resample", type=int, default=1)
    ap.add_argument("--horizons", type=int, nargs="+", default=[1, 5, 20])
    ap.add_argument("--pip", type=float, default=0.01)
    a = ap.parse_args()
    bars = R.resample(R.load_bars(a.csv), a.resample)
    O, H, L, C = (np.array([b[k] for b in bars]) for k in ("open", "high", "low", "close"))
    V = np.array([b["volume"] for b in bars], float)
    tr = np.maximum(H - L, np.maximum(abs(H - np.roll(C, 1)), abs(L - np.roll(C, 1))))
    atr = np.empty_like(tr); atr[0] = tr[0]
    for i in range(1, len(tr)):
        atr[i] = atr[i - 1] + (tr[i] - atr[i - 1]) / 14.0
    vref = np.convolve(V, np.ones(60) / 60, mode="full")[:len(V)]
    n, hmax = len(bars), max(a.horizons)
    idx = np.arange(60, n - hmax)
    print(f"M{a.resample}: {len(idx)} candles; AUC of P(buy) for close[t+N] > close[t] (0.5 = no skill)")
    print(f"{'method':12s}{'shrink':>8s}" + "".join(f"{'N=' + str(h):>8s}" for h in a.horizons) + f"{'µs/candle':>11s}")
    for m in CANDLE_PROBS:
        for shrink in (False, True):
            t0 = time.perf_counter()
            p = np.array([candle_prob(CandleInput(O[i], H[i], L[i], C[i], a.pip,
                                                  V[i] if shrink else float("nan"),
                                                  atr[i - 1] / a.pip if shrink else float("nan"),
                                                  vref[i - 1] if shrink else float("nan")), m)
                          for i in idx])
            us = (time.perf_counter() - t0) / len(idx) * 1e6
            cols = []
            for h in a.horizons:
                fwd = C[idx + h] - C[idx]
                keep = fwd != 0
                cols.append(auc(p[keep], fwd[keep] > 0))
            print(f"{m:12s}{'yes' if shrink else 'no':>8s}" + "".join(f"{x:8.3f}" for x in cols) + f"{us:11.1f}")


if __name__ == "__main__":
    main()
