"""Manual raid bench (V1-T202): you pick the entry and the exit on blind M1–M5 charts; are they better than chance?

In the manual exit bench (tools/manual_exit_bench.py, V1-T199) the entries came from an 8 h trend rule and were late: the
move was already made. Here the market plays bar by bar and you decide when to raid, which side, and when to leave.
The report judges the entries and the exits apart.

Rules of the test
  * a hunt = 4 hours of market from a random day (no date, hour, symbol or price level is shown; start 00–13 UTC, so no
    rollover hours); raid as often as you like, or skip the hunt; the session ends after --n raids
  * decide at a bar's close, the fill is the next open; one raid at a time, no stop or target orders; one action per bar
  * a raid may run on after the hunt's end, but at most --max-hold hours, then it is closed at the next open
  * no undo: a decision is on disk before the next bar is sent; a restart resumes at the same bar
  * only closed bars reach the browser; no chart shows the future of another hunt, in this or another raid session
Commands
  python tools/manual_raid_bench.py start --session raid_practice --n 5 --seed 99     # get used to the keys first
  python tools/manual_raid_bench.py start [--session NAME] [--tf M5] [--n 100]        # --tf M1 M2 M3 M4 M5
  python tools/manual_raid_bench.py report [--session NAME] [--labels labels.csv]
  Keys: → next bar, ↑ four bars, space play / pause, B buy, S sell, X exit, N skip to the next hunt (only while flat),
  Z wide / close view. A hunt opens wide (--days, a week); a raid zooms in to the last 120 bars.
  --guard: the bench keeps the rules, you judge the entry and may leave early. After every closed bar it closes the raid at
  the next open if the close is 2 ATR (at entry) or more against you, or if the profit guard fires (pct = closeOnProfit %,
  pips = its pip twin). Set when the session is created; the chart shows both levels.
  --live: the last candle of the chart (M2–M5) forms minute by minute. You decide at every minute's close, the fill is the
  next minute's open; → is one minute, ↑ runs to the candle's close. A guard reads every minute's close too. ATR is the
  chart's, from closed candles. Minutes are the finest step in the data: ticks inside a minute aren't shown.
  1–5 before B or S marks the reading you saw: 1 end of run, 2 push goes on, 3 cross, 4 overpowered, 5 other. It is saved
  with the entry; press again to clear it. Unmarked entries are fine.
A session is one append-only file, logs/manual_raids/<session>.jsonl. Don't read it before you finish: it holds the dates.

  --zones: shaded regions where price turned back 3 times or more in the last weeks (M5: 40 trading days), the 3 highest counts
  above and below the price; "6x back, 2x through". Darker = strong (4+ turns, at least as many as runs through and as the median zone). Orange: price
  turned down there, blue: it turned up. Closed candles only; H hides / shows them. Information, not a rule: replays found no
  warning in the count on USDJPY (V1-T210). Set when the session is created.
  --breath: marks where the Bollinger breath is read as full (filled dot: bands wide, their maximum at hand) or empty (ring: bands narrow,
  minimum at hand), on the StdDev line, in the close view also as a dotted line through the price. A mark appears at a candle's close, about
  one bar before the turning point, and never moves. A moment to look again, not a direction (V1-T212). Set when the session is created.
  --vengeance: buy and sell stay locked until you press V, "I see exhaustion" (a medium candle, then smaller and smaller ones of its colour;
  V1-T226 .. T229). V marks the candle, costs no market time and unlocks B / S for the next 15 market minutes; you pick the side. No entry in that
  time: they lock again and the mark counts as seen, not taken. After every exit V, B and S are locked for 15 market minutes. The page never says
  whether the mechanical rule agrees. Set when the session is created.
  --exhaustion: no trades at all. Press V when you see exhaustion; --n counts the marks. The arrow shows the way the mark expects price to
  go (against the biggest of the last five candles); V again in the same minute turns it round. The close view keeps one price scale for the
  whole hunt, so a candle keeps its drawn size; Z still shows the wide view, which fits its scale to the screen.
Report
  Entries  Each hunt's raids (their spacing, sides and holding times) are moved to random other days at the same time
           of day (±30 min) and a similar ATR (0.8–1.25 ×; the 200 closest if that is rare). 'after 60 min' is the yardstick set before the first
           session: the gross move your way a fixed time after entry, whatever your exit did. 'whole raid' mixes
           entry and exit.
  Exits    Your entries, left at random at your own pace: at each bar's close the chance to leave is your own exit rate,
           one rate for bars in profit after costs and one for the others. Its mean is computed exactly.
           In a --guard session the random exits run under the same guard, and its closes don't count as your decisions.
  Guards   Your entries closed by fixed rules instead: closeOnProfitPercentageSIG as live (armed at a 2.78 p peak, closes
           below 95 % of it), its pip twin (armed at 5 p, gives back 2 p), each alone, with your own loss cuts, and with
           a loss cut at 2 ATR. t >= 2: your exits beat the guard; <= −2: the guard beats you.
  Readings Your raids by the reading you marked: did price first go 0.5 ATR your way or against you (a coin: 50 %).
           In a --live session also: what entering before the candle's close gained against waiting for it.
  Zones    In a --zones session: raids that ran into a strong zone at once (inside it or within 0.05 of the average 2-day
           range on M5, 1-day on M1) against the others. A random raid does so about one time in five.
  Breath   In a --breath session: raids entered within 3 candles after a full or an empty mark against the others.
  Vengeance In a --vengeance session: every V mark, taken or not, bet against the biggest candle of the last five and compared with the same
           marks on random similar days; with and without the mechanical pattern; and what waiting between V and the entry cost.
  Exhaustion In an --exhaustion session: what price did after every mark, against the same marks on random similar days.
  z        (you − random mean) / SD; >= 2 is a real sign, |z| < 1 is a coin.
Costs = spread + commission (1.41 p on USDJPY). No swap: raids are closed the same day, before the rollover.
Looking at the report early and then going on makes the result less strict; the report says so.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

from exit_bench import SYMBOLS, Market, load, smma  # noqa: E402
from manual_exit_bench import MAX_STEP, WARM, serve  # noqa: E402
from capp.physics.bollinger_breath import bollinger_breath_series, breath_points  # noqa: E402
from capp.physics.zones import TurnZones, zone_window_bars  # noqa: E402

OUT_DIR = os.path.join(ROOT, "logs", "manual_raids")
TFS = ("M1", "M2", "M3", "M4", "M5")
START_HOURS = (0, 13)           # a hunt starts in [00:00, 13:00] UTC
HORIZONS = (15, 30, 60, 120)    # minutes after entry
MAIN_H = 60
SEEDS = 2000
TOPS = {"closeOnProfit %": dict(arm=2.78, keep=0.95),           # live closeOnProfitPercentageSIG
        "closeOnProfit pips": dict(arm=5.0, give=2.0)}          # its pip twin; both fixed before the first session
GUARD = {"pct": "closeOnProfit %", "pips": "closeOnProfit pips"}      # --guard
READINGS = {1: "end of run", 2: "push goes on", 3: "cross", 4: "overpowered", 5: "other"}     # keys 1–5 before an entry
CUT_ATR = 2.0                                                   # loss cut of the guards, in ATR at entry
VENGE = dict(window=15, pause=15)                               # --vengeance: market minutes to enter after V, and locked after an exit
SPAN_ATR = 14.0                                             # --exhaustion: height of the close view in ATR at the hunt's start


def guard_fire(up, best, arm=None, keep=None, give=None, cut=None):
    """(profit guard fires, loss cut fires) at a close: up = pips now, best = best close so far; see guard_exits."""
    top = (best > arm) & (up < keep * best if keep is not None else up <= best - give) if arm is not None else up != up
    return top, (up <= -cut if cut is not None else up != up)


# ------------------------------------------------------------------ session
def market(cfg):
    sym = os.path.basename(cfg["bars"]).split("_")[0]
    if sym not in SYMBOLS:
        raise SystemExit(f"unknown symbol id {sym}")
    name, pip = SYMBOLS[sym][:2]
    mk = Market(load(cfg["bars"], cfg["tf"], pip), cfg["tf"], name)
    mk.chart, mk.k = None, 1
    return live_market(mk, load(cfg["bars"], "M1", pip)) if cfg.get("live") else mk


def live_market(chart, m1):
    """--live: decisions run on M1 rows, the page shows chart candles that form minute by minute.

    k = minutes per candle, cid = candle of each minute, first = first minute row of each candle,
    ends = this minute closes its candle, atr = ATR of the last candle closed by then."""
    mk = Market(m1, "M1", chart.name)
    mk.tf, mk.chart, mk.k = chart.tf, chart, chart.m
    minute = mk.t.astype("datetime64[m]").astype(np.int64)
    start, mk.first, mk.cid = np.unique(minute // mk.k * mk.k, return_index=True, return_inverse=True)
    if not np.array_equal(start, chart.t.astype("datetime64[m]").astype(np.int64)):
        raise SystemExit("the chart candles do not match their minutes")
    mk.ends = np.r_[mk.cid[1:] != mk.cid[:-1], True]
    mk.atr = np.where(mk.ends, chart.atr[mk.cid], np.r_[np.nan, chart.atr][mk.cid])
    return mk


def turn_zones(mk):
    """Zones on the chart's candles (--zones)."""
    ch = mk.chart or mk
    return TurnZones(ch.h, ch.l, ch.c, zone_window_bars(ch.m))


def breath_marks(mk):
    """Full (+1) / empty (-1) breath marks on the chart's candles (--breath)."""
    ch = mk.chart or mk
    return breath_points(bollinger_breath_series(ch.o, ch.c))


def last_closed(mk, row):
    """Last chart candle that is closed at the end of a session row."""
    return int(row if mk.chart is None else mk.cid[row] - (not mk.ends[row]))


def costs(cfg):
    """USD per pip and the round-turn cost in pips."""
    upp = SYMBOLS[os.path.basename(cfg["bars"]).split("_")[0]][2]
    return upp, cfg["spread"] + cfg["commission"] / upp


def bars_of(cfg, m):
    """Bars per hunt, per longest raid and before the hunt."""
    return round(cfg["hunt"] * 60 / m), round(cfg["max_hold"] * 60 / m), round(cfg["days"] * 1440 / m)


def contiguous(mk, a, b):
    """No weekend or holiday gap between rows a and b (at most 5 % of the minutes missing)."""
    return (mk.t[b] - mk.t[a]) / np.timedelta64(1, "m") <= (b - a) * mk.m * 1.05 + 1


def seen_spans(cfg, own):
    """Charts opened in the other raid sessions on the same symbol, any timeframe: (first, last) time."""
    out = []
    sym = lambda c: os.path.basename(c["bars"]).split("_")[0]
    for f in sorted(os.listdir(OUT_DIR)) if os.path.isdir(OUT_DIR) else []:
        if f.endswith(".jsonl") and f != own:
            with open(os.path.join(OUT_DIR, f), encoding="utf-8") as fh:
                lines = [json.loads(ln) for ln in fh if ln.strip()]
            if sym(lines[0]) == sym(cfg):
                last = max((ev["hunt"] + (ev["act"] == "next") for ev in lines[1:]), default=0)
                out += [tuple(np.datetime64(x) for x in h[1:]) for h in lines[0]["hunts"][:last + 2]]
    return out


def pick_hunts(mk, cfg, seen):
    """Hunts in random order: [start, first chart time, last possible time]; no two charts overlap."""
    H, C, W = bars_of(cfg, mk.m)
    t = pd.DatetimeIndex(mk.t)
    first = max(W + WARM, int(np.searchsorted(mk.t, np.datetime64(cfg["start"]))))
    ok = np.flatnonzero((t.hour < START_HOURS[1]) & (t.hour >= START_HOURS[0]) & (t.minute % 30 < mk.m))
    ok = ok[(ok >= first) & (ok + H + C + 1 < mk.n)]
    used, out = list(seen), []
    for a in np.random.default_rng(cfg["seed"]).permutation(ok):
        lo, hi = mk.t[a - W], mk.t[a + H + C + 1]
        if contiguous(mk, a, a + H + C + 1) and all(hi < u or lo > v for u, v in used):
            used.append((lo, hi))
            out.append([str(x)[:19] for x in (mk.t[a], lo, hi)])
    return out


class RaidSession:
    """Append-only decision log. t = last closed bar shown; pos = (entry fill row, side); raids = (hunt, e, x, side)."""

    def __init__(self, path, mk=None):
        self.path = path
        with open(path, encoding="utf-8") as f:
            lines = [json.loads(ln) for ln in f if ln.strip()]
        self.cfg, self.events = lines[0], []
        self.mk = mk or market(self.cfg)
        self.H, self.C, self.W = bars_of(self.cfg, self.mk.m)
        self.t0 = np.searchsorted(self.mk.t, np.array([h[0] for h in self.cfg["hunts"]], dtype=self.mk.t.dtype))
        g = self.cfg.get("guard")                # None or dict(kind, cut in ATR)
        self.top, self.cut = (TOPS[GUARD[g["kind"]]], g["cut"]) if g else ({}, None)
        self.reads = {}                          # entry fill row → marked reading (READINGS)
        self.last = None                         # (what closed the last raid, its gross pips)
        self.i, self.pos, self.raids, self.rows = 0, None, [], []     # rows: (hunt, t, in trade, action) per decision
        v = self.cfg.get("venge")                # None or dict(window, pause) in minutes
        self.venge = v and {k: max(1, round(x / self.mk.m)) for k, x in v.items()}
        self.only = bool(self.cfg.get("exhaustion"))       # V marks only, no trades: marks are [hunt, row of V, 1 or -1 (turned round)]
        self.marks, self.open, self.free = [], None, 0     # [hunt, row of V, entry fill row or None]; the open one; first row after the pause
        self.t = int(self.t0[0])
        for ev in lines[1:]:
            self._apply(ev)

    def _close(self, x, why):
        e, side = self.pos
        self.raids.append((self.i, e, x, side))
        self.last = why, float(side * (self.mk.o[x] - self.mk.o[e]))
        self.pos = None
        if self.venge:
            self.free = x + self.venge["pause"]

    def unlocked(self):
        """Rows left to enter on the open V mark (0 = buy and sell are locked)."""
        return max(0, self.open[1] + self.venge["window"] - self.t) if self.open else 0

    def may(self, act):
        """The --vengeance locks; without that mode everything but V is allowed. --exhaustion: no trades."""
        if self.only:
            return act in ("hold", "next", "v")
        if not self.venge:
            return act != "v"
        if act == "v":
            return not self.pos and not self.unlocked() and self.t >= self.free
        return act not in ("buy", "sell") or self.unlocked() > 0

    def _guard(self):
        """What the session's guard says at the close of the last shown bar: None, 'loss cut' or 'profit guard'."""
        if self.cut is None or not self.pos:
            return None
        e, side = self.pos
        up = side * (self.mk.c[e:self.t + 1] - self.mk.o[e])
        top, bottom = guard_fire(up[-1], up.max(), cut=self.cut * self.mk.atr[e - 1], **self.top)
        return "loss cut" if bottom else "profit guard" if top else None

    def _next(self):
        self.i += 1
        self.open, self.free = None, 0
        if self.i < len(self.t0):
            self.t = int(self.t0[self.i])

    def _apply(self, ev):
        self.events.append(ev)
        act = ev["act"]
        self.rows.append((self.i, self.t, self.pos, act))
        if act == "next":
            return self._next()
        if act == "v" and self.only:
            if self.marks and self.marks[-1][:2] == [self.i, self.t]:
                self.marks[-1][2] *= -1          # V again in the same minute: the other way
            else:
                self.marks.append([self.i, self.t, 1])
            return None
        if act == "v":                           # a mark costs no market time
            self.open = [self.i, self.t, None]
            self.marks.append(self.open)
            return None
        for _ in range(ev.get("n", 1)):
            self.t += 1
            if act in ("buy", "sell"):
                self.pos = (self.t, 1 if act == "buy" else -1)
                if self.open:
                    self.open[2], self.open = self.t, None
                if ev.get("read"):
                    self.reads[self.t] = ev["read"]
            elif act == "exit":
                self._close(self.t, "you")
            elif self.pos and self.t == self.pos[0] + self.C:
                self._close(self.t, "time limit")
                break
            why = self._guard()
            if why:                              # decided at this close, filled at the next open
                self.t += 1
                self._close(self.t, why)
                break
            if not self.pos and self.t >= self.t0[self.i] + self.H:
                break
        if not self.pos and self.t >= self.t0[self.i] + self.H and not self.done:
            self._next()

    @property
    def done(self):
        if self.only and len(self.marks) >= self.cfg["n"] and self.marks[-1][:2] != [self.i, self.t]:
            return True                          # the last mark can still be turned round until the next step
        return len(self.raids) >= self.cfg["n"] or self.i >= len(self.t0)

    def act(self, hunt, t, act, n=1, view=None, read=None):
        """Write one decision. A stale or impossible request (page out of step) changes nothing."""
        if self.done or hunt != self.i or t != self.t or act not in ("hold", "buy", "sell", "exit", "next", "v"):
            return
        if not self.may(act):
            return
        if (act == "exit" and not self.pos) or (act in ("buy", "sell", "next") and self.pos):
            return
        ev = dict(hunt=self.i, t=self.t, act=act, ts=round(time.time(), 2))
        if view in ("wide", "close"):
            ev["view"] = view
        if act == "hold":
            ev["n"] = min(max(int(n), 1), max(MAX_STEP, self.mk.k))
        elif act in ("buy", "sell") and read in READINGS:
            ev["read"] = read
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(ev) + "\n")
            f.flush(); os.fsync(f.fileno())
        self._apply(ev)


# ------------------------------------------------------------------ page data
class RaidView:
    """What the browser may see: closed bars up to the session's row, in pips from the hunt's first price."""

    def __init__(self, ses, cost):
        self.mk, self.ses, self.cost = ses.mk, ses, cost
        self.ch = self.mk.chart or self.mk       # the candles on the page
        pb = max(2, round(ses.cfg["hours"] * 60 / self.ch.m))
        self.periods = pb, max(2, round(pb / 6))
        self.slow, self.fast = (smma(self.ch.c, p) for p in self.periods)
        self._i, self._ind = -1, None
        self.zones = turn_zones(self.mk) if ses.cfg.get("zones") else None
        self.marks = breath_marks(self.mk) if ses.cfg.get("breath") else None

    def _sd_rsi(self, o, h, l, c):
        from csys.cindicators import applied_price, rsi, stddev
        o, h, l, c = (list(v) for v in (o, h, l, c))
        return (np.asarray(stddev(c, 21, size=len(c), ma_method="ema"), float),
                np.asarray(rsi(applied_price(c, h, l, o, "weighted"), 21, size=len(c)), float))

    def _candle(self, row):
        """Chart candle of a session row."""
        return int(row if self.mk.chart is None else self.mk.cid[row])

    def _indicators(self, j0):
        s, ch = self.ses, self.ch
        if s.i != self._i:
            a = j0 - WARM
            b = self._candle(s.t0[s.i] + s.H + s.C + 1) + 1
            self._ind = (a, *self._sd_rsi(*(v[a:b] for v in (ch.o, ch.h, ch.l, ch.c))))
            self._i = s.i
        return self._ind

    def _bars(self, j0, a, b, t):
        """Candles a … b of the page (j0 = its first one); the last one holds only the minutes up to row t."""
        ch, mk = self.ch, self.mk
        base, sd, rs = self._indicators(j0)
        w, q = slice(a, b + 1), slice(a - base, b + 1 - base)
        v = {k: np.array(x) for k, x in dict(o=ch.o[w], h=ch.h[w], l=ch.l[w], c=ch.c[w], slow=self.slow[w], fast=self.fast[w],
                                             sd=sd[q], rsi=rs[q]).items()}
        if self.marks is not None:
            v["br"] = np.where(np.arange(a, b + 1) <= last_closed(mk, t), self.marks[w], 0).astype(float)
        if mk.chart is not None and not mk.ends[t]:            # still forming: nothing of its later minutes may leave
            m = slice(mk.first[b], t + 1)
            now = dict(o=mk.o[m][0], h=mk.h[m].max(), l=mk.l[m].min(), c=mk.c[t])
            for k, ma, p in (("slow", self.slow, self.periods[0]), ("fast", self.fast, self.periods[1])):
                now[k] = ma[b - 1] + (now["c"] - ma[b - 1]) / p
            x = self._sd_rsi(*(np.r_[getattr(ch, k)[b - WARM:b], now[k]] for k in "ohlc"))
            now["sd"], now["rsi"] = x[0][-1], x[1][-1]
            for k in now:
                v[k][-1] = now[k]
        return v

    def state(self, hunt=None, t=None):
        """Page state; with the page's own hunt and row only the candles it lacks (or that still formed) are sent."""
        s, mk = self.ses, self.mk
        out = dict(total=s.cfg["n"], raids=len(s.raids), done=s.done, i=s.i,
                   last=s.last and dict(why=s.last[0], up=round(s.last[1], 1)))
        if s.only:
            out.update(only=True, raids=len(s.marks))
        if s.done:
            return out
        a = int(s.t0[s.i]) - s.W
        full = hunt != s.i or not isinstance(t, int) or not a <= t <= s.t
        p0 = mk.o[a + s.W]
        live = mk.chart is not None
        j0 = self._candle(a - 1) + 1                           # first candle that starts inside the window
        fr = j0 if full else max(j0, self._candle(t if live else t + 1))
        v = self._bars(j0, fr, self._candle(s.t), s.t)
        shift = {"sd": 0.0, "rsi": 0.0, "br": 0.0}
        out.update(full=full, at=fr - j0, t=int(s.t), tf=mk.tf, cost=round(self.cost, 2), atr=round(float(mk.atr[s.t]), 1), pos=None,
                   bars={k: [round(float(z), 2) for z in x - shift.get(k, p0)] for k, x in v.items()})
        if self.zones:
            out["zones"] = [dict(side=z.side, lo=round(z.low - p0, 2), hi=round(z.high - p0, 2), back=z.turns, thru=z.runs, strong=z.strong)
                            for z in self.zones.near(last_closed(mk, s.t), float(mk.c[s.t]))]
        if live:
            g = mk.cid[s.t] + bool(mk.ends[s.t])               # the candle that ↑ finishes
            out["live"] = dict(minute=int((mk.t[s.t] - self.ch.t[mk.cid[s.t]]) / np.timedelta64(1, "m")) + 1, of=mk.k,
                               closed=bool(mk.ends[s.t]), step=int(mk.first[g + 1] - 1 - s.t))
        if s.venge:
            out["venge"] = dict(left=round(s.unlocked() * mk.m), pause=round(max(0, s.free - s.t) * mk.m) if not s.pos else 0,
                                marks=[self._candle(m[1]) - j0 for m in s.marks if m[0] == s.i])
        if s.only:
            out["marks"] = [[self._candle(t) - j0, mark_side(mk, t) * way] for h, t, way in s.marks if h == s.i]
            out["fresh"] = bool(s.marks) and s.marks[-1][:2] == [s.i, s.t]
            out["span"] = round(SPAN_ATR * float(mk.atr[s.t0[s.i]]), 2)      # height of the close view, fixed for the hunt
        if s.pos:
            e, side = s.pos
            up = side * (mk.c[e:s.t + 1] - mk.o[e])
            out["pos"] = dict(side=side, bar=self._candle(e) - j0, price=round(float(mk.o[e] - p0), 2), held=int(s.t - e + 1),
                              up=round(float(up[-1]), 1), peak=round(float(up.max()), 1), low=round(float(up.min()), 1),
                              read=READINGS.get(s.reads.get(e)))
            if s.cut is not None:                # guard levels in pips from the entry; the top one once it is armed
                b = float(up.max())
                top = None if b <= s.top["arm"] else b * s.top["keep"] if "keep" in s.top else b - s.top["give"]
                out["pos"].update(cut=round(-s.cut * float(mk.atr[e - 1]), 2), top=None if top is None else round(top, 2))
        return out

    def post(self, q):
        self.ses.act(q.get("hunt"), q.get("t"), q.get("act"), q.get("n") or 1, q.get("view"), q.get("read"))
        return self.state(q.get("hunt"), q.get("t"))

    def progress(self):
        return f"{len(self.ses.marks if self.ses.only else self.ses.raids)} of {self.ses.cfg['n']} {'marks' if self.ses.only else 'raids'} done."


PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Manual raid bench</title><style>
:root{--bg:#fcfcfb;--ink:#1c1c1a;--mut:#6b6a65;--grid:#e8e7e2;--up:#2a78d6;--dn:#d95926;--slow:#1c1c1a;--fast:#8a6fd1;--btn:#efeee9}
@media(prefers-color-scheme:dark){:root{--bg:#1a1a19;--ink:#f2f1ec;--mut:#a3a19a;--grid:#33322f;--up:#4a94ea;--dn:#e2703f;--slow:#f2f1ec;--fast:#a48de0;--btn:#2b2a27}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.4 system-ui,sans-serif;height:100vh;display:flex;flex-direction:column}
header,footer{display:flex;gap:22px;align-items:center;padding:10px 18px;flex-wrap:wrap}footer{gap:12px}b{font-variant-numeric:tabular-nums}
header{min-height:46px}header span,.k{color:var(--mut)}header span b{color:var(--ink)}#wrap{flex:1;min-height:0;position:relative}canvas{position:absolute;inset:0;width:100%;height:100%}
button{font:inherit;color:var(--ink);background:var(--btn);border:0;border-radius:6px;padding:8px 16px;cursor:pointer}
#buy{background:var(--up);color:#fff}#sell{background:var(--dn);color:#fff}#exit{background:var(--ink);color:var(--bg)}button:disabled{opacity:.35;cursor:default}#rd button{padding:5px 10px;margin-left:5px}#rd .on{background:var(--ink);color:var(--bg)}#msg{margin:auto;max-width:34em;text-align:center}.sw{display:inline-block;width:14px;height:3px;vertical-align:middle;margin-right:5px}
</style></head><body><header id="hd"></header><div id="wrap"><canvas id="cv"></canvas></div><footer id="ft">
<button id="n1">Next bar →</button><button id="n4">4 bars ↑</button><button id="play">Play (space)</button>
<button id="v">I see exhaustion (V)</button><button id="buy">Buy (B)</button><button id="sell">Sell (S)</button><button id="exit">Exit now (X)</button><button id="next">Next hunt (N)</button><button id="zoom">Close view (Z)</button><button id="zn">Hide zones (H)</button>
<span id="rd" class="k">Reading:</span>
<span class="k"><i class="sw" style="background:var(--slow)"></i>slow average</span><span class="k"><i class="sw" style="background:var(--fast)"></i>fast average</span>
<span class="k" id="bk">● breath full ○ breath empty</span>
<span class="k" id="tip"></span></footer><script>
let CY=null,S=null,B=null,busy=false,timer=null,mx=null,V='wide',M=0,ZN=true;const RD=__READINGS__;const $=i=>document.getElementById(i),cv=$('cv'),css=n=>getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const f=v=>(v>=0?'+':'−')+Math.abs(v).toFixed(1);
function stop(){clearInterval(timer);timer=null;$('play').textContent='Play (space)'}
function take(s){S=s;if(s.done)return;if(s.full)B=s.bars;else for(const k in B)B[k]=B[k].slice(0,s.at).concat(s.bars[k])}
const free=a=>S.only?a==='hold'||a==='next'||a==='v':!S.venge?a!=='v':a==='v'?!S.pos&&!S.venge.left&&!S.venge.pause:a!=='buy'&&a!=='sell'||S.venge.left>0;
async function go(act,n){if(busy||!S||S.done||!free(act))return;if(act==='exit'?!S.pos:act!=='hold'&&S.pos)return;busy=true;try{const old=S;
 const r=await fetch('/act',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({hunt:S.i,t:S.t,act,n,view:V,read:M})});
 if(!r.ok)throw 0;take(await r.json());if(S.i!==old.i){stop();V=S.only?'close':'wide';M=0;CY=null}else if(!old.pos&&S.pos){V='close';M=0}else if(old.pos&&!S.pos)stop();show()}
 catch(e){stop();$('tip').textContent='The server is not answering. Start the tool again and reload: your decisions are saved.'}busy=false}
const up4=()=>S&&S.live?S.live.step:4;
function mark(k){if(!S||S.done||S.pos||S.venge||S.only)return;M=M===k?0:k;marks()}
function marks(){$('rd').style.display=S.pos||S.venge||S.only?'none':'';document.querySelectorAll('#rd button').forEach((b,i)=>b.className=M===i+1?'on':'')}
function zoom(){if(!S||S.done)return;V=V==='wide'?'close':'wide';show()}
function lastBreath(){const n=B.br.length;for(let i=n-1;i>=Math.max(0,n-60);i--)if(B.br[i]){const a=n-1-i;return(B.br[i]>0?'full':'empty')+(a?`, ${a} bar${a>1?'s':''} ago`:', now')}return'no mark in 60 bars'}
function zones(){if(!S||S.done||!S.zones)return;ZN=!ZN;show()}
function show(){if(S.done){stop();$('ft').style.display='none';$('hd').innerHTML='';$('wrap').innerHTML='<p id="msg" style="padding-top:30vh">'+(S.raids>=S.total?'All '+S.total+(S.only?' marks':' raids')+' are done.':'No hunts are left: '+S.raids+(S.only?' marks':' raids')+' done.')+' Stop the tool with Ctrl+C in the terminal and run the report command.</p>';return}
 const p=S.pos;['buy','sell','next'].forEach(i=>$(i).style.display=p?'none':'');$('exit').style.display=p?'':'none';$('bk').style.display=B.br?'':'none';$('zn').style.display=S.zones?'':'none';$('zn').textContent=ZN?'Hide zones (H)':'Show zones (H)';$('zoom').textContent=V==='wide'?'Close view (Z)':'Wide view (Z)';
 $('v').style.display=(S.venge||S.only)&&!p?'':'none';if(S.only){$('buy').style.display=$('sell').style.display='none';$('v').textContent=S.fresh?'Turn the arrow round (V)':'I see exhaustion (V)'}['v','buy','sell'].forEach(i=>$(i).disabled=!free(i));
 marks();if(S.live){$('n1').textContent='Next minute →';$('n4').textContent='To candle close ↑'}
 $('hd').innerHTML=(p?`<b>${p.side>0?'BUY':'SELL'}</b><span>now <b>${f(p.up)} p</b></span><span>best close <b>${f(p.peak)} p</b></span><span>worst close <b>${f(p.low)} p</b></span><span>held <b>${p.held}</b> ${S.live?'min':'bars'}</span>${p.read?`<span>reading <b>${p.read}</b></span>`:''}`:S.only?(S.fresh?`<b>Exhaustion marked ${S.marks[S.marks.length-1][1]>0?'▲ price should go up':'▼ price should go down'}</b><span>${S.raids>=S.total?'last one: step on to finish':'V again turns it round'}</span>`:'<b>Press V when you see exhaustion</b>'):'<b>No trade</b>'+(S.last&&S.raids?`<span>last raid <b>${f(S.last.up)} p</b>, closed by ${S.last.why==='you'?'you':'the '+S.last.why}</span>`:''))+(S.venge&&!p?`<span>${S.venge.left?`exhaustion marked: <b>${S.venge.left} min</b> to buy or sell`:S.venge.pause?`pause: <b>${S.venge.pause} min</b>`:'waiting for your <b>V</b>'}</span>`:'')+(S.live?`<span>candle <b>${S.live.closed?'closed':'forming, minute '+S.live.minute+' of '+S.live.of}</b></span>`:'')+(B.br?`<span>breath <b>${lastBreath()}</b></span>`:'')+`<span>ATR <b>${S.atr}</b> p (${S.tf})</span>${S.only?'':`<span>cost <b>${S.cost}</b> p</span>`}<span style="margin-left:auto">hunt ${S.i+1}, ${S.raids} of ${S.total} ${S.only?'marks':'raids done'}</span>`;draw()}
function draw(){if(!S||S.done)return;const d=devicePixelRatio||1,W=cv.clientWidth,H=cv.clientHeight;cv.width=W*d;cv.height=H*d;const g=cv.getContext('2d');g.scale(d,d);g.font='12px system-ui';
 const L=14,R=62,T=B.c.length,p=S.pos,first=V==='wide'?0:Math.max(0,Math.min(T-120,p?p.bar-20:T)),q=V==='wide'?Math.max(1,Math.ceil(T/((W-L-R)/3))):1;
 const D={o:[],h:[],l:[],c:[],slow:[],fast:[],sd:[],rsi:[],br:[]};for(let a=first;a<T;a+=q){const z=Math.min(T,a+q)-1;let h=-1e9,l=1e9;for(let i=a;i<=z;i++){h=Math.max(h,B.h[i]);l=Math.min(l,B.l[i])}
  D.o.push(B.o[a]);D.h.push(h);D.l.push(l);for(const k of['c','slow','fast','sd','rsi'])D[k].push(B[k][z]);let m=0;if(B.br)for(let i=a;i<=z;i++)m=B.br[i]||m;D.br.push(m)}
 const N=D.c.length,slot=(W-L-R)/Math.max(N+4,60),X=i=>L+(i+.5)*slot,pH=H*.66,sd0=H*.69,sdH=H*.13,r0=H*.85,rH=H*.13,rng=(a,b)=>{let lo=1e9,hi=-1e9;for(let i=0;i<N;i++){lo=Math.min(lo,a[i]);hi=Math.max(hi,b[i])}return[lo,hi]};
 let[lo,hi]=rng(D.l,D.h);const gl=p&&p.cut!==undefined?[['loss cut',p.cut],['guard',p.top]].filter(z=>z[1]!==null).map(z=>[z[0],p.price+p.side*z[1]]):[];
 if(p){for(const v of[p.price-S.cost,p.price+S.cost,...gl.map(z=>z[1])]){lo=Math.min(lo,v);hi=Math.max(hi,v)}}const pad=(hi-lo)*.06||1;lo-=pad;hi+=pad;if(S.only&&q===1){const c=D.c[N-1],h=S.span/2;if(CY===null||Math.abs(c-CY)>h*.6)CY=c;lo=CY-h;hi=CY+h}const Y=v=>8+(hi-v)/(hi-lo)*(pH-16);
 const line=(x1,y1,x2,y2,c,w,ds)=>{g.strokeStyle=c;g.lineWidth=w;g.setLineDash(ds||[]);g.beginPath();g.moveTo(x1,y1);g.lineTo(x2,y2);g.stroke();g.setLineDash([])};
 const txt=(s,x,y,c)=>{g.fillStyle=c||css('--mut');g.fillText(s,x,y)};
 const raw=(hi-lo)/6,mag=10**Math.floor(Math.log10(raw)),st=[1,2,5,10].map(k=>k*mag).find(k=>k>=raw);
 for(let v=Math.ceil(lo/st)*st;v<=hi;v+=st){line(L,Y(v),W-R,Y(v),css('--grid'),1);txt(Math.round(v*10)/10+' p',W-R+8,Y(v)+4)}
 const lab=[];if(S.zones&&ZN){g.save();g.beginPath();g.rect(L,0,W-L-R,pH);g.clip();for(const z of S.zones){if(z.lo>hi||z.hi<lo)continue;const a=Y(z.hi),h=Math.max(3,Y(z.lo)-a);
  g.globalAlpha=z.strong?.3:.13;g.fillStyle=css(z.side>0?'--dn':'--up');g.fillRect(L,a,W-L-R,h);g.globalAlpha=1;lab.push([`${z.back}× back, ${z.thru}× through`,Math.min(pH-6,Math.max(14,a+h/2+4))])}g.restore()}
 if(p){const ex=X(Math.floor((p.bar-first)/q))-slot/2;line(ex,8,ex,H-4,css('--mut'),1,[2,4]);txt('entry',ex+4,18);
  line(ex,Y(p.price),W-R,Y(p.price),css('--ink'),1,[6,4]);line(ex,Y(p.price+p.side*S.cost),W-R,Y(p.price+p.side*S.cost),css('--mut'),1,[3,3]);
  for(const[nm,v]of gl){line(ex,Y(v),W-R,Y(v),css('--fast'),2,[8,4]);g.fillStyle=css('--bg');g.fillRect(W-R+2,Y(v)-9,R-2,18);txt(nm,W-R+4,Y(v)+4,css('--ink'))}}
 const cu=css('--up'),cd=css('--dn'),bg=css('--bg'),bw=Math.max(1,slot*.68);g.save();g.beginPath();g.rect(0,0,W,pH);g.clip();for(let i=0;i<N;i++){const u=D.c[i]>=D.o[i],c=u?cu:cd;line(X(i),Y(D.h[i]),X(i),Y(D.l[i]),c,1);
  const y1=Y(Math.max(D.o[i],D.c[i])),y2=Y(Math.min(D.o[i],D.c[i]));g.fillStyle=u&&bw>3?bg:c;g.fillRect(X(i)-bw/2,y1,bw,Math.max(1,y2-y1));if(u&&bw>3){g.strokeStyle=c;g.lineWidth=1.2;g.strokeRect(X(i)-bw/2,y1,bw,Math.max(1,y2-y1))}}g.restore();
 const path=(a,YY,c)=>{g.strokeStyle=c;g.lineWidth=2;g.beginPath();a.forEach((v,i)=>i?g.lineTo(X(i),YY(v)):g.moveTo(X(i),YY(v)));g.stroke()};
 g.save();g.beginPath();g.rect(L,0,W-L-R,pH);g.clip();path(D.slow,Y,css('--slow'));path(D.fast,Y,css('--fast'));g.restore();
 lab.sort((a,b)=>a[1]-b[1]);let ly=-99;for(const[s,y]of lab){const v=Math.max(y,ly+15),w=g.measureText(s).width;ly=v;g.globalAlpha=.8;g.fillStyle=bg;g.fillRect(L+2,v-11,w+8,15);g.globalAlpha=1;txt(s,L+6,v,css('--ink'))}
 const[s1,s2]=rng(D.sd,D.sd),YS=v=>sd0+sdH-4-(v-s1)/((s2-s1)||1)*(sdH-22);line(L,sd0,W-R,sd0,css('--grid'),1);txt('StdDev 21 (breath)',L,sd0+14);path(D.sd,YS,cu);txt(D.sd[N-1].toFixed(1)+' p',W-R+8,YS(D.sd[N-1])+4);
 D.br.forEach((m,i)=>{if(!m)return;const x=X(i),y=YS(D.sd[i]);if(q===1)line(x,8,x,sd0+sdH,css('--mut'),1,[1,5]);g.beginPath();g.arc(x,y,q===1?5:4,0,7);g.fillStyle=m>0?css('--ink'):bg;g.fill();g.strokeStyle=css('--ink');g.lineWidth=1.5;g.stroke()});
 if(S.venge)for(const m of S.venge.marks){const i=Math.floor((m-first)/q);if(i<0||i>=N)continue;const x=X(i),y=Math.min(pH-6,Y(D.l[i])+16);g.fillStyle=css('--ink');g.font='bold 13px system-ui';g.fillText('V',x-4,y);g.font='12px system-ui'}
 if(S.only)for(const[m,w]of S.marks){const i=Math.floor((m-first)/q);if(i<0||i>=N)continue;const x=X(i),y=w>0?Math.min(pH-6,Y(D.l[i])+18):Math.max(16,Y(D.h[i])-8);g.fillStyle=css('--ink');g.font='bold 13px system-ui';g.fillText(w>0?'V▲':'V▼',x-9,y);g.font='12px system-ui'}
 const YR=v=>r0+rH-4-(Math.min(80,Math.max(20,v))-20)/60*(rH-22);line(L,r0,W-R,r0,css('--grid'),1);txt('RSI 21',L,r0+14);line(L,YR(50),W-R,YR(50),css('--grid'),1);path(D.rsi,YR,cu);txt(D.rsi[N-1].toFixed(0),W-R+8,YR(D.rsi[N-1])+4);
 if(mx!==null){const i=Math.min(N-1,Math.max(0,Math.floor((mx-L)/slot)));line(X(i),8,X(i),H-4,css('--mut'),1);$('tip').textContent=`${Math.min(T,first+(i+1)*q)-T} bars${q>1?` (candle of ${q})`:''}: open ${f(D.o[i])}, high ${f(D.h[i])}, low ${f(D.l[i])}, close ${f(D.c[i])} p, StdDev ${D.sd[i].toFixed(1)}, RSI ${D.rsi[i].toFixed(0)}`}else $('tip').textContent=''}
function play(){if(timer)return stop();if(!S||S.done)return;$('play').textContent='Pause (space)';timer=setInterval(()=>go('hold',1),350)}
const one=(a,n)=>{stop();go(a,n)};$('n1').onclick=()=>one('hold',1);$('n4').onclick=()=>one('hold',up4());$('play').onclick=play;$('zoom').onclick=zoom;$('zn').onclick=zones;['v','buy','sell','exit','next'].forEach(a=>$(a).onclick=()=>one(a));
for(const k in RD){const b=document.createElement('button');b.textContent=k+' '+RD[k];b.onclick=()=>mark(+k);$('rd').append(b)}
document.querySelectorAll('button').forEach(b=>b.addEventListener('click',()=>b.blur()));
const keys={v:'v',b:'buy',s:'sell',x:'exit',n:'next'};
addEventListener('keydown',e=>{if(e.ctrlKey||e.metaKey||e.altKey)return;const k=e.key.toLowerCase();if(k==='arrowright')one('hold',1);else if(k==='arrowup')one('hold',up4());else if(RD[k]){if(!e.repeat)mark(+k)}else if(k===' '){if(!e.repeat)play()}else if(k==='z'){if(!e.repeat)zoom()}else if(k==='h'){if(!e.repeat)zones()}else if(keys[k]){if(!e.repeat)one(keys[k])}else return;e.preventDefault()});
cv.onmousemove=e=>{mx=e.offsetX;draw()};cv.onmouseleave=()=>{mx=null;draw()};addEventListener('resize',draw);matchMedia('(prefers-color-scheme:dark)').addEventListener('change',draw);
fetch('/state').then(r=>r.json()).then(s=>{take(s);if(s.pos||s.only)V='close';show()});
</script></body></html>""".replace("__READINGS__", json.dumps(READINGS))


# ------------------------------------------------------------------ report
def moved_raids(mk, raids, spans, t_from, seed=0, seeds=SEEDS):
    """Gross pips of each hunt's raids moved to random other days (same time of day ± 30 min, ATR 0.8–1.25 ×).

    spans: name → hold in bars per raid. Returns name → (seeds,) totals and the total best move within MAIN_H."""
    rng = np.random.default_rng(seed)
    mod = (mk.t.astype("datetime64[m]").astype(np.int64) % 1440).astype(int)
    top = max(int(v.max()) for v in spans.values())
    hb = round(MAIN_H / mk.m)
    tot = {k: np.zeros(seeds) for k in (*spans, "best")}
    hunts = np.array([r[0] for r in raids])
    rows = np.arange(mk.n)
    for h in np.unique(hunts):
        idx = np.flatnonzero(hunts == h)
        E = np.array([raids[j][1] for j in idx]); S = np.array([raids[j][3] for j in idx])
        d, off = E[0] - 1, E - E[0]
        gap = np.abs(mod - mod[d]); gap = np.minimum(gap, 1440 - gap)
        L = int(off[-1]) + top + 1
        ok = rows[(gap <= 30) & (mk.atr > 0) & (rows >= t_from) & (rows + L < mk.n)]
        ok = ok[contiguous(mk, ok, ok + L)]
        far = np.abs(np.log(mk.atr[ok] / mk.atr[d]))
        near = far <= np.log(1.25)
        ok = ok[near] if near.sum() >= 200 else ok[np.argsort(far)[:200]]      # a rare spike: the closest ones
        a = rng.choice(ok, seeds)[:, None] + 1 + off
        for k, v in spans.items():
            tot[k] += (S * (mk.o[a + v[idx]] - mk.o[a])).sum(1)
        w = a[:, :, None] + np.arange(hb)
        tot["best"] += np.where(S > 0, mk.h[w].max(2) - mk.o[a], mk.o[a] - mk.l[w].min(2)).sum(1)
    return tot


def paced_exits(mk, raids, cap, cost, G):
    """Exact mean and variance per raid of leaving at random at the user's own two exit rates (see Report).

    G: fill row per raid of the forced close (time limit or the session's guard); no decision is left after G − 2."""
    E, X, S = (np.array([r[j] for r in raids]) for j in (1, 2, 3))
    T = E[:, None] + np.arange(cap - 1)                          # decision rows; a fill is at T + 1
    prof = S[:, None] * (mk.c[T] - mk.o[E][:, None]) > cost
    upto = T <= np.minimum(X - 1, G - 2)[:, None]
    forced = X >= G
    last = np.arange(len(raids)), np.minimum(X - 1 - E, cap - 2)
    rate = [((prof[last] == p) & ~forced).sum() / max(1, (upto & (prof == p)).sum()) for p in (True, False)]
    h = np.where(prof, *rate)
    alive = np.cumprod(1 - h, axis=1)
    P = np.c_[h * np.c_[np.ones(len(raids)), alive[:, :-1]], alive[:, -1]]       # last column: held to the cap
    g = S[:, None] * (mk.o[np.minimum(E[:, None] + np.arange(1, cap + 1), G[:, None])] - mk.o[E][:, None])
    mean = (P * g).sum(1)
    return mean, (P * g ** 2).sum(1) - mean ** 2, prof[last], rate


def guard_exits(mk, E, S, cap, arm=None, keep=None, give=None, cut=None):
    """Exit fill row per trade for closed-bar guards in pips, the time limit (cap bars) if none fires.

    top     once the best close reached arm: close below keep × best (closeOnProfitPercentageSIG: arm 2.78, keep 0.95)
            or at best − give (its pip twin)
    bottom  close at −cut or worse (pips, one number or one per trade)"""
    T = E[:, None] + np.arange(cap - 1)
    up = S[:, None] * (mk.c[T] - mk.o[E][:, None])
    cut = None if cut is None else np.broadcast_to(cut, E.shape)[:, None]
    fire = np.logical_or(*guard_fire(up, np.maximum.accumulate(up, axis=1), arm, keep, give, cut))
    return np.where(fire.any(1), E + fire.argmax(1) + 1, E + cap)


def score(mk, raids, cap, cost, t_from, G, seeds=SEEDS):
    """All numbers of the report (pips)."""
    E, X, S = (np.array([r[j] for r in raids]) for j in (1, 2, 3))
    gross = S * (mk.o[X] - mk.o[E])
    spans = {m: np.full(E.size, max(1, round(m / mk.m))) for m in HORIZONS}
    spans["own"] = X - E
    ref = moved_raids(mk, raids, spans, t_from, seeds=seeds)
    w = E[:, None] + np.arange(round(MAIN_H / mk.m))
    you = {k: (S * (mk.o[E + v] - mk.o[E])).sum() for k, v in spans.items()}
    you["best"] = np.where(S > 0, mk.h[w].max(1) - mk.o[E], mk.o[E] - mk.l[w].min(1)).sum()
    z = {k: (you[k] - ref[k].mean()) / ref[k].std(ddof=1) for k in spans}
    mean, var, prof, rate = paced_exits(mk, raids, cap, cost, G)
    z["exit"] = (gross - mean).sum() / var.sum() ** 0.5 if var.sum() > 0 else np.nan
    return dict(gross=gross, you=you, ref=ref, z=z, ex_mean=mean, ex_sd=var.sum() ** 0.5, prof=prof, rate=rate)


def first_way(mk, E, S, cap, atrs=0.5):
    """1 = price went atrs × ATR your way first, 0 = against you first, 0.5 = both in one bar or neither within cap bars."""
    w = E[:, None] + np.arange(cap)
    up, dn = mk.h[w] - mk.o[E][:, None], mk.o[E][:, None] - mk.l[w]
    lv = atrs * mk.atr[E - 1][:, None]
    F, A = (np.where(S[:, None] > 0, x, y) >= lv for x, y in ((up, dn), (dn, up)))
    f, a = (np.where(x.any(1), x.argmax(1), cap) for x in (F, A))
    return np.where(f < a, 1.0, np.where(a < f, 0.0, 0.5))


def readings(ses, E, S, g, net):
    """Report parts on the marked readings and, in a live session, on entering before the candle's close."""
    mk = ses.mk
    way = first_way(mk, E, S, ses.C)
    q = max(1, round(15 / mk.m))
    soon = S * (mk.o[E + q] - mk.o[E])
    marks = np.array([ses.reads.get(int(e), 0) for e in E])
    table = lambda rows: [print(f"  {nm:26s}{m.sum():8d}{way[m].mean():11.0%}{'± %.0f' % (100 / m.sum() ** 0.5):>7s}{soon[m].mean():+11.2f}{g[m].mean():+9.2f}{net[m].sum():+9.0f}")
                          for nm, m in rows if m.any()]
    head = f"  {'':26s}{'raids':>8s}{'your way':>11s}{'(2 SD)':>7s}{'15 min p':>11s}{'gross p':>9s}{'net USD':>9s}"
    if marks.any():
        print(f"\nREADINGS you marked ('your way' = price went 0.5 ATR your way before 0.5 ATR against you; a coin: 50 %)\n{head}")
        table([(nm, marks == k) for k, nm in READINGS.items()] + [("not marked", marks == 0)])
        print("  A reading is worth a look when 'your way' is off 50 % by more than its 2 SD; with several readings one may be by luck.")
    if mk.chart is not None:
        shut = mk.ends[E - 1]
        print(f"\nLIVE CANDLE: entries before and at the candle's close\n{head}")
        table([("candle still forming", ~shut), ("candle closed", shut)])
        if (~shut).sum() > 1:
            wait = np.minimum(mk.first[mk.cid[E[~shut] - 1] + 1], mk.n - 1)          # first open after that candle
            d = S[~shut] * (mk.o[wait] - mk.o[E[~shut]])
            print(f"  Entering early instead of at that candle's close: {d.mean():+.2f} p better per raid (t {d.mean() / max(d.std(ddof=1), 1e-9) * d.size ** 0.5:+.1f})")


def zone_table(ses, E, S, g, net):
    """--zones: raids that ran into a zone the page showed, against the others."""
    mk, tz = ses.mk, turn_zones(ses.mk)
    kind = np.zeros(E.size, int)
    for j, (e, s) in enumerate(zip(E, S)):
        z = tz.ahead(last_closed(mk, e - 1), float(mk.c[e - 1]), int(s))
        kind[j] = 0 if z is None else 2 if z.strong else 1
    way = first_way(mk, E, S, ses.C)
    print(f"\nZONES at entry\n  {'':26s}{'raids':>8s}{'your way':>11s}{'(2 SD)':>7s}{'gross p':>9s}{'net USD':>9s}")
    for nm, m in (("into a strong zone", kind == 2), ("into a weaker zone", kind == 1), ("no zone just ahead", kind == 0)):
        if m.any():
            print(f"  {nm:26s}{m.sum():8d}{way[m].mean():11.0%}{'± %.0f' % (100 / m.sum() ** 0.5):>7s}{g[m].mean():+9.2f}{net[m].sum():+9.0f}")
    a, b = g[kind == 2], g[kind != 2]
    if min(a.size, b.size) > 1:
        t = (a.mean() - b.mean()) / max((a.var(ddof=1) / a.size + b.var(ddof=1) / b.size) ** 0.5, 1e-9)
        print(f"  Into a strong zone against all others: {a.mean() - b.mean():+.2f} p per raid (t {t:+.1f}); t <= -2: avoiding them is worth it")


def breath_table(ses, E, S, g, net):
    """--breath: raids entered soon after a mark the page showed, against the others."""
    mk, marks = ses.mk, breath_marks(ses.mk)
    kind = np.array([next((int(m) for m in marks[j - 2:j + 1][::-1] if m), 0) for j in (last_closed(mk, e - 1) for e in E)])
    way = first_way(mk, E, S, ses.C)
    print(f"\nBREATH at entry (mark on one of the last 3 closed candles)\n  {'':26s}{'raids':>8s}{'your way':>11s}{'(2 SD)':>7s}{'gross p':>9s}{'net USD':>9s}")
    for nm, m in (("breath full", kind > 0), ("breath empty", kind < 0), ("no mark", kind == 0)):
        if m.any():
            print(f"  {nm:26s}{m.sum():8d}{way[m].mean():11.0%}{'± %.0f' % (100 / m.sum() ** 0.5):>7s}{g[m].mean():+9.2f}{net[m].sum():+9.0f}")


def exhaustion(ch):
    """Mechanical pattern per closed chart candle (V1-T228): full candle of 0.75–2 ATR, then two shrinking ones of its colour.

    Returns the side of the bet (+1 after a red run, −1 after a green one, 0 = no pattern)."""
    B = ch.c - ch.o
    a = pd.Series(ch.h - ch.l).rolling(21).mean().shift(1).to_numpy()
    b, g = np.abs(B), np.sign(B)
    full = (b >= 0.6 * (ch.h - ch.l)) & (b >= 0.75 * a) & (b < 2 * a)
    out = np.zeros(B.size, int)
    hit = full[:-2] & (g[1:-1] == g[:-2]) & (g[2:] == g[:-2]) & (b[1:-1] < b[:-2]) & (b[2:] < b[1:-1])
    out[2:] = np.where(hit, -g[:-2], 0)
    return out


def mark_side(mk, t):
    """Side of a V mark at row t: against the biggest body of the last five candles, the forming one included."""
    ch, j = mk.chart or mk, int(t if mk.chart is None else mk.cid[t])
    body = ch.c[j - 4:j + 1] - ch.o[j - 4:j + 1]
    if mk.chart is not None:
        body[-1] = mk.c[t] - ch.o[j]             # only what the page had shown by then
    return -int(np.sign(body[np.abs(body).argmax()])) or 1


def venge_table(ses):
    """--vengeance: all V marks against random similar days, the taken ones, the pattern and the wait."""
    mk, V = ses.mk, ses.marks
    q = {h: round(h / mk.m) for h in (15, 30, 60)}
    if len(V) < 2:
        return
    t = np.array([m[1] for m in V])
    S = np.array([mark_side(mk, x) for x in t])
    took = np.array([m[2] is not None for m in V])
    pat = exhaustion(mk.chart or mk)
    rule = np.array([pat[last_closed(mk, x)] != 0 or pat[last_closed(mk, x) - 1] != 0 for x in t])
    E = t + 1
    way = first_way(mk, E, S, ses.C)
    ref = moved_raids(mk, [(m[0], e, e, s) for m, e, s in zip(V, E, S)], {h: np.full(E.size, k) for h, k in q.items()}, ses.W + WARM)
    mv = {h: S * (mk.o[E + k] - mk.o[E]) for h, k in q.items()}
    print(f"\nVENGEANCE: {len(V)} V marks, {took.sum()} taken; each bet against the biggest candle of the last five, from the moment of V\n  {'':26s}{'marks':>8s}{'your way':>11s}{'(2 SD)':>7s}"
          + "".join(f"{f'{h} min p':>11s}" for h in q))
    for nm, m in (("all marks", took | True), ("taken", took), ("seen, not taken", ~took), ("mechanical pattern there", rule), ("your eye only", ~rule)):
        if m.any():
            print(f"  {nm:26s}{m.sum():8d}{way[m].mean():11.0%}{'± %.0f' % (100 / m.sum() ** 0.5):>7s}" + "".join(f"{mv[h][m].mean():+11.2f}" for h in q))
    print(f"  {'random similar days':26s}{'':26s}" + "".join(f"{ref[h].mean() / len(V):+11.2f}" for h in q))
    print(f"  {'z of all marks':26s}{'':26s}" + "".join(f"{(mv[h].sum() - ref[h].mean()) / ref[h].std(ddof=1):+11.2f}" for h in q))
    if took.any():
        fill = np.array([m[2] for m in V if m[2] is not None])
        side = {e: s for _, e, _, s in ses.raids}
        have = np.array([f in side for f in fill])
        f, e0 = fill[have], E[took][have]
        sd = np.array([side[x] for x in f])
        w = sd * (mk.o[f] - mk.o[e0])
        print(f"  You entered {np.median(f - e0) * mk.m:.0f} min after V (median), on the side above in {(sd == S[took][have]).mean():.0%}; waiting cost {w.mean():+.2f} p per raid (minus = you got a better price)")


def mark_report(ses, labels):
    """--exhaustion: the way the marks expected, against the same marks on random similar days."""
    mk, V = ses.mk, ses.marks
    n = len(V)
    if n < 2:
        raise SystemExit("Fewer than two marks: nothing to judge yet.")
    t = np.array([m[1] for m in V])
    S = np.array([mark_side(mk, m[1]) * m[2] for m in V])
    E, hunts = t + 1, {m[0] for m in V}
    print(f"Session {os.path.basename(ses.path)}: {mk.name} {mk.tf}, exhaustion marks only, {n} of {ses.cfg['n']} marks in {len(hunts)} of {len({q[0] for q in ses.rows})} hunts")
    if not ses.done:
        print("Not finished: an early look, not the result. Deciding to stop or go on because of it biases the test.")
    q = {h: round(h / mk.m) for h in (15, 30, 60)}
    spans = {h: np.full(n, k) for h, k in q.items()}
    ref, back = (moved_raids(mk, [(m[0], e, e, s) for m, e, s in zip(V, E, side)], spans, ses.W + WARM) for side in (S, -S))
    mv = {h: S * (mk.o[E + k] - mk.o[E]) for h, k in q.items()}
    way = first_way(mk, E, S, ses.C)
    pat = exhaustion(mk.chart or mk)
    rule = np.array([pat[last_closed(mk, x)] != 0 or pat[last_closed(mk, x) - 1] != 0 for x in t])
    print(f"Marks for up {(S > 0).sum()}, for down {(S < 0).sum()}; turned round by you {sum(m[2] < 0 for m in V)}\n\n  {'':26s}{'marks':>8s}{'right way':>11s}{'(2 SD)':>7s}" + "".join(f"{f'{h} min p':>11s}" for h in q))
    for nm, m in (("all marks", way >= 0), ("mechanical pattern there", rule), ("your eye only", ~rule)):
        if m.any():
            print(f"  {nm:26s}{m.sum():8d}{way[m].mean():11.0%}{'± %.0f' % (100 / m.sum() ** 0.5):>7s}" + "".join(f"{mv[h][m].mean():+11.2f}" for h in q))
    print(f"  {'random similar days':44s}" + "        " + "".join(f"{ref[h].mean() / n:+11.2f}" for h in q))
    print(f"  {'z of all marks':44s}" + "        " + "".join(f"{(mv[h].sum() - ref[h].mean()) / ref[h].std(ddof=1):+11.2f}" for h in q))
    w = E[:, None] + np.arange(round(MAIN_H / mk.m))
    up, dn = mk.h[w].max(1) - mk.o[E], mk.o[E] - mk.l[w].min(1)
    for nm, x, y in (("furthest the marked way", np.where(S > 0, up, dn), ref), ("furthest the old way", np.where(S > 0, dn, up), back)):
        print(f"  {nm + f', {MAIN_H} min':34s}{x.mean():7.2f} p, random {y['best'].mean() / n:.2f}, z {(x.sum() - y['best'].mean()) / y['best'].std(ddof=1):+.2f}")
    print("  Right way = price went 0.5 ATR the marked way before 0.5 ATR the old way; a coin: 50 %. A tired move shows a small 'old way' (z -2 or less).")
    if labels:
        pd.DataFrame(dict(hunt=[m[0] for m in V], time=mk.t[t], side=S, way=way, pattern=rule, **{f"p{h}": mv[h].round(2) for h in q})).to_csv(labels, index=False)
        print(f"→ {labels} ({n} marks)")


def report(ses, labels):
    if ses.only:
        return mark_report(ses, labels)
    mk, cfg, raids = ses.mk, ses.cfg, ses.raids
    upp, cost = costs(cfg)
    n = len(raids)
    if n < 2:
        raise SystemExit("Fewer than two finished raids: nothing to judge yet.")
    E, X, S = (np.array([q[j] for q in raids]) for j in (1, 2, 3))
    G = guard_exits(mk, E, S, ses.C, cut=ses.cut * mk.atr[E - 1], **ses.top) if ses.cut is not None else E + ses.C
    r = score(mk, raids, ses.C, cost, ses.W + WARM, G)
    g, z, net = r["gross"], r["z"], (r["gross"] - cost) * upp
    opened = len({q[0] for q in ses.rows})
    print(f"Session {os.path.basename(ses.path)}: {mk.name} {mk.tf}{', live by the minute' if mk.chart is not None else ''}, {n} of {cfg['n']} raids in {len({q[0] for q in raids})} of {opened} hunts, cost {cost:.2f} p")
    if ses.cut is not None:
        print(f"Guarded by the bench: loss cut at {ses.cut:g} ATR, {GUARD[cfg['guard']['kind']]}")
    if not ses.done:
        print("Not finished: an early look, not the result. Deciding to stop or go on because of it biases the test.")
    if len({q[0] for q in raids}) < 30:
        print("Raids from fewer than 30 hunts: a few days decide the result, so read every z with care.")
    print(f"\nYou: net {net.sum():+.0f} USD ({net.mean():+.2f} per raid), win {(net > 0).mean():.2f}, worst {net.min():+.0f}, best {net.max():+.0f}")
    print(f"     gross {g.mean():+.2f} p per raid − cost {cost:.2f} p; held {np.median(X - E) * mk.m:.0f} min (median); {(S > 0).sum()} buys, {(S < 0).sum()} sells")

    row = lambda nm, k: print(f"  {nm:26s}{r['you'][k] / n:+8.2f}{r['ref'][k].mean() / n:+9.2f}" + (
        f"{r['ref'][k].std(ddof=1) / n:7.2f}{z[k]:+7.2f}" if k in z else "   (what was on offer; no z: fast markets stay fast)"))
    print(f"\nENTRIES: gross pips per raid against the same raids on random similar days\n  {'':26s}{'you':>8s}{'random':>9s}{'SD':>7s}{'z':>7s}")
    for m in HORIZONS:
        row(f"after {m} min" + (" (main)" if m == MAIN_H else ""), m)
    row("whole raid, your holding", "own")
    row(f"best move within {MAIN_H} min", "best")
    print(f"  Clear at this number of raids: an entry worth {2 * r['ref'][MAIN_H].std(ddof=1) / n:.1f} p or more after {MAIN_H} min (z 2)")
    d = E - 1
    k = mk.k                                                    # minutes per chart candle in a --live session, else 1
    b = np.arange(32 * k)
    hi, lo = mk.h[d[:, None] - b].max(1), mk.l[d[:, None] - b].min(1)
    place = np.where(S > 0, mk.c[d] - lo, hi - mk.c[d]) / np.maximum(hi - lo, 1e-9)
    print(f"  Lateness: {np.mean(S * (mk.c[d] - mk.c[d - 8 * k]) / mk.atr[d]):+.1f} ATR already run your way in 8 bars, at {place.mean():.0%} of the 32-bar range"
          "\n            (a coin: 0.0 ATR, 50 %; the 8 h rule on M30: 3.2 ATR, 92 %)")

    print(f"\nEXITS: your entries, left at random at your own pace\n  {'':26s}{'you':>8s}{'random':>9s}{'SD':>7s}{'z':>7s}")
    print(f"  {'gross pips per raid':26s}{g.mean():+8.2f}{r['ex_mean'].mean():+9.2f}" + (
        f"{r['ex_sd'] / n:7.2f}{z['exit']:+7.2f}" if r["ex_sd"] > 0 else "   (no early exit of your own: nothing to judge)"))
    forced = X >= G
    late = X - E >= ses.C
    lost = forced & ~late & (S * (mk.c[X - 1] - mk.o[E]) <= -(ses.cut or np.inf) * mk.atr[E - 1])
    for nm, m in (("left in profit", r["prof"] & ~forced), ("left not in profit", ~r["prof"] & ~forced), ("closed by the time limit", late),
                  ("closed by the loss cut", lost), ("closed by the profit guard", forced & ~late & ~lost)):
        if m.any():
            print(f"  {nm:26s}{g[m].mean():+8.2f}{r['ex_mean'][m].mean():+9.2f}   {m.sum()} raids")

    print(f"\nGUARDS on your entries ({'every minute' if mk.chart is not None else 'closed bars'}, {ses.C * mk.m // 60} h limit)\n  {'':34s}{'gross p':>8s}{'net USD':>9s}{'win':>6s}{'worst':>7s}{'you − guard, t':>16s}")
    yours = np.where(~r["prof"] & ~forced, X, E + ses.C)         # your loss cuts, winners left to the guard
    guards = {"your exits": X, "your loss cuts, no top guard": yours}
    for nm, top in TOPS.items():
        guards[nm] = guard_exits(mk, E, S, ses.C, **top)
        guards["  + your loss cuts" + " " * len(guards)] = np.minimum(guards[nm], yours)
        guards[f"  + loss cut at {CUT_ATR:.0f} ATR" + " " * len(guards)] = guard_exits(mk, E, S, ses.C, cut=CUT_ATR * mk.atr[d], **top)
    for nm, Y in guards.items():
        q = S * (mk.o[Y] - mk.o[E])
        u, dif = (q - cost) * upp, g - q
        t = f"{dif.mean() / dif.std(ddof=1) * n ** 0.5:+16.2f}" if dif.std() > 0 else ""
        print(f"  {nm.rstrip():34s}{q.mean():+8.2f}{u.sum():+9.0f}{(u > 0).mean():6.2f}{u.min():+7.0f}{t}")

    readings(ses, E, S, g, net)
    if ses.venge:
        venge_table(ses)
    if cfg.get("zones"):
        zone_table(ses, E, S, g, net)
    if cfg.get("breath"):
        breath_table(ses, E, S, g, net)
    a = mk.atr[d]
    big = a >= np.median(a)
    print(f"\nBy candle size at entry\n  {'':26s}{'raids':>8s}{'gross p':>9s}{'net USD':>9s}")
    for nm, m in ((f"ATR below {np.median(a):.1f} p", ~big), (f"ATR {np.median(a):.1f} p and more", big)):
        if m.any():
            print(f"  {nm:26s}{m.sum():8d}{g[m].mean():+9.2f}{net[m].sum():+9.0f}")
    if labels:
        rows = [(h, mk.t[t], 0 if p is None else p[1], np.nan if p is None else round(p[1] * (mk.c[t] - mk.o[p[0]]), 2),
                 round(mk.atr[t], 3), act, READINGS.get(ev.get("read"), "")) for (h, t, p, act), ev in zip(ses.rows, ses.events)]
        pd.DataFrame(rows, columns=["hunt", "time", "side", "up_pips", "atr_pips", "action", "reading"]).to_csv(labels, index=False)
        print(f"→ {labels} ({len(rows)} decisions)")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start", help="start or resume a session in the browser")
    s.add_argument("--session", default="raid")
    s.add_argument("--port", type=int, default=8766)
    s.add_argument("--bars", default="logs/bars/4_M1_2020-12-09_2026-12-18.csv", help="M1 bar CSV")
    s.add_argument("--tf", default="M5", choices=TFS)
    s.add_argument("--start", default="2021-01-04", help="first hunt date")
    s.add_argument("--n", type=int, default=100, help="raids in the session")
    s.add_argument("--seed", type=int, default=1)
    s.add_argument("--guard", nargs="?", const="pct", default=None, choices=tuple(GUARD),
                   help=f"the bench closes raids: loss cut at {CUT_ATR:g} ATR and closeOnProfit (pct, default) or its pip twin (pips)")
    s.add_argument("--live", action="store_true", help="the last chart candle forms minute by minute (M2–M5)")
    s.add_argument("--zones", action="store_true", help="shade the regions where price turned back, with their counts")
    s.add_argument("--breath", action="store_true", help="mark where the Bollinger breath is full or empty")
    s.add_argument("--vengeance", action="store_true",
                   help=f"buy / sell only within {VENGE['window']} min after V (I see exhaustion); {VENGE['pause']} min pause after each exit")
    s.add_argument("--exhaustion", action="store_true", help="no trades: press V when you see exhaustion; --n counts the marks")
    s.add_argument("--hunt", type=float, default=4.0, help="hours per hunt")
    s.add_argument("--max-hold", type=float, default=4.0, help="longest raid in hours")
    s.add_argument("--days", type=float, default=5.0, help="market days shown before a hunt in the wide view")
    s.add_argument("--hours", type=float, default=8.0, help="hours of the slow average (fast = a sixth)")
    s.add_argument("--spread", type=float, default=0.3)
    s.add_argument("--commission", type=float, default=0.70)
    r = sub.add_parser("report", help="judge the entries and the exits of a session")
    r.add_argument("--session", default="raid")
    r.add_argument("--labels", default=None, help="CSV with one row per decision")
    a = ap.parse_args()
    if a.session != os.path.basename(a.session) or a.session.startswith("."):
        raise SystemExit("--session is a plain name")
    path = os.path.join(OUT_DIR, a.session + ".jsonl")

    if a.cmd == "report":
        if not os.path.exists(path):
            raise SystemExit(f"no session {path}")
        return report(RaidSession(path), a.labels)

    if os.path.exists(path):
        print(f"Resuming {a.session}: its own settings are used, the options above are ignored.")
        ses = RaidSession(path)
    else:
        cfg = {k: getattr(a, k) for k in ("tf", "start", "n", "seed", "hunt", "max_hold", "days", "hours", "spread", "commission")}
        cfg["bars"] = os.path.abspath(a.bars)
        if a.live:
            if a.tf == "M1":
                raise SystemExit("--live needs --tf M2 … M5: minutes are the finest data here")
            cfg["live"] = True
        if a.zones:
            cfg["zones"] = True
        if a.breath:
            cfg["breath"] = True
        if a.vengeance:
            cfg["venge"] = dict(VENGE)
        if a.exhaustion:
            if a.guard or a.vengeance:
                raise SystemExit("--exhaustion has no trades: leave out --guard and --vengeance")
            cfg["exhaustion"] = True
        if a.guard:
            cfg["guard"] = dict(kind=a.guard, cut=CUT_ATR)
        mk = market(cfg)
        cfg["hunts"] = pick_hunts(mk, cfg, seen_spans(cfg, a.session + ".jsonl"))
        if not cfg["hunts"]:
            raise SystemExit("no hunts left in this period")
        os.makedirs(OUT_DIR, exist_ok=True)
        with open(path, "x", encoding="utf-8") as f:
            f.write(json.dumps(cfg) + "\n")
        ses = RaidSession(path, mk)
        print(f"{len(cfg['hunts'])} hunts are ready; the session ends after {a.n} {'marks' if a.exhaustion else 'raids'}.")
    if ses.cut is not None:
        print(f"Guard on: loss cut at {ses.cut:g} ATR, {GUARD[ses.cfg['guard']['kind']]}. You pick the entry and may leave early.")
    if ses.mk.chart is not None:
        print(f"Live candle on: the last {ses.mk.tf} candle forms minute by minute.")
    if ses.cfg.get("zones"):
        print("Zones on: regions where price turned back, with their counts (H hides them).")
    if ses.cfg.get("breath"):
        print("Breath marks on: filled dot = full, ring = empty.")
    if ses.venge:
        print("Vengeance on: V marks exhaustion and unlocks buy / sell for {window} market minutes; {pause} minutes pause after each exit.".format(**ses.cfg["venge"]))
    if ses.only:
        print("Exhaustion marks only: V marks, no trades.")
    serve(RaidView(ses, costs(ses.cfg)[1]), a.port, PAGE)


if __name__ == "__main__":
    main()
