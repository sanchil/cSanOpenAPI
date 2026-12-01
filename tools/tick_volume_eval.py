#!/usr/bin/env python3
"""
Rank tick-volume metrics by what they say about the next bars (V1-T51, TASK 28).

Input: the per-bar CSVs the trade log writes, logs/tickvol_<day>.csv (bar
OHLC, bar tick count and the live tick-rule counts q_*). Replay bar CSVs
(logs/bars/*.csv) also work, but carry no q_* columns, so only the
bar-based metrics are ranked.

Bar metrics are recomputed here over the whole multi-day series (so the
time-of-day RVOL has its 5-day history even when the live run had less).
Rows are de-duplicated by (symbol, bar time) and sorted.

For every metric and horizon k (default 5 / 15 / 30 bars):
  activity   corr(metric, range of the next k bars), the range in pips.
             Answers "does it predict how much price will move?"
  direction  corr(metric, return over the next k bars) and the sign hit
             rate (metric sign == return sign, zero readings skipped).
             Answers "does it predict which way?"
A forward window that crosses a time gap (host sleep, weekend) is skipped.
No look-ahead: every metric uses bar t and earlier only.

Usage (from the repo root):
  python tools/tick_volume_eval.py logs/tickvol_*.csv
  python tools/tick_volume_eval.py logs/bars/4_M1_*.csv --horizons 5 15
  python tools/tick_volume_eval.py logs/tickvol_*.csv --out logs/tickvol_eval.csv
"""

from __future__ import annotations

import argparse
import csv
import glob
import os
import sys
from datetime import datetime, timedelta
from typing import Dict, List

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from capp import tick_volume as tv  # noqa: E402

NAN = float("nan")


def load(paths: List[str]) -> Dict[str, Dict[str, np.ndarray]]:
    """Rows per symbol, sorted by bar open time, de-duplicated."""
    per: Dict[str, Dict[datetime, dict]] = {}
    for p in paths:
        with open(p, newline="") as f:
            for r in csv.DictReader(f):
                if "close_time" in r:          # tickvol CSV: close time → open time
                    t = datetime.fromisoformat(r["close_time"]) - timedelta(minutes=1)
                    sym, ticks = r.get("symbol", "?"), r.get("bar_ticks", "nan")
                else:                          # replay bar CSV
                    t = datetime.fromisoformat(r["time"])
                    sym, ticks = os.path.basename(p).split("_")[0], r.get("volume", "nan")
                row = {"time": t, "open": r["open"], "high": r["high"], "low": r["low"],
                       "close": r["close"], "ticks": ticks}
                for k in tv.TICK_FIELDS:
                    row[k] = r.get(k, "")
                per.setdefault(sym, {})[t] = row
    out = {}
    for sym, rows in per.items():
        ts = sorted(rows)
        cols: Dict[str, np.ndarray] = {"time": np.array(ts, dtype=object)}
        for k in ("open", "high", "low", "close", "ticks", *tv.TICK_FIELDS):
            cols[k] = np.array([_num(rows[t][k]) for t in ts])
        out[sym] = cols
    return out


def _num(x) -> float:
    try:
        return float(x)
    except (TypeError, ValueError):
        return NAN


# A = activity metric (judge act.corr), D = directional metric (judge
# dir.corr / hit%). VPA is directional: under "rising activity continues,
# fading activity reverses" its sign is the forecast direction.
KIND = {"log_rvol5": "A", "log_rvol15": "A", "log_rvol30": "A", "log_rvol_tod": "A",
        "spike_tod": "A", "effort_ratio_log": "A", "q_n_log_rvol30": "A"}


def metrics(c: Dict[str, np.ndarray], pip: float) -> Dict[str, np.ndarray]:
    with np.errstate(divide="ignore", invalid="ignore"):
        return _metrics(c, pip)


def _metrics(c: Dict[str, np.ndarray], pip: float) -> Dict[str, np.ndarray]:
    times = list(c["time"])
    H, L, C, O, V = c["high"], c["low"], c["close"], c["open"], c["ticks"]
    m: Dict[str, np.ndarray] = {}
    for w in tv.TV_WINDOWS:
        m[f"log_rvol{w}"] = np.log(tv.rvol(V, w))
    rtod = tv.rvol_tod(times, V, tv.TV_TOD_DAYS)
    m["log_rvol_tod"] = np.log(rtod)
    m["spike_tod"] = tv.spike(rtod)
    bp = tv.bar_pressure(H, L, C, V)
    m["clv_imbalance"] = bp["imbalance"]
    m["clv_delta_ema5"] = tv.ema(bp["delta"], 5)
    er = tv.effort_result(H, L, V, 30)
    m["effort_ratio_log"] = np.log(er["ratio"])
    m["vpa_tod"] = tv.vpa(C, rtod, tv.TV_VPA_BARS)
    m["body_pips"] = (C - O) / pip                     # baseline: the bar's own move
    q = {k: c[k] for k in tv.TICK_FIELDS}
    if np.isfinite(q["q_n"]).any():
        up, dn = q["q_up"], q["q_down"]                                   # strict
        up_r = up + np.nan_to_num(q["q_zero_up"])                         # tick rule
        dn_r = dn + np.nan_to_num(q["q_zero_down"])
        m["q_imb"] = q["q_imb"]                      # strict (TickVolumeTracker)
        m["q_imb_rule"] = q["q_imb_rule"]            # zero-ticks inherit direction
        m["q_net"] = q["q_net"]
        for w in (5, 15):
            m[f"q_imb_sum{w}"] = _ratio(_rolling_sum(up, w), _rolling_sum(dn, w))
            m[f"q_imb_rule_sum{w}"] = _ratio(_rolling_sum(up_r, w), _rolling_sum(dn_r, w))
        m["q_pressure_ema"] = q["q_pressure_ema"]    # live EMA(5) of strict imbalance
        m["q_bidup_minus_askdown"] = q["q_bid_up"] - q["q_ask_down"]
        m["q_n_log_rvol30"] = np.log(tv.rvol(q["q_n"], 30))      # quote-count RVOL
        with np.errstate(divide="ignore", invalid="ignore"):
            m["q_coverage"] = np.where(V > 0, q["q_n"] / V, NAN)
    return m


def _ratio(su: np.ndarray, sd: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(su + sd > 0, (su - sd) / (su + sd), NAN)


def _rolling_sum(x: np.ndarray, w: int) -> np.ndarray:
    v = np.nan_to_num(x)
    c = np.concatenate(([0.0], np.cumsum(v)))
    out = np.full(len(v), NAN)
    if len(v) >= w:
        out[w - 1:] = c[w:] - c[:-w]
    return out


def forward(c: Dict[str, np.ndarray], k: int, pip: float):
    """Next-k return and range in pips; NaN when the window crosses a gap."""
    t, H, L, C = c["time"], c["high"], c["low"], c["close"]
    n = len(C)
    ret, rng = np.full(n, NAN), np.full(n, NAN)
    step = timedelta(minutes=1)
    for i in range(n - k):
        if t[i + k] - t[i] != k * step:
            continue
        ret[i] = (C[i + k] - C[i]) / pip
        rng[i] = (H[i + 1:i + k + 1].max() - L[i + 1:i + k + 1].min()) / pip
    return ret, rng


def _corr(a: np.ndarray, b: np.ndarray):
    m = np.isfinite(a) & np.isfinite(b)
    if m.sum() < 30 or np.std(a[m]) == 0 or np.std(b[m]) == 0:
        return NAN, int(m.sum())
    return float(np.corrcoef(a[m], b[m])[0, 1]), int(m.sum())


def _hit(a: np.ndarray, b: np.ndarray) -> float:
    m = np.isfinite(a) & np.isfinite(b) & (a != 0) & (b != 0)
    return float(np.mean(np.sign(a[m]) == np.sign(b[m]))) if m.sum() >= 30 else NAN


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("csv", nargs="+", help="logs/tickvol_*.csv or logs/bars/*.csv")
    ap.add_argument("--horizons", nargs="+", type=int, default=[5, 15, 30])
    ap.add_argument("--pip", type=float, default=0.01)
    ap.add_argument("--out", help="also write the table as CSV")
    a = ap.parse_args()
    paths = sorted({p for pat in a.csv for p in glob.glob(pat)})
    if not paths:
        ap.error("no CSV files matched")
    rows_out = []
    for sym, c in load(paths).items():
        n = len(c["close"])
        days = sorted({t.date() for t in c["time"]})
        print(f"\n[{sym}] {n} bars, {len(days)} days ({days[0]} → {days[-1]}), files={len(paths)}")
        m = metrics(c, a.pip)
        if "q_coverage" in m:
            cov = m.pop("q_coverage")
            qn = np.isfinite(c["q_n"]).sum()
            print(f"  quote coverage: {qn} bars with tick-rule counts; median quotes/bar-ticks "
                  f"{np.nanmedian(cov):.2f} (1.0 = every broker tick seen)")
        fw = {k: forward(c, k, a.pip) for k in a.horizons}
        hdr = "  metric (A=activity, D=direction) " + "".join(
            f"| k={k:<3d} act.corr dir.corr  hit%  n     " for k in a.horizons)
        print(hdr)
        for name, x in m.items():
            line = f"  {name:24s} {KIND.get(name, 'D')}       "
            for k in a.horizons:
                ret, rng = fw[k]
                act, _ = _corr(x, rng)
                dcor, nn = _corr(x, ret)
                hit = _hit(x, ret)
                line += f"| {act:+7.3f} {dcor:+7.3f}  {100 * hit:5.1f} {nn:<6d}"
                rows_out.append({"symbol": sym, "metric": name, "kind": KIND.get(name, "D"),
                                 "k": k, "activity_corr": act,
                                 "direction_corr": dcor, "sign_hit": hit, "n": nn})
            print(line)
    print("\n  act.corr: with next-k range (movement size). dir.corr / hit%: with next-k return"
          " (direction).\n  |corr| < ~0.05 or hit% within ~48–52 is noise at these sample sizes.")
    if a.out:
        with open(a.out, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows_out[0]))
            w.writeheader()
            w.writerows(rows_out)
        print(f"\n✅ table → {a.out}")


if __name__ == "__main__":
    main()
