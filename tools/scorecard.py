"""Scorecard (V1-T209; user, 2026-12-29): one ruler for every signal: trade or not, trade side, trade top, trade bottom.

Terrain signals (trend huggers, from t1) and raider signals (coin-toss view) are built from the same parts, so each part gets
its own score against chance. The rules of a signal are fixed before the run; nothing is tuned here.

  gate    did it pick moments with room? |move| over the main horizon after the entry against all bars of the same year and
          New York hour (1.00 = an ordinary moment). Room is not direction.
  side    did it pick the right way? gross pips its way a fixed time after the entry, whatever its exit did, less the year's
          drift. A coin gives 0. Main horizon: terrain 240 min, raider 15 min; the others are shown for reference.
  top     its exits in profit (after costs) against random exits in profit: same entries, the signal's own loss exits kept,
          profit bars left at the signal's own rate (as many exits per bar in profit). Exact mean, no sampling.
  bottom  the same for its exits not in profit, the signal's own profit exits kept.
  exits   both together.
  after   what price did in the main horizon after it left, its way: negative = leaving was right, positive = left too early.
  t       mean over its standard error, trades of the same two days counted as one block. 'better' needs t >= 2 and a plus
          in two thirds of the years, 'worse' the mirror; everything else is a coin. With 20 numbers one passes by luck.

A part that beats chance need not earn its cost: compare the pips with the cost line. Closed-bar signals only: exits inside a
bar need ticks (V1-T207). Random exits past the signal's own exit run on, at most to its longest trade.
--max-days D closes any trade after D trading days, a stand-in for the hand that clears stuck trades (guard has no loss close, and
one stuck trade ends its test). Those closes count in net, but not as the signal's own top or bottom. A trade still open at the
end is shown with its open loss and is not in net.
New York 16-19 h entries and exits (rollover spreads, V1-T204) are left out of gate, side and after; net has them.

Signals  kinetic (KineticV4 defaults, terrain) · guard (candle vote in, profit retention out, raider) · candle (candle vote in,
         CLOSE / opposite out, raider) · coin (random control) · or --trades CSV --family terrain | raider
         (entry_time, side, exit_time; tools/replay.py --trades-out writes it)
Examples
  python tools/scorecard.py logs/bars/4_M1_2020-12-09_2026-12-18.csv --tf M15 --start 2021-01-04 --signals kinetic coin
  python tools/scorecard.py logs/bars/1_M1_2023-12-14_2026-12-18.csv --tf M1 --start 2024-01-08 --signals guard candle
  python tools/scorecard.py logs/bars/4_M1_2020-12-09_2026-12-18.csv --tf M5 --trades my.csv --family raider --out cards.csv
Costs = spread + commission (USDJPY 1.41 p, EURUSD 1.0 p); net includes swap (V1-T103 model).
"""
from __future__ import annotations

import argparse
import os
import sys

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

from exit_bench import SYMBOLS, Bench, Market, base_csv, load, slope, smma  # noqa: E402

FAMILY = {"kinetic": "terrain", "guard": "raider", "candle": "raider", "coin": "raider"}
MAIN = {"terrain": 240, "raider": 15}            # minutes
HORIZONS = (15, 60, 240, 480)
ARM, KEEP, GUARD_PIPS = 1.2 * 2.2, 0.95, 5.0     # closeOnProfitPercentageSIG and the guard phase, as live


# ------------------------------------------------------------------ signals → trades (entry row, exit row, side), fills at opens
def run_kinetic(mk, t0, limit=1 << 40):
    """KineticV4Sig defaults, vectorised (capp/signals/kinetic_v4.py is the spec)."""
    from capp.signals import kinetic_v4 as K
    pf, ps, pb = K.kv4_periods(mk.m)
    fs, ss, bs = (slope(smma(mk.c, p), b) / mk.atr for p, b in ((pf, K.KV4_FAST_BARS), (ps, K.KV4_SLOW_BARS), (pb, K.KV4_BASE_BARS)))
    w = K.kv4_window(mk.m)
    lev = lambda x, q: pd.Series(np.abs(x)).rolling(w, min_periods=w // 2).quantile(q).shift(1).to_numpy()
    tl, tlb = lev(ss, K.KV4_TRADE_Q), lev(bs, K.KV4_BASE_Q)
    with np.errstate(invalid="ignore"):
        up = (ss >= tl) & (fs > K.KV4_FLAT) & (bs >= K.KV4_GATE * tlb)
        dn = (ss <= -tl) & (fs < -K.KV4_FLAT) & (bs <= -K.KV4_GATE * tlb)
        flat = (np.abs(fs) <= K.KV4_FLAT) & (np.abs(ss) <= K.KV4_FLAT) & (np.abs(bs) <= tlb / 6)
    sig = (up.astype(int) - dn.astype(int)).tolist()
    flat, pos, e, allow, out = flat.tolist(), 0, 0, t0, []
    for t in range(t0, mk.n - 1):
        if pos:
            if sig[t] == -pos or flat[t] or t + 1 - e >= limit:
                out.append((e, t + 1, pos)); pos, allow = 0, t + 2
        elif sig[t] and t >= allow:
            pos, e = sig[t], t + 1
    return out, (e, pos) if pos else None


def candle_vote(mk):
    """(vote: 1 BUY, -1 SELL, 2 CLOSE, 0 none; strong enough to enter) per bar (body_vote.py, entry gate 0.6)."""
    top, bot = np.maximum(mk.o, mk.c), np.minimum(mk.o, mk.c)
    eps = 1e-6                                   # pips; equal prices cast no vote
    p, q, W = np.zeros(mk.n), np.zeros(mk.n), 0.0
    for j in range(1, 6):
        w = 0.75 ** (j - 1)
        W += w
        for acc, x in ((p, top), (q, bot)):
            d = x[j:] - x[:-j]
            acc[j:] += w * ((d > eps).astype(float) - (d < -eps))
    p, q = p / W, q / W
    ma = smma(mk.c, 14)
    trend = np.r_[np.zeros(5), np.sign(ma[5:] - ma[:-5])]
    side = np.where(np.sign(p) == np.sign(q), np.sign(p), 0)
    vote = np.where((side == 0) | (trend == 0), 0, np.where(side == trend, side, 2)).astype(int)
    return vote, np.minimum(side * p, side * q) >= 0.6 - 1e-12


def run_vote(mk, t0, guard, limit=1 << 40):
    vote, strong = candle_vote(mk)
    v, st, o, c = vote.tolist(), strong.tolist(), mk.o.tolist(), mk.c.tolist()
    pos, e, best, out = 0, 0, 0.0, []
    for t in range(t0, mk.n - 1):
        if pos:
            shut = v[t] == 2 or v[t] == -pos
            if guard:
                up = pos * (c[t] - o[e])
                best = max(best, up)
                shut = (KEEP * best > ARM and up < KEEP * best - 1e-9) or (best >= GUARD_PIPS - 1e-9 and shut)
            if shut or t + 1 - e >= limit:
                out.append((e, t + 1, pos)); pos = 0
        elif v[t] in (1, -1) and st[t]:
            pos, e, best = v[t], t + 1, -1e9
    return out, (e, pos) if pos else None


def run_coin(mk, t0, limit=1 << 40, seed=0):
    """Control: random moments, sides and exits (own rates in profit and in loss)."""
    r = np.random.default_rng(seed)
    a, s, x, c, o = r.random(mk.n), r.choice((-1, 1), mk.n), r.random(mk.n), mk.c, mk.o
    pos, e, out = 0, 0, []
    for t in range(t0, mk.n - 1):
        if pos:
            if x[t] < (0.10 if pos * (c[t] - o[e]) > 1.4 else 0.04) or t + 1 - e >= limit:
                out.append((e, t + 1, pos)); pos = 0
        elif a[t] < 0.05:
            pos, e = int(s[t]), t + 1
    return out, (e, pos) if pos else None


SIGNALS = {"kinetic": run_kinetic, "guard": lambda mk, t0, lim=1 << 40: run_vote(mk, t0, True, lim),
           "candle": lambda mk, t0, lim=1 << 40: run_vote(mk, t0, False, lim),
           "coin": run_coin}


# ------------------------------------------------------------------ scores
def block_t(x, day):
    """Mean over its standard error, two-day blocks."""
    if x.size < 10 or x.std() == 0:
        return np.nan
    _, k = np.unique(day, return_inverse=True)
    s = np.bincount(k, x - x.mean())
    return x.mean() / (np.sqrt((s ** 2).sum()) / x.size)


def random_exits(mk, E, X, S, cost, last, forced):
    """Exact mean gross of random exits per trade: (both parts, only the top random, only the bottom random), and in-profit flag.

    The signal's exits happen at the close X − 1. Rates: exits per bar in profit, exits per bar not in profit. Where one part
    is random, the other keeps the signal's own exit if it came first, and runs at its own rate after the signal's exit."""
    n = E.size
    won = S * (mk.c[X - 1] - mk.o[E]) > cost
    rows = np.zeros(2)
    for e, x, s in zip(E, X, S):
        p = s * (mk.c[e:x] - mk.o[e]) > cost
        rows += p.sum(), (~p).sum()
    hp, hl = (won & ~forced).sum() / max(rows[0], 1), (~won & ~forced).sum() / max(rows[1], 1)
    out = np.zeros((n, 3))
    for i in range(n):
        e, d, s = E[i], X[i] - 1 - E[i], S[i]                      # d = own decision row, counted from the entry bar
        alive, a, size = np.ones(3), 0, 256
        cap = min(last, mk.n - 2 - e)
        while a < cap and alive.max() > 1e-4:
            b = min(a + size, cap)
            k = np.arange(a, b)
            p = s * (mk.c[e + k] - mk.o[e]) > cost
            H = np.empty((3, k.size))
            H[0] = np.where(p, hp, hl)
            H[1] = np.where(p, hp, np.where(k < d, 0.0, hl))        # top random, own bottom
            H[2] = np.where(p, np.where(k < d, 0.0, hp), hl)        # bottom random, own top
            if a <= d < b and not forced[i]:
                H[1 if not won[i] else 2, d - a] = 1.0              # the kept part's own exit
            g = s * (mk.o[e + k + 1] - mk.o[e])
            live = np.cumprod(1 - H, axis=1)
            before = np.c_[np.ones(3), live[:, :-1]] * alive[:, None]
            out[i] += (before * H * g).sum(1)
            alive = alive * live[:, -1]
            a, size = b, size * 2
        out[i] += alive * s * (mk.o[e + a] - mk.o[e])
    return out, won, (hp, hl)


def scorecard(mk, trades, family, cost, upp, swap, limit=1 << 40):
    """dict of numbers per part; trades = (entry row, exit row, side); limit = longest trade in bars (--max-days)."""
    E, X, S = (np.array(v) for v in zip(*trades))
    yr, day = mk.year[E], mk.t[E].astype("datetime64[D]").astype(int) // 2
    ny = pd.DatetimeIndex(mk.t).tz_localize("UTC").tz_convert("America/New_York").hour.to_numpy()
    roll = (ny >= 16) & (ny < 19)
    key = mk.year * 24 + ny
    before = np.arange(mk.n) < E[0]                                 # references use the tested period only
    forced = X - E >= limit
    net = Bench(mk, trades, cost, upp, swap, sorted(set(yr)), 1).base_net if len(trades) < 400000 else None
    gross = S * (mk.o[X] - mk.o[E])

    def cell(x, m=None):
        m = np.ones(E.size, bool) if m is None else m
        x = x[m]
        ys = [x[yr[m] == y].mean() for y in np.unique(yr[m]) if (yr[m] == y).sum() >= 10]
        return dict(p=float(x.mean()) if x.size else np.nan, t=float(block_t(x, day[m])), n=int(m.sum()), yes=sum(v > 0 for v in ys), years=len(ys))

    def move(minutes):
        q = max(1, round(minutes / mk.m))
        f = np.full(mk.n, np.nan)
        f[:-q] = mk.o[q:] - mk.o[:-q]
        return f
    main = MAIN[family]
    r = dict(n=E.size, net=float(net.sum()), gross=float(gross.mean()), win=float((net > 0).mean()), worst=float(net.min()),
             per_day=E.size / max(1, np.unique(mk.t[mk.t >= mk.t[E[0]]].astype("datetime64[D]")).size), hold=float(np.median(X - E) * mk.m),
             main=main, cost=cost, roll=float(roll[E].mean()), side={})
    for h in sorted({main, *HORIZONS}):
        f = move(h)
        ok = np.isfinite(f[E]) & ~roll[E]
        drift = pd.Series(np.where(before, np.nan, f)).groupby(mk.year).transform("mean").to_numpy()
        r["side"][h] = cell(S * (f[E] - drift[E]), ok)
        if h == main:
            size = np.abs(f)
            ref = pd.Series(np.where(roll | before, np.nan, size)).groupby(key).transform("mean").to_numpy()
            r["gate"] = cell(size[E] / ref[E] - 1, ok)
            r["room"] = float((size[E][ok] >= 3 * cost).mean())
            fin = X < mk.n - 1
            okx = np.isfinite(f[X]) & ~roll[X] & fin
            after = S * (f[X] - drift[X])
    ex, won, rate = random_exits(mk, E, X, S, cost, int(min(limit, (X - E).max())), forced)
    r["rate"] = rate
    r["exits"], r["top"], r["bottom"] = (cell(gross - ex[:, j]) for j in range(3))
    r["top_n"], r["bottom_n"], r["forced"] = int((won & ~forced).sum()), int((~won & ~forced).sum()), int(forced.sum())
    r["forced_net"] = float(net[forced].sum())
    r["after_top"], r["after_bottom"] = cell(after, okx & won & ~forced), cell(after, okx & ~won & ~forced)
    r["years"] = {int(y): float(net[yr == y].sum()) for y in np.unique(yr)}
    d1 = pd.DataFrame(dict(d=mk.t.astype("datetime64[D]"), h=mk.h, l=mk.l)).groupby("d").agg(h=("h", "max"), l=("l", "min"))
    datr = (d1.h - d1.l).rolling(21, min_periods=5).mean().shift(1)
    datr = datr.reindex(mk.t[E].astype("datetime64[D]")).to_numpy()
    mae = np.array([(mk.o[e] - mk.l[e:x].min()) if s > 0 else (mk.h[e:x].max() - mk.o[e]) for e, x, s in zip(E, X, S)])
    r["stuck"] = float((mae >= datr).mean())
    lose = np.sort(net[net < 0])
    r["tail"] = float(lose[:max(1, round(0.01 * net.size))].sum() / lose.sum()) if lose.size else 0.0
    return r


def verdict(c):
    if not np.isfinite(c["t"]):
        return "too few"
    k = c["yes"] / max(1, c["years"])
    return "better" if c["t"] >= 2 and k >= 2 / 3 else "worse" if c["t"] <= -2 and k <= 1 / 3 else "coin"


def show(name, title, r, still=""):
    line = lambda nm, c, txt, unit=" p": print(f"  {nm:22s}{c['p'] * (100 if unit == ' %' else 1):+8.2f}{unit}   t {c['t']:+5.1f}   {c['yes']} of {c['years']} years   {verdict(c):8s}{txt}")
    print(f"\n{name}  ({title})\n  {r['n']} trades, {r['per_day']:.1f} a day, held {r['hold']:.0f} min (median); net {r['net']:+.0f} USD, gross {r['gross']:+.2f} p a trade "
          f"against {r['cost']:.2f} p cost, win {r['win']:.0%}, worst {r['worst']:+.0f} USD")
    print("  net by year: " + "  ".join(f"{y} {v:+.0f}" for y, v in r["years"].items()))
    if r["forced"]:
        print(f"  {r['forced']} trades closed by --max-days: {r['forced_net']:+.0f} USD (in net, not scored as the signal's exits)")
    if still:
        print(still)
    line(f"GATE   room, {r['main']} min", r["gate"], f"move size against an ordinary moment; {r['room']:.0%} move >= 3 x cost", " %")
    line(f"SIDE   {r['main']} min", r["side"][r["main"]], "other horizons: " + ", ".join(f"{h} min {c['p']:+.2f} (t {c['t']:+.1f})" for h, c in r["side"].items() if h != r["main"]))
    line("TOP    vs random", r["top"], f"{r['top_n']} exits in profit; price afterwards {r['after_top']['p']:+.2f} p its way (t {r['after_top']['t']:+.1f})")
    line("BOTTOM vs random", r["bottom"], f"{r['bottom_n']} exits not in profit; price afterwards {r['after_bottom']['p']:+.2f} p its way (t {r['after_bottom']['t']:+.1f})")
    line("EXITS  both", r["exits"], f"stuck (a day's range against it) {r['stuck']:.1%}; the worst 1 % of trades make {r['tail']:.0%} of all losses")


def flat_row(name, sym, tf, r):
    row = dict(signal=name, symbol=sym, tf=tf, **{k: r[k] for k in ("n", "net", "gross", "cost", "win", "worst", "hold", "main", "room", "stuck", "tail", "forced", "forced_net")}, open_p=r.get("open_p", 0.0))
    for k in ("gate", "top", "bottom", "exits", "after_top", "after_bottom"):
        row.update({f"{k}_p": r[k]["p"], f"{k}_t": r[k]["t"], f"{k}_v": verdict(r[k])})
    for h, c in r["side"].items():
        row.update({f"side{h}_p": c["p"], f"side{h}_t": c["t"], f"side{h}_v": verdict(c)})
    return row


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("bars", help="M1 bar CSV")
    ap.add_argument("--tf", default="M1", choices=("M1", "M5", "M15", "M30", "H1"))
    ap.add_argument("--signals", nargs="*", default=None, choices=tuple(SIGNALS))
    ap.add_argument("--trades", default=None, help="CSV with entry_time, side, exit_time")
    ap.add_argument("--family", choices=tuple(MAIN), default=None, help="for --trades, or to override a signal's family")
    ap.add_argument("--start", default=None, help="first entry date")
    ap.add_argument("--max-days", type=float, default=None, help="close any trade after this many trading days")
    ap.add_argument("--spread", type=float, default=0.3)
    ap.add_argument("--commission", type=float, default=0.70)
    ap.add_argument("--no-swap", action="store_true")
    ap.add_argument("--trades-out", default=None, help="write the built-in signals' trades (one file per signal: <name>_<this>)")
    ap.add_argument("--out", default=None, help="append one CSV row per scorecard")
    a = ap.parse_args()
    if a.trades and not a.family:
        ap.error("--trades needs --family terrain or raider")
    if not a.trades and not a.signals:
        ap.error("give --signals or --trades")
    sym = os.path.basename(a.bars).split("_")[0]
    name, pip, upp, _ = SYMBOLS[sym]
    cost = a.spread + a.commission / upp
    swap = None if a.no_swap else (("US", "JP", 10000.0) if sym == "4" else ("EU", "US", 11500.0))
    mk = Market(load(a.bars, a.tf, pip), a.tf, name)
    t0 = max(2000, 14400 // mk.m)                                   # warm-up: 10 days of levels, averages
    if a.start:
        t0 = max(t0, int(np.searchsorted(mk.t, np.datetime64(a.start))))
    limit = 1 << 40 if a.max_days is None else max(1, round(a.max_days * 1440 / mk.m))
    jobs = [(s, *SIGNALS[s](mk, t0, limit), a.family or FAMILY[s]) for s in a.signals or ()]
    if a.trades:
        jobs.append((os.path.basename(a.trades), base_csv(mk, a.trades, t0), None, a.family))
    for s, tr, left, fam in jobs:
        still, op = "", 0.0
        if left:
            op = left[1] * (mk.c[-1] - mk.o[left[0]])
            still = f"  Still open at the end, not in net: {'BUY' if left[1] > 0 else 'SELL'} since {str(mk.t[left[0]])[:10]}, {op:+.0f} p ({op * upp:+.0f} USD before swap)"
        if len(tr) < 20:
            hold = max(((mk.t[x] - mk.t[e]) / np.timedelta64(1, "D") for e, x, _ in tr), default=0)
            print(f"\n{s}, {name} {a.tf}: only {len(tr)} finished trades (longest {hold:.0f} days), too few to judge\n{still}"); continue
        r = scorecard(mk, tr, fam, cost, upp, swap, limit)
        r["open_p"] = float(op)
        show(f"{s}, {name} {a.tf}", fam + (f", trades closed after {a.max_days:g} days" if a.max_days else ""), r, still)
        if a.trades_out:
            E, X, S = zip(*tr)
            d, f = os.path.split(a.trades_out)
            pd.DataFrame(dict(entry_time=mk.t[list(E)], side=S, exit_time=mk.t[list(X)])).to_csv(os.path.join(d, f"{s}_{f}"), index=False)
        if a.out:
            pd.DataFrame([flat_row(s, name, a.tf, r)]).to_csv(a.out, mode="a", header=not os.path.exists(a.out), index=False)


if __name__ == "__main__":
    main()
