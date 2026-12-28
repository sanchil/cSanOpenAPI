"""Manual exit bench (V1-T199; first step of V1-T198 / TASK 161): are manual exits better than a coin-toss exit?

You replay real base trades (the 8 h rule of tools/exit_bench.py) bar by bar in the browser and decide HOLD or EXIT.
The page shows no date, symbol, price level or year, and the server sends only the bars already closed, so the future
is not in the browser. The report judges your exits like any exit sensor: against the base exit and a matched
random exit. Every decision is logged, so a session is also the label set for a later imitation model.

Rules of the test (the same as the exit bench)
  * decide at a bar's close, the exit fills at the next open; the base exit ends the trade if you never exit
  * you can only shorten a trade, not hold it past the base exit; the freed time stays flat
  * no undo: a decision is written to disk before the next bar is sent, a restart resumes at the same bar
  * no result is shown before the report, so one trade cannot teach you the next
  * trades are a random sample over all years (--seed); no chart shows the future of a trade still to come, and trades
    whose future was on a chart of another session on the same bars are left out

Commands
  python tools/manual_exit_bench.py start                      # new session or resume: USDJPY M30, 150 trades
  python tools/manual_exit_bench.py start --session practice --n 5 --seed 99     # get used to the keys first
  python tools/manual_exit_bench.py start --session h1 --tf H1 --bars logs/bars/1_M1_2023-12-14_2026-12-18.csv
  python tools/manual_exit_bench.py report [--session NAME] [--labels labels.csv]
  Keys: C curve trade or R raid, once when a trade opens; then → next bar, ↑ four bars, space play / pause, X exit at
  this close; Z wide / close view.
Views (user, 2026-12-28): wide = the squeezed chart, --context bars before the entry (960 = 20 days on M30), where single
candles vanish and old ranges show; close = the last 120 bars before the entry. A trade opens wide; C stays wide, R zooms
in, Z switches at any time. The view is logged with every decision and the report adds a 'By view' table (a trade belongs
to the view most of its decisions were made in). Wide charts overlap, so these sessions run in time order: a chart can
show how an earlier trade went on, never a later one. Finish the session, or it covers only the early years.
--context 240 or less gives the old single view with separate windows in random order.
Modes (user, 2026-12-26): C = a smooth curve, hold until it bends or reaches the far edge of its range; R = no clear
pattern, take the profit when candles and shadows turn. The choice comes first and is final, so the report can judge
the two styles apart. start --no-modes leaves it out; sessions begun before modes existed resume without them.
A session is one append-only file, logs/manual_exits/<session>.jsonl (first line = settings and trades). Don't read it
before you finish: it holds the trade times.

Report
  base         the rule's own exit on the same trades
  random       constant hazard on every bar, tuned to your number of early exits
  random P/L   the same with two hazards, tuned to your number of exits in profit (after costs) and in a loss. This is
               the fair one: always leaving in profit has its own payoff shape, with no skill in it
  z            (you − random mean) / SD of the random runs; >= 2 is a real sign, |z| < 1 is a coin
Labels: one row per bar shown: HOLD 0 / EXIT 1, seen = 0 for bars passed inside a four-bar jump.
Looking at the report before all trades are done and then going on makes the result less strict; the report says so.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import numpy as np
import pandas as pd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

from exit_bench import SYMBOLS, TF_MIN, Bench, Market, base_rule8h, load, smma  # noqa: E402

OUT_DIR = os.path.join(ROOT, "logs", "manual_exits")
WARM = 600          # bars before the window used to warm StdDev / RSI
MAX_STEP = 4
MODES = {"C": "curve", "R": "raider"}
VIEWS = ("wide", "close")
CLOSE = 240         # most bars in the close view; a longer --context switches the wide view on


# ------------------------------------------------------------------ session
def build(cfg):
    """Market + base trades from the session settings."""
    sym = os.path.basename(cfg["bars"]).split("_")[0]
    if sym not in SYMBOLS:
        raise SystemExit(f"unknown symbol id {sym}")
    name, pip, upp, _ = SYMBOLS[sym]
    mk = Market(load(cfg["bars"], cfg["tf"], pip), cfg["tf"], name)
    pb = max(2, round(cfg["hours"] * 60 / mk.m))
    t0 = max(3 * pb + mk.W // 2, WARM + cfg["context"])
    if cfg["start"]:
        t0 = max(t0, int(np.searchsorted(mk.t, np.datetime64(cfg["start"]))))
    trades, pb = base_rule8h(mk, cfg["hours"], t0)
    swap = ("US", "JP", 10000.0) if sym == "4" else ("EU", "US", 11500.0)
    return mk, trades, pb, upp, cfg["spread"] + cfg["commission"] / upp, swap


def seen_windows(cfg, own):
    """Chart windows already shown in the other sessions on the same bars and timeframe (a wide one counts from the
    last CLOSE bars before its entry: weeks of squeezed, dateless candles are not remembered)."""
    out = []
    for f in sorted(os.listdir(OUT_DIR)) if os.path.isdir(OUT_DIR) else []:
        if f.endswith(".jsonl") and f != own:
            s = Session(os.path.join(OUT_DIR, f))
            if (s.cfg["bars"], s.cfg["tf"]) == (cfg["bars"], cfg["tf"]):
                out += [(e - min(s.cfg["context"], CLOSE), x) for e, x, _ in s.trades[:s.i + 1]]
    return out


def sample(trades, n, seed, context, seen=()):
    """Random trades whose [entry − context, exit] windows overlap neither each other nor a seen one."""
    pick, used = [], list(seen)
    for i in np.random.default_rng(seed).permutation(len(trades)):
        e, x, s = trades[i]
        if x - e < 2:                       # no decision bar
            continue
        a = e - context
        if all(x < u or a > v for u, v in used):
            pick.append((int(e), int(x), int(s))); used.append((a, x))
            if len(pick) == n:
                break
    return pick


def sample_wide(trades, n, seed, seen=()):
    """Random trades whose future [entry, exit] was not on a seen chart, in time order (see Views)."""
    ok = [(int(e), int(x), int(s)) for e, x, s in trades if x - e >= 2 and all(x < u or e > v for u, v in seen)]
    return sorted(ok[i] for i in np.random.default_rng(seed).permutation(len(ok))[:n])


class Session:
    """Append-only decision log. Trade i sits at row t (last closed bar shown); exits[i] = decision bar or None."""

    def __init__(self, path):
        self.path = path
        with open(path, encoding="utf-8") as f:
            lines = [json.loads(ln) for ln in f if ln.strip()]
        self.cfg, self.events = lines[0], lines[1:]
        self.trades = [tuple(t) for t in self.cfg["trades"]]
        self.i, self.exits, self.modes = 0, {}, {}
        self.t = self.trades[0][0]
        for ev in self.events:
            self._apply(ev)

    def _apply(self, ev):
        e, x, _ = self.trades[self.i]
        if ev["act"] == "mode":
            self.modes[self.i] = ev["mode"]
            return
        if ev["act"] == "exit":
            self.exits[self.i] = self.t
        else:
            self.t += ev["n"]
            if self.t <= x - 2:
                return
            self.exits[self.i] = None       # base exit
        self.i += 1
        if self.i < len(self.trades):
            self.t = self.trades[self.i][0]

    @property
    def done(self):
        return self.i >= len(self.trades)

    @property
    def needs_mode(self):
        return bool(self.cfg.get("modes")) and not self.done and self.i not in self.modes

    def act(self, trade, t, act, n, mode=None, view=None):
        """Write one decision. A stale request (page out of step) changes nothing; the mode comes first and once."""
        if self.done or trade != self.i or t != self.t or act not in ("hold", "exit", "mode"):
            return
        if (act == "mode") != self.needs_mode or (act == "mode" and mode not in MODES):
            return
        ev = dict(trade=self.i, t=self.t, act=act, ts=round(time.time(), 2))
        if self.cfg.get("wide") and view in VIEWS:
            ev["view"] = view
        if act == "mode":
            ev["mode"] = mode
        if act == "hold":
            ev["n"] = min(max(int(n), 1), MAX_STEP, self.trades[self.i][1] - 1 - self.t)
        with open(self.path, "a", encoding="utf-8") as f:
            f.write(json.dumps(ev) + "\n")
            f.flush(); os.fsync(f.fileno())
        self.events.append(ev)
        self._apply(ev)


# ------------------------------------------------------------------ page data
class View:
    """What the browser may see: closed bars up to the session's row, in pips from the entry."""

    def __init__(self, mk, ses, pb, cost):
        self.mk, self.ses, self.cost = mk, ses, cost
        self.slow, self.fast = smma(mk.c, pb), smma(mk.c, max(2, round(pb / 6)))
        self._i, self._ind = -1, None

    def _indicators(self, i):
        if i != self._i:
            from csys.cindicators import applied_price, rsi, stddev
            mk = self.mk
            e, x, _ = self.ses.trades[i]
            a = e - self.ses.cfg["context"] - WARM
            sl = slice(a, x)
            o, h, l, c = (list(v[sl]) for v in (mk.o, mk.h, mk.l, mk.c))
            n = len(c)
            self._ind = (a, np.asarray(stddev(c, 21, size=n, ma_method="ema"), float),
                         np.asarray(rsi(applied_price(c, h, l, o, "weighted"), 21, size=n), float))
            self._i = i
        return self._ind

    def state(self):
        s, mk = self.ses, self.mk
        out = dict(total=len(s.trades), done=s.done, i=s.i, wide=bool(s.cfg.get("wide")))
        if s.done:
            return out
        e, _, side = s.trades[s.i]
        a, t, p0 = e - s.cfg["context"], s.t, mk.o[e]
        base, sd, rs = self._indicators(s.i)
        r = lambda v: [round(float(z), 2) for z in v]
        w, q = slice(a, t + 1), slice(a - base, t + 1 - base)
        up = side * (mk.c[e:t + 1] - p0)
        out.update(t=int(t), ask=s.needs_mode, mode=MODES.get(s.modes.get(s.i), ""), side=side, entry=int(e - a), cost=round(self.cost, 2), tf=mk.tf,
                   atr=round(float(mk.atr[t]), 1), up=round(float(up[-1]), 1), peak=round(float(up.max()), 1),
                   low=round(float(up.min()), 1), held=int(t - e + 1),
                   o=r(mk.o[w] - p0), h=r(mk.h[w] - p0), l=r(mk.l[w] - p0), c=r(mk.c[w] - p0),
                   slow=r(self.slow[w] - p0), fast=r(self.fast[w] - p0), sd=r(sd[q]), rsi=r(rs[q]))
        return out

    def post(self, q):
        self.ses.act(q.get("trade"), q.get("t"), q.get("act"), q.get("n") or 1, q.get("mode"), q.get("view"))
        return self.state()

    def progress(self):
        return f"{self.ses.i} of {len(self.ses.trades)} trades done."


PAGE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Manual exit bench</title><style>
:root{--bg:#fcfcfb;--ink:#1c1c1a;--mut:#6b6a65;--grid:#e8e7e2;--up:#2a78d6;--dn:#d95926;--slow:#1c1c1a;--fast:#8a6fd1;--btn:#efeee9}
@media(prefers-color-scheme:dark){:root{--bg:#1a1a19;--ink:#f2f1ec;--mut:#a3a19a;--grid:#33322f;--up:#4a94ea;--dn:#e2703f;--slow:#f2f1ec;--fast:#a48de0;--btn:#2b2a27}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.4 system-ui,sans-serif;height:100vh;display:flex;flex-direction:column}
header,footer{display:flex;gap:22px;align-items:center;padding:10px 18px;flex-wrap:wrap}b{font-variant-numeric:tabular-nums}
header span,.k{color:var(--mut)}#wrap{flex:1;min-height:0;position:relative}canvas{position:absolute;inset:0;width:100%;height:100%}
button{font:inherit;color:var(--ink);background:var(--btn);border:0;border-radius:6px;padding:8px 16px;cursor:pointer}
#exit{background:var(--ink);color:var(--bg)}#msg{margin:auto;max-width:34em;text-align:center}.sw{display:inline-block;width:14px;height:3px;vertical-align:middle;margin-right:5px}
</style></head><body><header id="hd"></header><div id="wrap"><canvas id="cv"></canvas></div><footer id="ft">
<span id="ask"><b>Which kind of trade is this?</b></span><button class="m" id="mc">Curve (C)</button><button class="m" id="mr">Raider (R)</button>
<button id="n1">Next bar →</button><button id="n4">4 bars ↑</button><button id="play">Play (space)</button><button id="exit">Exit now (X)</button><button id="zoom">Close view (Z)</button>
<span class="k"><i class="sw" style="background:var(--slow)"></i>slow average</span><span class="k"><i class="sw" style="background:var(--fast)"></i>fast average</span>
<span class="k">dashed: entry and break-even after costs</span><span class="k" id="tip"></span></footer><script>
let S=null,busy=false,timer=null,mx=null;const $=i=>document.getElementById(i),cv=$('cv'),css=n=>getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const f=v=>(v>=0?'+':'−')+Math.abs(v).toFixed(1);
function stop(){clearInterval(timer);timer=null;$('play').textContent='Play (space)'}
async function go(act,n,mode){if(busy||!S||S.done||S.ask!==(act==='mode'))return;busy=true;try{const old=S.i;
 const r=await fetch('/act',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({trade:S.i,t:S.t,act,n,mode,view:S.wide?V:undefined})});
 if(!r.ok)throw 0;S=await r.json();if(S.i!==old){stop();setV('')}else if(act==='mode')setV(S.mode);show()}catch(e){stop();$('tip').textContent='The server is not answering. Start the tool again and reload: your decisions are saved.'}busy=false}
let V='wide';const setV=m=>{V=m==='raider'?'close':'wide'};function zoom(){if(!S||S.done||!S.wide)return;V=V==='wide'?'close':'wide';show()}
function show(){if(S.done){$('ft').hidden=true;$('ft').style.display='none';$('hd').innerHTML='';$('wrap').innerHTML='<p id="msg" style="padding-top:30vh">All '+S.total+' trades are done. Stop the tool with Ctrl+C in the terminal and run the report command.</p>';return}
 ['ask','mc','mr'].forEach(i=>$(i).style.display=S.ask?'':'none');['n1','n4','play','exit'].forEach(i=>$(i).style.display=S.ask?'none':'');
 $('zoom').style.display=S.wide?'':'none';$('zoom').textContent=V==='wide'?'Close view (Z)':'Wide view (Z)';$('hd').innerHTML=`<b>${S.side>0?'BUY':'SELL'}</b>${S.mode?`<span>${S.mode} trade</span>`:''}<span>now <b style="color:var(--ink)">${f(S.up)} p</b></span><span>best close <b style="color:var(--ink)">${f(S.peak)} p</b></span><span>worst close <b style="color:var(--ink)">${f(S.low)} p</b></span><span>held <b style="color:var(--ink)">${S.held}</b> bars (${S.tf})</span><span>ATR <b style="color:var(--ink)">${S.atr}</b> p</span><span style="margin-left:auto">trade ${S.i+1} of ${S.total}</span>`;draw()}
function draw(){if(!S||S.done)return;const d=devicePixelRatio||1,W=cv.clientWidth,H=cv.clientHeight;cv.width=W*d;cv.height=H*d;const g=cv.getContext('2d');g.scale(d,d);g.font='12px system-ui';
 const N=S.c.length,from=S.wide&&V==='wide'?0:Math.max(0,N-240,S.wide?S.entry-120:0),n=N-from,L=14,R=62,slot=(W-L-R)/Math.max(n+4,60),X=i=>L+(i-from+.5)*slot;
 const pH=H*.66,sd0=H*.69,sdH=H*.13,r0=H*.85,rH=H*.13,rng=(a,b)=>{let lo=1e9,hi=-1e9;for(let i=from;i<N;i++){lo=Math.min(lo,a[i]);hi=Math.max(hi,b[i])}return[lo,hi]};
 let[lo,hi]=rng(S.l,S.h);lo=Math.min(lo,0);hi=Math.max(hi,0);const pad=(hi-lo)*.06;lo-=pad;hi+=pad;const Y=v=>8+(hi-v)/(hi-lo)*(pH-16);
 const line=(x1,y1,x2,y2,c,w,ds)=>{g.strokeStyle=c;g.lineWidth=w;g.setLineDash(ds||[]);g.beginPath();g.moveTo(x1,y1);g.lineTo(x2,y2);g.stroke();g.setLineDash([])};
 const txt=(s,x,y,c)=>{g.fillStyle=c||css('--mut');g.fillText(s,x,y)};
 const raw=(hi-lo)/6,mag=10**Math.floor(Math.log10(raw)),st=[1,2,5,10].map(k=>k*mag).find(k=>k>=raw);
 for(let v=Math.ceil(lo/st)*st;v<=hi;v+=st){line(L,Y(v),W-R,Y(v),css('--grid'),1);txt(Math.round(v*10)/10+' p',W-R+8,Y(v)+4)}
 const ex=X(S.entry)-slot/2;line(ex,8,ex,H-4,css('--mut'),1,[2,4]);txt('entry',ex+4,18);
 line(L,Y(0),W-R,Y(0),css('--ink'),1,[6,4]);line(ex,Y(S.side*S.cost),W-R,Y(S.side*S.cost),css('--mut'),1,[3,3]);
 const bw=Math.max(1,slot*.68);for(let i=from;i<N;i++){const u=S.c[i]>=S.o[i],c=css(u?'--up':'--dn');line(X(i),Y(S.h[i]),X(i),Y(S.l[i]),c,1);
  const y1=Y(Math.max(S.o[i],S.c[i])),y2=Y(Math.min(S.o[i],S.c[i]));if(u&&bw>3){g.fillStyle=css('--bg');g.fillRect(X(i)-bw/2,y1,bw,Math.max(1,y2-y1));g.strokeStyle=c;g.lineWidth=1.2;g.strokeRect(X(i)-bw/2,y1,bw,Math.max(1,y2-y1))}else{g.fillStyle=c;g.fillRect(X(i)-bw/2,y1,bw,Math.max(1,y2-y1))}}
 const path=(a,YY,c)=>{g.strokeStyle=c;g.lineWidth=2;g.beginPath();for(let i=from;i<N;i++)i===from?g.moveTo(X(i),YY(a[i])):g.lineTo(X(i),YY(a[i]));g.stroke()};
 g.save();g.beginPath();g.rect(L,0,W-L-R,pH);g.clip();path(S.slow,Y,css('--slow'));path(S.fast,Y,css('--fast'));g.restore();
 const[s1,s2]=rng(S.sd,S.sd),YS=v=>sd0+sdH-4-(v-s1)/((s2-s1)||1)*(sdH-22);line(L,sd0,W-R,sd0,css('--grid'),1);txt('StdDev 21 (breath)',L,sd0+14);path(S.sd,YS,css('--up'));txt(S.sd[N-1].toFixed(1)+' p',W-R+8,YS(S.sd[N-1])+4);
 const YR=v=>r0+rH-4-(Math.min(80,Math.max(20,v))-20)/60*(rH-22);line(L,r0,W-R,r0,css('--grid'),1);txt('RSI 21',L,r0+14);line(L,YR(50),W-R,YR(50),css('--grid'),1);path(S.rsi,YR,css('--up'));txt(S.rsi[N-1].toFixed(0),W-R+8,YR(S.rsi[N-1])+4);
 if(mx!==null){const i=Math.min(N-1,Math.max(from,Math.floor((mx-L)/slot)+from));line(X(i),8,X(i),H-4,css('--mut'),1);$('tip').textContent=`${i-N+1} bars: open ${f(S.o[i])}, high ${f(S.h[i])}, low ${f(S.l[i])}, close ${f(S.c[i])} p, StdDev ${S.sd[i].toFixed(1)}, RSI ${S.rsi[i].toFixed(0)}`}else $('tip').textContent=''}
function play(){if(timer)return stop();if(!S||S.done||S.ask)return;$('play').textContent='Pause (space)';timer=setInterval(()=>go('hold',1),350)}
$('n1').onclick=()=>{stop();go('hold',1)};$('n4').onclick=()=>{stop();go('hold',4)};$('play').onclick=play;$('exit').onclick=()=>{stop();go('exit')};$('zoom').onclick=zoom;$('mc').onclick=()=>go('mode',0,'C');$('mr').onclick=()=>go('mode',0,'R');
document.querySelectorAll('button').forEach(b=>b.addEventListener('click',()=>b.blur()));
addEventListener('keydown',e=>{if(e.ctrlKey||e.metaKey||e.altKey)return;const k=e.key;if(k==='ArrowRight'){stop();go('hold',1)}else if(k==='ArrowUp'){stop();go('hold',4)}else if(k===' '){if(!e.repeat)play()}else if(k==='x'||k==='X'){if(!e.repeat){stop();go('exit')}}else if(k==='c'||k==='C'){if(!e.repeat)go('mode',0,'C')}else if(k==='r'||k==='R'){if(!e.repeat)go('mode',0,'R')}else if(k==='z'||k==='Z'){if(!e.repeat)zoom()}else return;e.preventDefault()});
cv.onmousemove=e=>{mx=e.offsetX;draw()};cv.onmouseleave=()=>{mx=null;draw()};addEventListener('resize',draw);matchMedia('(prefers-color-scheme:dark)').addEventListener('change',draw);
fetch('/state').then(r=>r.json()).then(s=>{S=s;setV(s.mode);show()});
</script></body></html>"""


def serve(view, port, page=PAGE):
    """Local server for a bench page: view.state() → page data, view.post(request) → page data after a decision."""
    lock = threading.Lock()

    class H(BaseHTTPRequestHandler):
        def _send(self, body, kind):
            self.send_response(200)
            self.send_header("Content-Type", kind); self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers(); self.wfile.write(body)

        def _json(self, state):
            self._send(json.dumps(state).encode(), "application/json")

        def do_GET(self):
            with lock:
                if self.path == "/":
                    self._send(page.encode(), "text/html; charset=utf-8")
                elif self.path == "/state":
                    self._json(view.state())
                else:
                    self.send_error(404)

        def do_POST(self):
            if self.path != "/act" or self.headers.get("Content-Type") != "application/json":
                return self.send_error(404)
            q = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
            with lock:
                self._json(view.post(q))

        def log_message(self, *a):
            pass

    srv = ThreadingHTTPServer(("127.0.0.1", port), H)
    print(f"Open http://127.0.0.1:{srv.server_port}/ in the browser. Ctrl+C stops; every decision is saved.", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    print("\n" + view.progress())


# ------------------------------------------------------------------ report
def random_nets(b, n_prof, n_loss, split_pl, seeds):
    """Nets per trade (seeds × trades) of random exits matched on the number of early exits, or on both P/L counts."""
    def cut(hp, hl, seed):
        return np.random.default_rng(seed).random(b.T.size) < np.where(b.prof, hp, hl)

    def counts(hp, hl):
        c = np.zeros(2)
        for s in range(900, 908):                       # averaged: one draw is too rough on ~150 trades
            rows = np.flatnonzero(cut(hp, hl, s))
            first = rows[np.unique(b.tid[rows], return_index=True)[1]]
            c += (b.prof[first].sum(), (~b.prof[first]).sum())
        return c / 8

    def solve(fn, target):
        lo, hi = 1e-6, 1.0
        if target <= 0:
            return 0.0
        for _ in range(20):
            mid = (lo * hi) ** 0.5
            lo, hi = (mid, hi) if fn(mid) < target else (lo, mid)
        return hi

    if split_pl:
        hp = hl = 0.0
        for _ in range(6):                              # the two hazards compete for the same trades
            hp = solve(lambda h: counts(h, hl)[0], n_prof)
            hl = solve(lambda h: counts(hp, h)[1], n_loss)
    else:
        hp = hl = solve(lambda h: counts(h, h).sum(), n_prof + n_loss)
    nets = np.array([b._net(b.exits(cut(hp, hl, s))[0]) for s in range(seeds)])
    return nets, counts(hp, hl)


def decisions(b, exits):
    """Exit flag per decision row of the bench's trades; exits = decision bar or None per trade."""
    cond = np.zeros(b.T.size, bool)
    for i, t in enumerate(exits):
        if t is not None:
            cond[b.start[i] + t - b.trades[i][0]] = True
    return cond


def views(ses, k):
    """Trade → the view most of its decisions were made in."""
    n = {}
    for ev in ses.events:
        if ev["act"] != "mode" and "view" in ev and ev["trade"] < k:
            n.setdefault(ev["trade"], []).append(ev["view"] == "wide")
    return {i: VIEWS[0] if np.mean(v) >= 0.5 else VIEWS[1] for i, v in n.items()}


def by_group(ses, k, make, seeds, title, groups):
    """groups: name → trade numbers."""
    print(f"\nBy {title} (each against its own random P/L exits)")
    print(f"  {'':8s}{'trades':>7s}{'early':>7s}{'you':>8s}{'base':>8s}{'random':>8s}{'SD':>6s}{'z':>7s}")
    for nm, idx in groups.items():
        if not idx:
            print(f"  {nm:8s}{0:7d}")
            continue
        b = make([ses.trades[i] for i in idx])
        cond = decisions(b, [ses.exits[i] for i in idx])
        X, early = b.exits(cond)
        you, n_prof = b._net(X).sum(), int((cond & b.prof).sum())
        ref = ""
        if early:
            r = random_nets(b, n_prof, early - n_prof, True, seeds)[0].sum(axis=1)
            sd = r.std(ddof=1)
            ref = f"{r.mean():+8.0f}{sd:6.0f}{(you - r.mean()) / sd if sd else np.nan:+7.2f}"
        print(f"  {nm:8s}{len(idx):7d}{early:7d}{you:+8.0f}{b.base_net.sum():+8.0f}{ref}{'   few trades: read with care' if len(idx) < 40 else ''}")


def report(ses, seeds, labels):
    k = ses.i
    if k == 0:
        raise SystemExit("No finished trade yet.")
    mk, _, _, upp, cost, swap = build(ses.cfg)
    make = lambda trades: Bench(mk, trades, cost, upp, swap, [], seeds)
    b = make(ses.trades[:k])
    cond = decisions(b, [ses.exits[i] for i in range(k)])
    X, early = b.exits(cond)
    you, base = b._net(X), b.base_net
    n_prof = int((cond & b.prof).sum())
    print(f"Session {os.path.basename(ses.path)}: {mk.name} {mk.tf}, {k} of {len(ses.trades)} trades, cost {cost:.2f} p, swap on")
    if not ses.done:
        print("Not finished: an early look, not the result. Deciding to stop or go on because of it biases the test.")
    print(f"Early exits {early} ({n_prof} in profit after costs, {early - n_prof} not), {k - early} left to the base exit")

    print(f"\n{'':14s}{'net USD':>9s}{'per trade':>11s}{'win':>6s}{'worst':>8s}")
    for nm, v in (("you", you), ("base", base)):
        print(f"{nm:14s}{v.sum():+9.0f}{v.mean():+11.2f}{(v > 0).mean():6.2f}{v.min():+8.0f}")
    d = you - base
    if early > 1 and d.std() > 0:
        print(f"you − base     {d.sum():+.0f} USD, t {d.mean() / d.std(ddof=1) * k ** 0.5:+.2f} over {k} trades")
    if early:
        print(f"\n{'':14s}{'mean USD':>9s}{'SD':>7s}{'gain':>8s}{'z':>7s}{'you beat':>10s}   early exits, in profit / not")
        for nm, sp in (("random", False), ("random P/L", True)):
            R, c = random_nets(b, n_prof, early - n_prof, sp, seeds)
            r = R.sum(axis=1)
            sd = r.std(ddof=1)
            print(f"{nm:14s}{r.mean():+9.0f}{sd:7.0f}{you.sum() - r.mean():+8.0f}{(you.sum() - r.mean()) / sd if sd else np.nan:+7.2f}"
                  f"{(r < you.sum()).mean():10.0%}   {c[0]:.0f} / {c[1]:.0f}")
        print("\nBy end of the trade (your early exits only)")
        rows = np.flatnonzero(cond)
        for nm, m in (("TOP, in profit", b.prof[rows]), ("BOTTOM, not", ~b.prof[rows])):
            q = b.tid[rows][m]
            if q.size:
                print(f"  {nm:15s}{q.size:4d} exits   you {you[q].sum():+7.0f}   base {base[q].sum():+7.0f}   "
                      f"better than base in {(you[q] > base[q]).mean():.0%}")
    if ses.modes:
        by_group(ses, k, make, seeds, "mode", {nm: [i for i in range(k) if ses.modes.get(i) == m] for m, nm in MODES.items()})
    vw = views(ses, k)
    if vw:
        by_group(ses, k, make, seeds, "view", {v: [i for i in range(k) if vw.get(i) == v] for v in VIEWS})
    fills = b.S * (mk.o[b.T + 1] - mk.o[b.E]) - b.cost
    top = pd.Series(fills).groupby(b.tid).max().reindex(range(k)).to_numpy()
    top = np.maximum(top, [s * (mk.o[x] - mk.o[e]) - b.cost for e, x, s in b.trades]) * upp
    print(f"\nBest possible exit inside the same trades: {top.sum():+.0f} USD before swap (hindsight ceiling)")
    if labels:
        seen, view = np.zeros(b.T.size, int), np.full(b.T.size, "", dtype=object)
        for ev in ses.events:
            if ev["trade"] < k:
                j = b.start[ev["trade"]] + ev["t"] - ses.trades[ev["trade"]][0]
                seen[j] = 1
                view[j:j + ev.get("n", 1)] = ev.get("view", "")
        stop = np.array([ses.exits[i] if ses.exits[i] is not None else ses.trades[i][1] for i in range(k)])
        m = b.T <= stop[b.tid]
        mode = np.array([MODES.get(ses.modes.get(i), "") for i in range(k)])
        pd.DataFrame(dict(trade=b.tid, mode=mode[b.tid], view=view, time=mk.t[b.T], side=b.S, held=b.T - b.E + 1, up_pips=b.up.round(2),
                          peak_pips=b.peak.round(2), atr_pips=mk.atr[b.T].round(3), seen=seen,
                          exit=cond.astype(int)))[m].to_csv(labels, index=False)
        print(f"→ {labels} ({int(m.sum())} rows, {early} exits)")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("start", help="start or resume a session in the browser")
    s.add_argument("--session", default="main")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--bars", default="logs/bars/4_M1_2020-12-09_2026-12-18.csv", help="M1 bar CSV")
    s.add_argument("--tf", default="M30", choices=list(TF_MIN))
    s.add_argument("--start", default="2021-01-04", help="first entry date")
    s.add_argument("--n", type=int, default=150)
    s.add_argument("--seed", type=int, default=1)
    s.add_argument("--hours", type=float, default=8.0, help="base horizon of the rule")
    s.add_argument("--context", type=int, default=960,
                   help="bars shown before the entry in the wide view (960 = 20 days on M30); 240 or less: one view only")
    s.add_argument("--spread", type=float, default=0.3)
    s.add_argument("--commission", type=float, default=0.70)
    s.add_argument("--no-modes", action="store_true", help="don't ask for curve / raider when a trade opens")
    r = sub.add_parser("report", help="judge a session against the base and matched random exits")
    r.add_argument("--session", default="main")
    r.add_argument("--seeds", type=int, default=2000, help="random runs per reference")
    r.add_argument("--labels", default=None, help="CSV of HOLD / EXIT labels per bar")
    a = ap.parse_args()
    if a.session != os.path.basename(a.session) or a.session.startswith("."):
        raise SystemExit("--session is a plain name")
    path = os.path.join(OUT_DIR, a.session + ".jsonl")

    if a.cmd == "report":
        if not os.path.exists(path):
            raise SystemExit(f"no session {path}")
        return report(Session(path), a.seeds, a.labels)

    if os.path.exists(path):
        ses = Session(path)
        print(f"Resuming {a.session}: its own settings are used, the options above are ignored.")
        mk, _, pb, _, cost, _ = build(ses.cfg)
    else:
        cfg = {k: getattr(a, k) for k in ("tf", "start", "seed", "hours", "context", "spread", "commission")}
        cfg["modes"], cfg["wide"] = not a.no_modes, a.context > CLOSE
        cfg["bars"] = os.path.abspath(a.bars)
        mk, trades, pb, _, cost, _ = build(cfg)
        seen = seen_windows(cfg, a.session + ".jsonl")
        cfg["trades"] = sample_wide(trades, a.n, a.seed, seen) if cfg["wide"] else sample(trades, a.n, a.seed, a.context, seen)
        if not cfg["trades"]:
            raise SystemExit("no trades in this period")
        if len(cfg["trades"]) < a.n:
            print(f"Only {len(cfg['trades'])} trades are left that no session has shown; use a lower --tf or a longer file for {a.n}.")
        os.makedirs(OUT_DIR, exist_ok=True)
        with open(path, "x", encoding="utf-8") as f:
            f.write(json.dumps(cfg) + "\n")
        ses = Session(path)
    serve(View(mk, ses, pb, cost), a.port)


if __name__ == "__main__":
    main()
