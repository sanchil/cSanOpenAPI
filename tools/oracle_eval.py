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
  python tools/oracle_eval.py --symbol 1 --trades-dir logs/oracle   # EURUSD (V1-T169) → docs/oracle_readings_eurusd.csv,
                                                 # plus the hindsight trades (oracle, zz1 / 2 / 4) per timeframe
  python tools/oracle_eval.py --m1 4_M1_2023-12-13_2026-12-18.csv --trades-dir logs/oracle
                                                 # USDJPY on the EURUSD basis (every TF from one M1 file, same periods)
                                                 # → docs/oracle_readings_usdjpy_m1.csv (V1-T169 follow-up)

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
from capp.physics.metrics import oracle_max_profit, oracle_trades, zigzag_profit, zigzag_trades  # noqa: E402

PIP, UPP = 0.01, 0.633                     # USDJPY pip, USD per pip on 10k (repo convention)
COST = 0.3 + 0.70 / UPP                    # pips per round turn
KS = (1.0, 2.0, 4.0)
B = os.path.join(ROOT, "logs", "bars")
M1 = "4_M1_2025-12-03_2026-12-04.csv"
# EURUSD (V1-T169): every timeframe built from the three-year M1 file (D1 on UTC days); full calendar years,
# plus 2026 to date and the 2025-26 window
M1_EU = "1_M1_2023-12-14_2026-12-18.csv"
SETS_EU = [(tf, m, M1_EU, m > 1) for tf, m in (("M1", 1), ("M5", 5), ("M15", 15), ("M30", 30), ("H1", 60), ("H4", 240),
                                               ("D1", 1440))]
WINDOWS_EU = [("2026ytd", "2026-01-01"), ("2025-26", "2025-01-01")]
SYMBOLS = {"4": dict(pip=0.01, upp=0.633, m1=M1, out="oracle_readings.csv", windows=[]),
           "1": dict(pip=0.0001, upp=1.0, m1=M1_EU, out="oracle_readings_eurusd.csv", windows=WINDOWS_EU)}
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


def write_trades(path, bars, trades, upp):
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["entry_time", "exit_time", "side", "entry", "exit", "pips", "net_pips", "net_usd", "bars"])
        for t in trades:
            w.writerow([bars[t.entry]["time"].isoformat(), bars[t.exit]["time"].isoformat(), "BUY" if t.side > 0 else "SELL",
                        bars[t.entry]["close"], bars[t.exit]["close"], round(t.pips, 2), round(t.pips - COST, 2),
                        round((t.pips - COST) * upp, 3), t.exit - t.entry])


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
    ap.add_argument("--out", default=None, help="default docs/oracle_readings.csv (USDJPY) / oracle_readings_eurusd.csv")
    ap.add_argument("--symbol", default="4", choices=sorted(SYMBOLS), help="4 USDJPY (default) | 1 EURUSD")
    ap.add_argument("--m1", default=None, help="build every timeframe from this M1 file in logs/bars (periods: full "
                    "years, 2026ytd, 2025-26), as the EURUSD default; USDJPY → docs/oracle_readings_usdjpy_m1.csv")
    ap.add_argument("--trades-dir", default=None, help="also write the hindsight trades (oracle, zz1 / 2 / 4) of the last "
                    "window per timeframe: <dir>/<symbol>_<tf>_<period>_<method>.csv (git-ignored under logs/)")
    a = ap.parse_args()
    global PIP, UPP, COST
    sy = dict(SYMBOLS[a.symbol])
    if a.m1:
        sy.update(m1=a.m1, windows=WINDOWS_EU, out=sy["out"] if a.symbol == "1" else "oracle_readings_usdjpy_m1.csv")
    PIP, UPP = sy["pip"], sy["upp"]
    COST = 0.3 + 0.70 / UPP
    out = a.out or os.path.join(ROOT, "docs", sy["out"])
    m1_based = a.symbol == "1" or bool(a.m1)
    sets = [(tf, m, sy["m1"], rs) for tf, m, _, rs in SETS_EU] if m1_based else SETS
    m1 = load_bars([os.path.join(B, sy["m1"])])
    w0, w1 = m1[0]["time"], m1[-1]["time"]
    rows = []
    for tf, m, f, rs in sets:
        bars = m1 if f == sy["m1"] else load_bars([os.path.join(B, f)])
        if rs:
            bars = resample(bars, m)
        atr = atr_pips(bars)
        idx = [i for i, b in enumerate(bars) if w0 <= b["time"] <= w1]
        if idx and not m1_based:
            rows.append(reading(tf, "1y", bars[idx[0]:idx[-1] + 1], atr[idx[0]:idx[-1] + 1]))
        years = sorted({b["time"].year for b in bars})
        for y in years:
            ii = [i for i, b in enumerate(bars) if b["time"].year == y]
            first, last = bars[ii[0]]["time"], bars[ii[-1]]["time"]
            if first > datetime(y, 1, 8, tzinfo=first.tzinfo) or last < datetime(y, 12, 24, tzinfo=last.tzinfo):
                continue                                    # full calendar years only
            rows.append(reading(tf, str(y), bars[ii[0]:ii[-1] + 1], atr[ii[0]:ii[-1] + 1]))
        for name, since in sy["windows"]:
            ii = [i for i, b in enumerate(bars) if b["time"].isoformat() >= since]
            seg, sa = bars[ii[0]:ii[-1] + 1], atr[ii[0]:ii[-1] + 1]
            rows.append(reading(tf, name, seg, sa))
            if a.trades_dir and name == sy["windows"][-1][0]:
                os.makedirs(a.trades_dir, exist_ok=True)
                c = np.array([b["close"] for b in seg]) / PIP
                write_trades(os.path.join(a.trades_dir, f"{a.symbol}_{tf}_{name}_oracle.csv"), seg, oracle_trades(c, COST), UPP)
                for k in KS:
                    write_trades(os.path.join(a.trades_dir, f"{a.symbol}_{tf}_{name}_zz{k:g}.csv"), seg,
                                 zigzag_trades(c, sa, k), UPP)
        print(f"✅ {tf}: {len(bars)} bars, {sum(r['tf'] == tf for r in rows)} readings")
    with open(out, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]))
        w.writeheader(); w.writerows(rows)
    print(f"✅ {len(rows)} readings → {out}")


if __name__ == "__main__":
    main()
