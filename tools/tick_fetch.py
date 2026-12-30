"""Read-only download of past bid / ask ticks (V1-T216), one file per UTC day, gentle on the server and this machine.

  python tools/tick_fetch.py --symbol 4 --from 2026-12-07 --to 2026-12-18 [--pause 1.0] [--hours 1]
  → logs/ticks/<symbol>_<day>.npz   bid_t, ask_t = milliseconds UTC (oldest → newest); bid, ask = prices in 1/100000

It uses the login in .env, so ask before running it beside a live bot. It sends no orders, never gets the refresh token (the bot's tokens
stay as they are) and closes its own connection without the account logout. One request at a time, --pause seconds apart. Finished
days are skipped, so a stopped download goes on where it was; today is refused because it is not complete.
"""
from __future__ import annotations

import argparse
import os
import sys
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def decode(ticks) -> tuple:
    """Newest first; the first tick is absolute, the others are differences to the one before."""
    t = np.fromiter((x.timestamp for x in ticks), np.int64, len(ticks))
    p = np.fromiter((x.tick for x in ticks), np.int64, len(ticks))
    if t.size > 1:
        t[1:] = -np.abs(t[1:])
    return np.cumsum(t), np.cumsum(p)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--symbol", type=int, default=4)
    ap.add_argument("--from", dest="frm", required=True, help="first UTC day")
    ap.add_argument("--to", required=True, help="last UTC day (included)")
    ap.add_argument("--pause", type=float, default=1.0, help="seconds between requests")
    ap.add_argument("--hours", type=float, default=24, help="only the first hours of each day (trial; file name ends in _part)")
    ap.add_argument("--out-dir", default="logs/ticks")
    a = ap.parse_args()
    d0, d1 = (datetime.fromisoformat(x).replace(tzinfo=timezone.utc) for x in (a.frm, a.to))
    if d1 + timedelta(days=1) > datetime.now(timezone.utc):
        ap.error("--to must be a finished UTC day")
    os.makedirs(a.out_dir, exist_ok=True)
    name = lambda d: os.path.join(a.out_dir, f"{a.symbol}_{d:%Y-%m-%d}{'' if a.hours >= 24 else '_part'}.npz")
    days = [d0 + timedelta(days=i) for i in range((d1 - d0).days + 1)]
    days = [d for d in days if d.weekday() != 5 and not os.path.exists(name(d))]
    if not days:
        print("✅ nothing to do")
        return 0

    from ctrader_open_api.messages.OpenApiMessages_pb2 import ProtoOAGetTickDataReq
    from ctrader_open_api.messages.OpenApiModelMessages_pb2 import ProtoOAQuoteType
    from twisted.internet import defer, reactor, task

    from csys import CTraderOpenAPI, load_config

    api = CTraderOpenAPI(replace(load_config(), refresh_token=None, token_store=None))
    api.on_status = lambda m: print(m, flush=True)
    state = dict(started=False, failed=False, n=0)

    @defer.inlineCallbacks
    def page(kind, lo, hi):
        for attempt in range(4):
            try:
                q = ProtoOAGetTickDataReq()
                q.symbolId, q.type, q.fromTimestamp, q.toTimestamp = a.symbol, ProtoOAQuoteType.Value(kind), lo, hi
                r = yield api.send(q, f"tick_{state['n']}", timeout=30)
                state["n"] += 1
                yield task.deferLater(reactor, a.pause, lambda: None)
                return r
            except Exception as e:  # noqa: BLE001 — wait longer each time, then give up
                if attempt == 3:
                    raise
                print(f"⚠️  {e} — trying again", flush=True)
                yield task.deferLater(reactor, 10.0 * (attempt + 1), lambda: None)

    @defer.inlineCallbacks
    def side(kind, lo, hi):
        T, P = [], []
        while hi >= lo:
            r = yield page(kind, lo, hi)
            if not len(r.tickData):
                break
            t, p = decode(r.tickData)
            if not r.hasMore:
                T.append(t); P.append(p)
                break
            old = t[-1]
            keep = t > old                    # the oldest millisecond may be cut: take it with the next page
            if keep.any():
                T.append(t[keep]); P.append(p[keep]); hi = int(old)
            else:
                T.append(t); P.append(p); hi = int(old) - 1
        if not T:
            return np.zeros(0, np.int64), np.zeros(0, np.int32)
        return np.concatenate(T)[::-1], np.concatenate(P)[::-1].astype(np.int32)

    @defer.inlineCallbacks
    def run():
        try:
            for d in days:
                lo = int(d.timestamp() * 1000)
                hi = lo + int(a.hours * 3_600_000) - 1
                bt, b = yield side("BID", lo, hi)
                at, k = yield side("ASK", lo, hi)
                tmp = name(d) + ".tmp.npz"
                np.savez_compressed(tmp, bid_t=bt, bid=b, ask_t=at, ask=k)
                os.replace(tmp, name(d))
                print(f"   {d:%a %Y-%m-%d}: {bt.size} bid, {at.size} ask ticks ({state['n']} requests so far)", flush=True)
            print("✅ done")
        except Exception as e:  # noqa: BLE001
            state["failed"] = True
            print(f"❌ stopped: {e}")
        reactor.stop()

    def ready():
        if not state["started"]:
            state["started"] = True
            run()

    api.on_ready = ready
    api.run()
    return 1 if state["failed"] or api.fatal or not state["started"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
