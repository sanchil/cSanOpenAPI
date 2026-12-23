"""Random-trade benchmark (V1-T161): what a trade with no information looks like on a pair, and whether a
signal's trades sit off it. Offline, no orders, no network. Prices from a bar CSV (logs/bars/<sym>_<TF>_*.csv),
fills at bar opens, everything in pips (USD only for display).

A random trade held N bars has a gross result that is symmetric around 0 with SD ∝ √N and fat tails; the cost
shifts it left (V1-T160). So at each N the benchmark is a known point: win rate, average loss ≈ average
profit, SD ≈ mean. A signal has an edge only if its trades sit off that point at the same holds.

Modes
  null     benchmark per hold N: every bar as an entry, both sides (= the exact random-side average)
             python tools/random_benchmark.py null logs/bars/4_M1_2020-12-09_2026-12-18.csv --holds 15 30 60 --start 2024-01-08
  compare  a signal's trades vs random twins: for every trade, --twins random trades with the same hold, a random
           side and a random entry bar in the same period (or the same UTC hour with --match-hour). Reports
           win rate, gross mean, average loss / profit and their z-scores against the twins.
             python tools/random_benchmark.py compare logs/bars/4_M1_*.csv --trades my_trades.csv
           trades CSV columns: entry_time (ISO, the bar whose OPEN is the fill), side (+1 / -1 / BUY / SELL) and
           either hold_bars or exit_time (the bar whose open is the exit fill). The live journal works as is
           (times floored to the bar, rows without times skipped; a quoted glob joins days):
             python tools/random_benchmark.py compare logs/bars/4_M1_2020-12-09_2026-12-18.csv --trades 'logs/trades_2026-12-*.csv'
  overlay  normalised gross distributions g / SD(g) for several pairs and holds on one chart (PNG) + a shape
           table (kurtosis, Student-t degrees of freedom, share beyond 3 SD)
             python tools/random_benchmark.py overlay logs/bars/4_M1_2020-12-09_2026-12-18.csv logs/bars/1_M1_2023-12-14_2026-12-18.csv \\
                 --holds 15 30 60 --start 2024-01-08 --out logs/random_benchmark_overlay.png

Costs: spread (pips) + commission (USD per round turn) / USD per pip; defaults by symbol id (file prefix):
4 USDJPY pip 0.01, 0.633 USD / pip on 10 k; 1 EURUSD pip 0.0001, 1.0 USD / pip. Swap is left out.
"""
from __future__ import annotations

import argparse
import os
import sys

import numpy as np
import pandas as pd
from scipy import stats

SYMBOLS = {"4": ("USDJPY", 0.01, 0.633), "1": ("EURUSD", 0.0001, 1.0)}


# ------------------------------------------------------------------ data
def load(path: str, start: str | None = None, end: str | None = None, pip: float | None = None,
         usd_per_pip: float | None = None):
    """Bars → dict(name, t (datetime64), o (open in pips), hour, pip, upp, i0, i1)."""
    sym = os.path.basename(path).split("_")[0]
    name, p0, u0 = SYMBOLS.get(sym, (sym, None, None))
    pip = pip or p0
    upp = usd_per_pip or u0
    if pip is None or upp is None:
        raise SystemExit(f"{path}: unknown symbol {sym}; pass --pip and --usd-per-pip")
    d = pd.read_csv(path, usecols=["time", "open"])
    t = pd.to_datetime(d["time"]).values
    i0 = int(np.searchsorted(t, np.datetime64(start))) if start else 0
    i1 = int(np.searchsorted(t, np.datetime64(end))) if end else len(t)
    hour = pd.DatetimeIndex(t).hour.values
    return dict(name=name, path=path, t=t, o=d["open"].values / pip, hour=hour, pip=pip, upp=upp, i0=i0, i1=i1)


def cost_pips(b, spread: float, commission: float) -> float:
    return spread + commission / b["upp"]


def gross_all(b, n: int) -> np.ndarray:
    """Gross pips of every entry bar in [i0, i1) held n bars, both sides."""
    k = np.arange(b["i0"], min(b["i1"], len(b["o"]) - n))
    g = b["o"][k + n] - b["o"][k]
    return np.r_[g, -g]


# ------------------------------------------------------------------ stats
def side_stats(net: np.ndarray) -> dict:
    lo, hi = net[net < 0], net[net > 0]
    return dict(n=len(net), win=float((net > 0).mean()), mean=float(net.mean()),
                loss=float(lo.mean()) if len(lo) else 0.0, loss_sd=float(lo.std()) if len(lo) else 0.0,
                prof=float(hi.mean()) if len(hi) else 0.0, prof_sd=float(hi.std()) if len(hi) else 0.0)


def shape(g: np.ndarray) -> dict:
    z = (g - g.mean()) / g.std()
    dof = stats.t.fit(z[np.random.default_rng(0).choice(len(z), min(len(z), 200_000), replace=False)], floc=0)[0]
    return dict(sd=float(g.std()), mean_abs=float(np.abs(g).mean()), skew=float(stats.skew(g)),
                kurt=float(stats.kurtosis(g)), beyond3=float((np.abs(z) > 3).mean()), t_dof=float(dof))


# ------------------------------------------------------------------ modes
def mode_null(a) -> None:
    for path in a.bars:
        b = load(path, a.start, a.end, a.pip, a.usd_per_pip)
        c = cost_pips(b, a.spread, a.commission)
        span = f"{str(b['t'][b['i0']])[:10]} .. {str(b['t'][b['i1'] - 1])[:10]}"
        print(f"\n{b['name']} {span}  cost {c:.2f} p ({c * b['upp']:.2f} USD)  — random trade per hold, pips")
        print("   N   win    gross SD  E|g|   loss mean ± SD    profit mean ± SD   loss−profit  cost/E|g|  kurt  t-dof  >3SD")
        for n in a.holds:
            g = gross_all(b, n)
            s, sh = side_stats(g - c), shape(g)
            print(f"  {n:4d}  {s['win']:.3f}  {sh['sd']:7.2f}  {sh['mean_abs']:5.2f}  {s['loss']:7.2f} ± {s['loss_sd']:5.2f}"
                  f"   {s['prof']:6.2f} ± {s['prof_sd']:5.2f}   {-s['loss'] - s['prof']:+.3f}      {c / sh['mean_abs']:.3f}"
                  f"   {sh['kurt']:5.1f}  {sh['t_dof']:.2f}  {100 * sh['beyond3']:.2f}%")


def read_trades(path: str, b) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    paths = sorted(__import__("glob").glob(path)) or [path]          # a glob joins several files (live journals)
    tr = pd.concat([pd.read_csv(p) for p in paths], ignore_index=True)
    et = pd.to_datetime(tr["entry_time"], errors="coerce", format="mixed")
    keep = et.notna()
    if "hold_bars" not in tr:
        xt = pd.to_datetime(tr["exit_time"], errors="coerce", format="mixed"); keep &= xt.notna()
    if (~keep).any():
        print(f"⚠️  {int((~keep).sum())} trades without an entry / exit time skipped (e.g. opened before the run)")
    tr, et = tr[keep], et[keep]
    # a fill time inside a bar maps to that bar (live journal times carry seconds): floor to the bar start
    k = np.searchsorted(b["t"], et.dt.floor("min").values)
    side = tr["side"].map(lambda s: 1 if str(s).upper() in ("1", "+1", "BUY", "1.0") else -1).values
    if "hold_bars" in tr:
        n = tr["hold_bars"].astype(int).values
    else:
        n = np.searchsorted(b["t"], xt[keep].dt.floor("min").values) - k
    ok = (k + n < len(b["o"])) & (n > 0)
    if (~ok).any():
        print(f"⚠️  {int((~ok).sum())} trades outside the bars or with hold <= 0 skipped")
    return k[ok], side[ok], n[ok]


def mode_compare(a) -> None:
    b = load(a.bars[0], None, None, a.pip, a.usd_per_pip)
    c = cost_pips(b, a.spread, a.commission)
    k, side, n = read_trades(a.trades, b)
    g = side * (b["o"][k + n] - b["o"][k])
    rng = np.random.default_rng(a.seed)
    lo, hi = int(k.min()), int(k.max())
    tk, tn = [], []
    for kk, nn in zip(k, n):
        if a.match_hour:
            pool = np.flatnonzero(b["hour"][lo:hi + 1] == b["hour"][kk]) + lo
            cand = pool[rng.integers(len(pool), size=a.twins)]
        else:
            cand = rng.integers(lo, hi + 1, size=a.twins)
        tk.append(cand); tn.append(np.full(a.twins, nn))
    tk, tn = np.concatenate(tk), np.concatenate(tn)
    ok = tk + tn < len(b["o"]); tk, tn = tk[ok], tn[ok]
    tg = rng.choice((-1, 1), len(tk)) * (b["o"][tk + tn] - b["o"][tk])
    S, T = side_stats(g - c), side_stats(tg - c)
    m = len(g)
    # z-scores of the signal's statistics against the twins' sampling spread for m trades
    z_mean = (g.mean() - tg.mean()) / (tg.std() / np.sqrt(m))
    z_win = (S["win"] - T["win"]) / np.sqrt(T["win"] * (1 - T["win"]) / m)
    nl, nw = int((g - c < 0).sum()), int((g - c > 0).sum())
    z_loss = (S["loss"] - T["loss"]) / (T["loss_sd"] / np.sqrt(max(nl, 1)))
    z_prof = (S["prof"] - T["prof"]) / (T["prof_sd"] / np.sqrt(max(nw, 1)))
    hold = f"holds median {int(np.median(n))} (min {n.min()}, max {n.max()})"
    print(f"\n{b['name']} {a.trades}: {m} trades, {hold}; twins {len(tg)} ({a.twins} per trade"
          f"{', same UTC hour' if a.match_hour else ''}), cost {c:.2f} p")
    print("                 win     gross mean   net mean    loss mean ± SD     profit mean ± SD")
    for lab, s, gm in (("signal", S, g.mean()), ("random twins", T, tg.mean())):
        print(f"  {lab:13s} {s['win']:.3f}   {gm:+8.3f} p  {s['mean']:+8.3f} p  {s['loss']:7.2f} ± {s['loss_sd']:5.2f}"
              f"   {s['prof']:6.2f} ± {s['prof_sd']:5.2f}")
    print(f"  z vs twins    win {z_win:+.1f}   gross mean {z_mean:+.1f}   loss size {z_loss:+.1f}   profit size {z_prof:+.1f}"
          "   (|z| > 3: off the random benchmark)")
    verdict = "OFF the benchmark" if abs(z_mean) > 3 else "on the benchmark (no edge shown)"
    pays = "covers" if g.mean() > c else "does NOT cover"
    print(f"  verdict: {verdict}; gross {g.mean():+.2f} p per trade {pays} the {c:.2f} p cost;"
          f" net {m and (g - c).sum() * b['upp']:+.0f} USD on 10 k")


def mode_overlay(a) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(13, 5))
    edges = np.linspace(-8, 8, 161); mid = (edges[1:] + edges[:-1]) / 2
    print("\npair     N   SD p   kurt   t-dof  >3SD    quantiles of g / SD  (1 / 5 / 25 / 50 / 75 / 95 / 99 %)")
    styles = ["-", "--", ":", "-."]
    colors = {}
    for path in a.bars:
        b = load(path, a.start, a.end, a.pip, a.usd_per_pip)
        for j, n in enumerate(a.holds):
            g = gross_all(b, n); z = g / g.std(); sh = shape(g)
            q = np.percentile(z, [1, 5, 25, 50, 75, 95, 99])
            print(f"{b['name']} {n:4d}  {sh['sd']:5.2f}  {sh['kurt']:5.1f}  {sh['t_dof']:.2f}  {100 * sh['beyond3']:.2f}%  "
                  + " ".join(f"{x:+.2f}" for x in q))
            h, _ = np.histogram(z, edges, density=True)
            col = colors.setdefault(b["name"], f"C{len(colors)}")
            lab = f"{b['name']} N={n}"
            ax1.plot(mid, h, styles[j % 4], color=col, lw=1.2, label=lab)
            ax2.semilogy(mid, np.maximum(h, 1e-6), styles[j % 4], color=col, lw=1.2, label=lab)
    for ax in (ax1, ax2):
        ax.plot(mid, stats.norm.pdf(mid), color="grey", lw=1, alpha=.7, label="normal")
        ax.plot(mid, stats.t.pdf(mid, 2.6, scale=np.sqrt(.6 / 2.6)), color="black", lw=.8, alpha=.6, label="Student-t 2.6 (unit SD)")
        ax.set_xlabel("gross move over N bars / its SD"); ax.grid(alpha=.3)
    ax1.set_xlim(-3, 3); ax1.set_ylabel("density"); ax1.set_title("Random M1 trades, normalised (centre)")
    ax2.set_ylim(1e-5, 2); ax2.set_title("Same, log scale (tails)"); ax2.legend(fontsize=7, ncol=2)
    fig.tight_layout(); fig.savefig(a.out, dpi=110)
    print(f"\n✅ overlay → {a.out}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("mode", choices=("null", "compare", "overlay"))
    ap.add_argument("bars", nargs="+", help="bar CSV(s); compare uses the first")
    ap.add_argument("--holds", type=int, nargs="+", default=[15, 30, 60])
    ap.add_argument("--start"); ap.add_argument("--end")
    ap.add_argument("--trades", help="compare: trades CSV")
    ap.add_argument("--twins", type=int, default=20)
    ap.add_argument("--match-hour", action="store_true")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--spread", type=float, default=0.3)
    ap.add_argument("--commission", type=float, default=0.70)
    ap.add_argument("--pip", type=float); ap.add_argument("--usd-per-pip", type=float)
    ap.add_argument("--out", default="logs/random_benchmark_overlay.png")
    a = ap.parse_args()
    if a.mode == "compare" and not a.trades:
        ap.error("compare needs --trades")
    {"null": mode_null, "compare": mode_compare, "overlay": mode_overlay}[a.mode](a)


if __name__ == "__main__":
    main()
