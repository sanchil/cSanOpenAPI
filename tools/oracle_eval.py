#!/usr/bin/env python3
"""
Hindsight profit ceilings per timeframe: a scale for bot efficiency (TASK 92, V1-T104).

For each timeframe and period it measures what a perfect trader could have made on
USDJPY with one 10k position at a time, after costs (0.3 p spread + 0.70 USD per
round turn ≈ 1.41 p), on bar closes:
  oracle   capp.physics.metrics.oracle_max_profit: exact best result, any swing
           larger than the cost (the absolute ceiling).
  zz<k>    capp.physics.metrics.zigzag_profit: BUY every prominent trough, SELL
           every prominent peak, "prominent" = reversal >= k × ATR21 of that
           timeframe (k = 1, 2, 4): a ceiling for a swing trader.
Bot efficiency = bot net / ceiling for the same timeframe and period.

  python tools/oracle_eval.py                    # default data set below → docs/oracle_readings.csv
  python tools/oracle_eval.py --out /tmp/x.csv

Inputs (logs/bars): the one-year M1 file (M1, and M5 / M30 resampled from it), native
M15 2018–26 (M30 multi-year from it), H1 2011–26, H4 2007–26, D1 1989–2026. Periods:
the common one-year window of the M1 file ("1y") and every full calendar year.
"""
from __future__ import annotations

import argparse
import csv
import os
import sys
from datetime import datetime

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))
from replay import load_bars, resample  # noqa: E402
from capp.physics.metrics import oracle_max_profit, zigzag_profit  # noqa: E402

PIP, UPP = 0.01, 0.633                     # USDJPY pip, USD per pip on 10k (repo convention)
COST = 0.3 + 0.70 / UPP                    # pips per round turn
KS = (1.0, 2.0, 4.0)
B = os.path.join(ROOT, "logs", "bars")
M1 = "4_M1_2025-12-03_2026-12-04.csv"
SETS = [  # (tf, minutes, file, resample?)
    ("M1", 1, M1, False), ("M5", 5, M1, True), ("M15", 15, "4_M15_2018-11-12_2026-12-10.csv", False),
    ("M30", 30, "4_M15_2018-11-12_2026-12-10.csv", True), ("H1", 60, "4_H1_2011-07-06_2026-12-10.csv", False),
    ("H4", 240, "4_H4_2007-01-02_2026-12-09.csv", False), ("D1", 1440, "4_D1_1989-05-27_2026-12-07.csv", False),
]


def atr_pips(bars, n=21):
    h = np.array([b["high"] for b in bars]); lo = np.array([b["low"] for b in bars])
    c = np.array([b["close"] for b in bars])
    tr = np.maximum(h[1:], c[:-1]) - np.minimum(lo[1:], c[:-1])
    tr = np.concatenate([[h[0] - lo[0]], tr]) / PIP
    cs = np.cumsum(tr)
    out = np.empty_like(tr)
    out[:n] = cs[:n] / np.arange(1, n + 1)
    out[n:] = (cs[n:] - cs[:-n]) / n
    return out


def reading(tf, period, bars, atr):
    c = np.array([b["close"] for b in bars]) / PIP
    o = oracle_max_profit(c, COST)
    row = dict(tf=tf, period=period, start=bars[0]["time"].date(), end=bars[-1]["time"].date(),
               bars=len(bars), atr_med=round(float(np.median(atr)), 2), cost_atr=round(COST / float(np.median(atr)), 3),
               oracle_pips=round(o.pips, 1), oracle_usd=round(o.pips * UPP), oracle_trades=o.trades)
    for k in KS:
        z = zigzag_profit(c, atr, k, COST)
        row[f"zz{k:g}_usd"] = round(z.pips * UPP); row[f"zz{k:g}_legs"] = z.legs
        row[f"zz{k:g}_leg_pips"] = round(z.mean_leg_pips, 1)
    return row


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=os.path.join(ROOT, "docs", "oracle_readings.csv"))
    a = ap.parse_args()
    m1 = load_bars([os.path.join(B, M1)])
    w0, w1 = m1[0]["time"], m1[-1]["time"]
    rows = []
    for tf, m, f, rs in SETS:
        bars = load_bars([os.path.join(B, f)])
        if rs:
            bars = resample(bars, m)
        atr = atr_pips(bars)
        idx = [i for i, b in enumerate(bars) if w0 <= b["time"] <= w1]
        if idx:
            rows.append(reading(tf, "1y", bars[idx[0]:idx[-1] + 1], atr[idx[0]:idx[-1] + 1]))
        years = sorted({b["time"].year for b in bars})
        for y in years:
            ii = [i for i, b in enumerate(bars) if b["time"].year == y]
            first, last = bars[ii[0]]["time"], bars[ii[-1]]["time"]
            if first > datetime(y, 1, 8, tzinfo=first.tzinfo) or last < datetime(y, 12, 24, tzinfo=last.tzinfo):
                continue                                    # full calendar years only
            rows.append(reading(tf, str(y), bars[ii[0]:ii[-1] + 1], atr[ii[0]:ii[-1] + 1]))
        print(f"✅ {tf}: {len(bars)} bars, {sum(r['tf'] == tf for r in rows)} readings")
    with open(a.out, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader(); w.writerows(rows)
    print(f"✅ {len(rows)} readings → {a.out}")


if __name__ == "__main__":
    main()
