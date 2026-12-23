"""KineticV3 replay with a signal timeframe (V1-T159): slopes / ATR read on --signal-tf bars, trades on the
execution bars (the CSV's own timeframe, or --exec-tf built from it). No orders, no network.

Decisions come from the last closed execution bar and the last COMPLETED signal bar; fills at the next
execution bar's open. One position, an opposite signal only closes (re-entry on a later bar), CLOSE on
the rule's exit (t133: both slopes inside the flat level); t133 waits one bar after an exit before a new entry
(TASK 151 / 152; --wait 0 for the older runs). Costs: spread (pips) + commission (USD) per
round turn; swap is left out unless --swap-long / --swap-short (USD per night per position) are given.

  python tools/kv3_replay.py logs/bars/4_M1_2023-12-13_2026-12-18.csv --signal-tf M30 --pair 10 15 --bars 3 5 --levels 0.12 0.03
  python tools/kv3_replay.py logs/bars/4_M1_*.csv --signal-tf H1 --pair 2 5 --bars 5 5 --grid
  python tools/kv3_replay.py logs/bars/4_M15_2018-11-12_2026-12-10.csv --pair 15 30 --bars 5 5 --levels 0.12 0.02   # own timeframe
"""
from __future__ import annotations

import argparse
import os
import sys
from collections import Counter

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np

from replay import load_bars, load_gate, resample
from capp.signals.kinetic_v3 import KineticV3Sig, kv3_signal_tf
from csys.ctypes import SIG

TF_MIN = {"M1": 1, "M5": 5, "M15": 15, "M30": 30, "H1": 60, "H4": 240, "D1": 1440}
GRID = [(tl, fl) for tl in (.08, .12, .2) for fl in (.02, .03, .05)]


def _tf(s: str) -> int:
    s = s.upper()
    if s in TF_MIN:
        return TF_MIN[s]
    return int(s)


def native_minutes(bars) -> int:
    c = Counter(b2["utc_minutes"] - b1["utc_minutes"] for b1, b2 in zip(bars[:2000], bars[1:2001]))
    return c.most_common(1)[0][0]


def replay(bars, exec_min, sig_min, pip, pair, sbars, tl, fl, rule, spread, comm, upp, swap_long, swap_short, start=None,
           gate=None, loss_clock=0, hold=False, wait=None):
    T = [b["time"] for b in bars]
    O = np.array([b["open"] for b in bars]) / pip
    Cp = np.array([b["close"] for b in bars]) / pip
    fs, ss, a, _ = kv3_signal_tf(T, [b["open"] for b in bars], [b["high"] for b in bars], [b["low"] for b in bars],
                                 [b["close"] for b in bars], pip, sig_min, exec_min, pair[0], pair[1], sbars[0], sbars[1])
    sig = KineticV3Sig(tl, fl, unit="atr", rule=rule, wait_bars=wait)
    s0 = 1 if start is None else next((i for i, t in enumerate(T) if t.isoformat() >= start), len(T))
    s0 = max(s0, 1)
    pos = None
    cost_p = spread + comm / upp
    lcnt = 0                                          # closes in a row with net < 0 (TASK 139 loss clock)
    trades = []                                       # (net usd, gross pips, hours, entry year, side, entry time, exit time)

    def close(k, price):
        sd, e, k0 = pos
        g = sd * (price - e)
        nights = (T[k].date() - T[k0].date()).days
        sw = nights * (swap_long if sd > 0 else swap_short)
        trades.append(((g - spread) * upp - comm + sw, g, (T[k] - T[k0]).total_seconds() / 3600, T[k0].year, sd, T[k0], T[k]))

    for k in range(s0, len(bars)):
        j = k - 1
        side = SIG.NOSIG if pos is None else (SIG.BUY if pos[0] > 0 else SIG.SELL)
        r = sig.update(float(fs[j]), float(ss[j]), side, atr_pips=float(a[j]))
        if pos is not None:
            if loss_clock:
                lcnt = lcnt + 1 if pos[0] * (Cp[j] - pos[1]) - cost_p < 0 else 0
            if (loss_clock and lcnt >= loss_clock) or (not hold and (
                    r.action == SIG.CLOSE or (r.action in (SIG.BUY, SIG.SELL) and r.action != side))):
                close(k, O[k])
                pos = None
            continue
        if r.action in (SIG.BUY, SIG.SELL) and (gate is None or gate.get(T[j], True)):   # V1-T165 entry gate
            pos = (1 if r.action == SIG.BUY else -1, O[k], k)
            lcnt = 0
    open_at_end = pos is not None
    if pos is not None:
        close(len(bars) - 1, Cp[-1])
    return trades, open_at_end


def report(tag, trades, open_at_end):
    if not trades:
        print(f"  {tag:14s} no trades")
        return 0.0
    net = np.array([t[0] for t in trades])
    by = {}
    for t in trades:
        by[t[3]] = by.get(t[3], 0.0) + t[0]
    eq = np.cumsum(net)
    dd = float((np.maximum.accumulate(np.r_[0.0, eq])[1:] - eq).max())
    years = " ".join(f"{y}:{v:+.0f}" for y, v in sorted(by.items()))
    print(f"  {tag:14s} trades {len(trades):5d}  net {net.sum():+9.2f} USD  gross {np.mean([t[1] for t in trades]):+6.2f} p/trade  "
          f"win {np.mean(net > 0):.2f}  worst {net.min():+7.2f}  maxDD {dd:7.1f}  hold med {np.median([t[2] for t in trades]):5.1f} h"
          f"{'  (open at end)' if open_at_end else ''}\n  {'':14s} years {years}")
    return float(net.sum())


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("csv", nargs="+", help="bar CSVs (tools/replay.py --fetch format)")
    ap.add_argument("--exec-tf", default=None, help="execution timeframe built from the CSV (default: the CSV's own)")
    ap.add_argument("--signal-tf", default=None, help="signal timeframe M1..D1 or minutes (default: = execution)")
    ap.add_argument("--pair", nargs=2, type=int, default=(5, 15), metavar=("FAST", "SLOW"), help="SMMA periods")
    ap.add_argument("--bars", nargs=2, type=int, default=(3, 5), metavar=("FB", "SB"), help="slope bars")
    ap.add_argument("--levels", nargs=2, type=float, default=(0.12, 0.03), metavar=("TL", "FL"), help="ATR fractions")
    ap.add_argument("--grid", action="store_true", help="run the 9-level grid (TL .08/.12/.2 × FL .02/.03/.05)")
    ap.add_argument("--rule", default="t133", choices=("v3", "t133"))
    ap.add_argument("--start", default=None, help="first entry time (ISO), e.g. 2024-01-08")
    ap.add_argument("--pip", type=float, default=0.01)
    ap.add_argument("--spread", type=float, default=0.3, help="pips per round turn")
    ap.add_argument("--commission", type=float, default=0.70, help="USD per round turn")
    ap.add_argument("--usd-per-pip", type=float, default=0.633, help="10k USDJPY ≈ 0.633; EURUSD 1.0")
    ap.add_argument("--swap-long", type=float, default=0.0, help="USD per night, long (default 0 = not modelled)")
    ap.add_argument("--swap-short", type=float, default=0.0, help="USD per night, short")
    ap.add_argument("--gate", default=None, help="entry gate CSV time,allow (execution closed-bar time; 0 blocks entries, V1-T165)")
    ap.add_argument("--loss-clock", type=int, default=0, help="also close after N execution closes in a row at a net loss "
                    "(a close at net >= 0 restarts the count; TASK 139 / V1-T168)")
    ap.add_argument("--hold", action="store_true", help="ignore the signal's CLOSE / opposite exits (with --loss-clock: "
                    "the loss clock is the only exit)")
    ap.add_argument("--wait", type=int, default=None, help="bars without entry after an exit (default: the rule's, "
                    "t133 1 / v3 0, TASK 152; --wait 0 reproduces the V1-T158..T168 numbers)")
    ap.add_argument("--trades-out", default=None, help="write the trades to this CSV (with --grid one file per level: _<TL>_<FL>.csv)")
    a = ap.parse_args()
    bars = load_bars(a.csv)
    nat = native_minutes(bars)
    em = _tf(a.exec_tf) if a.exec_tf else nat
    if em % nat:
        sys.exit(f"--exec-tf must be a multiple of the CSV's {nat} min")
    if em > nat:
        bars = resample(bars, em)
    sm = _tf(a.signal_tf) if a.signal_tf else em
    print(f"KineticV3 {a.rule}: execution {em} min, signal {sm} min, pair {a.pair[0]}/{a.pair[1]}, slope bars "
          f"{a.bars[0]}/{a.bars[1]}, wait {KineticV3Sig(0.2, 0.1, rule=a.rule, wait_bars=a.wait).wait_bars} bar(s){f', loss clock {a.loss_clock}' if a.loss_clock else ''}{', hold (no signal exit)' if a.hold else ''}, {len(bars)} bars {bars[0]['time']:%Y-%m-%d} → {bars[-1]['time']:%Y-%m-%d}, "
          f"cost {a.spread} p + {a.commission} USD{'' if a.swap_long or a.swap_short else ', no swap'}")
    levels = GRID if a.grid else [tuple(a.levels)]
    gate = load_gate(a.gate) if a.gate else None
    nets = []
    for i, (tl, fl) in enumerate(levels):
        tr, op = replay(bars, em, sm, a.pip, a.pair, a.bars, tl, fl, a.rule, a.spread, a.commission,
                        a.usd_per_pip, a.swap_long, a.swap_short, a.start, gate, a.loss_clock, a.hold, a.wait)
        nets.append(report(f"{tl}/{fl}", tr, op))
        if a.trades_out:
            import csv as _csv
            with open(a.trades_out if len(levels) == 1 else a.trades_out.replace(".csv", f"_{tl}_{fl}.csv"), "w", newline="") as fh:
                w = _csv.writer(fh)
                w.writerow(["entry_time", "side", "exit_time", "net_usd", "pips", "hours"])
                for t in tr:
                    w.writerow([t[5].isoformat(), "BUY" if t[4] > 0 else "SELL", t[6].isoformat(), round(t[0], 3), round(t[1], 2), round(t[2], 2)])
    if len(nets) > 1:
        print(f"  median net {np.median(nets):+.0f} USD, positive at {sum(x > 0 for x in nets)} / {len(nets)} levels")


if __name__ == "__main__":
    main()
