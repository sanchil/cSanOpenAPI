"""Strategy_4 (kinetic): KineticV4Sig as a tradable strategy (TASK 156; signal: TASK 154 / V1-T187,
docs/algo.txt §18; profiles ``kinetic`` / ``kinetic_manual``).

KineticV4Runner keeps, per symbol, its own closed-bar history (time, high, low, close) and one
KineticV4Sig. Each closed bar it appends the new bars from IndData, recomputes the three slopes
(fs, ss, bs in ATR units) over its history and passes the last one to the signal. The history is longer
than IndData's 2000-bar seed on M1 / M5 (the adaptive levels read 10 days of slopes and the base SMMA is
≈ 8 h of bars: M1 ≈ 14 100 bars, M5 ≈ 2 830, M15 ≈ 950; ``kv4_seed_bars``), so CTraderApp fetches a
separate history seed (``seed``) like the TodRVOL seed; until it arrives the signal stays in warm-up and
opens nothing. In replay the history fills bar by bar (trading starts after ≈ 10 days).

State is market-bound and rebuilt from the seed (no state file): after a gap the history is rebuilt from
IndData (or the next seed) and the level windows are primed from it (KineticV4Sig.prime).

Exit modes (``exit``):
  signal  the KineticV4 exit: CLOSE when fs, ss and bs are all flat, or the opposite signal (default)
  manual  no automatic exit: while a position is open every CLOSE and opposite signal is dropped (NOSIG);
          the position is closed by hand in cTrader. Entries are unchanged.
Re-entry (``reentry``): "any" = the rule (wait ``wait_bars`` bar(s) after an exit, then any signal), or
"fresh" = after an exit the market signal must first leave the trade zone (one NOSIG reading) before a
new entry, so a manual close is not re-opened on the same push.
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Dict, Iterable, Optional

from csys.ctypes import IndData, SIG
from capp.signals.kinetic_v4 import (KV4_BASE_HOURS, KV4_BASE_Q, KV4_FLAT, KV4_GATE, KV4_TRADE_Q,
                                     KV4_WINDOW_DAYS, KineticV4Reading, KineticV4Sig, kv4_seed_bars,
                                     kv4_periods, kv4_slopes, kv4_window)

from .profiles import KV4_EXITS, KV4_REENTRY



@dataclass(frozen=True)
class KineticV4Config:
    exit: str = "signal"
    trade_q: float = KV4_TRADE_Q
    trade_level: float = 0.0          # 0 = adaptive (trade_q quantile); > 0 = fixed ATR fraction
    flat_level: float = KV4_FLAT
    base_q: float = KV4_BASE_Q
    base_gate: float = KV4_GATE
    window_days: float = KV4_WINDOW_DAYS
    wait_bars: int = 1
    base_hours: float = KV4_BASE_HOURS
    reentry: str = "any"

    def __post_init__(self) -> None:
        if self.exit not in KV4_EXITS:
            raise ValueError(f"kv4 exit must be one of {KV4_EXITS}")
        if self.reentry not in KV4_REENTRY:
            raise ValueError(f"kv4 reentry must be one of {KV4_REENTRY}")
        if not (0 < self.trade_q < 1 and 0 < self.base_q < 1):
            raise ValueError("kv4 trade_q / base_q must be in (0, 1)")
        if self.trade_level < 0 or self.flat_level < 0 or self.base_gate < 0 or int(self.wait_bars) < 0:
            raise ValueError("kv4 trade_level, flat_level, base_gate, wait_bars must be >= 0")
        if 0 < self.trade_level <= self.flat_level:
            raise ValueError("kv4 needs trade_level > flat_level (or 0 = adaptive)")
        if self.window_days <= 0 or self.base_hours <= 0:
            raise ValueError("kv4 window_days and base_hours must be > 0")

    def make_sig(self, tf_minutes: int) -> KineticV4Sig:
        return KineticV4Sig(tf_minutes, trade_level=self.trade_level or None, trade_q=self.trade_q,
                            flat_level=self.flat_level, base_q=self.base_q, base_gate=self.base_gate,
                            window_days=self.window_days, wait_bars=int(self.wait_bars),
                            base_hours=self.base_hours)


@dataclass
class _SymState:
    tf: int
    maxlen: int
    t: deque = field(default_factory=deque)
    h: deque = field(default_factory=deque)
    l: deque = field(default_factory=deque)
    c: deque = field(default_factory=deque)
    sig: Optional[KineticV4Sig] = None
    fed: object = None                 # time of the last bar passed to sig
    last: Optional[KineticV4Reading] = None
    action: SIG = SIG.NOSIG
    need_fresh: bool = False
    prev_side: SIG = SIG.NOSIG

    def __post_init__(self) -> None:
        for name in "thlc":
            setattr(self, name, deque(maxlen=self.maxlen))


class KineticV4Runner:
    """Per-symbol KineticV4 state for Strategy_4."""

    def __init__(self, cfg: Optional[KineticV4Config] = None) -> None:
        self.cfg = cfg or KineticV4Config()
        self._st: Dict[int, _SymState] = {}

    # ---------------------------------------------------------------- history
    def seed_bars(self, tf_minutes: int) -> int:
        return kv4_seed_bars(tf_minutes, self.cfg.window_days, self.cfg.base_hours)

    def _state(self, sid: int, tf: int) -> _SymState:
        st = self._st.get(sid)
        if st is None or st.tf != tf:
            st = _SymState(tf, self.seed_bars(tf) + 50)
            self._st[sid] = st
        return st

    @staticmethod
    def _tf_minutes(ind: IndData) -> int:
        return max(1, int(round(float(getattr(ind, "period", 60) or 60) / 60.0)))

    def needs_seed(self, sid: int, tf_minutes: int) -> bool:
        """True while the history is shorter than the bars needed to trade at once."""
        st = self._st.get(int(sid))
        return st is None or len(st.c) < self.seed_bars(tf_minutes)

    def seed(self, sid: int, tf_minutes: int, bars: Iterable[dict]) -> int:
        """Merge closed history bars (dicts with time, high, low, close; any order) into the history and
        rebuild the signal on the next bar. Returns the history length."""
        st = self._state(int(sid), int(tf_minutes))
        rows = {b["time"]: (float(b["high"]), float(b["low"]), float(b["close"])) for b in bars}
        for t, h, l, c in zip(st.t, st.h, st.l, st.c):
            rows[t] = (h, l, c)
        st.t.clear(); st.h.clear(); st.l.clear(); st.c.clear()
        for t in sorted(rows)[-st.maxlen:]:
            h, l, c = rows[t]
            st.t.append(t); st.h.append(h); st.l.append(l); st.c.append(c)
        st.sig, st.fed = None, None
        return len(st.c)

    def _sync(self, st: _SymState, ind: IndData) -> bool:
        """Append IndData's new closed bars; rebuild from IndData after a gap. True if a bar was added."""
        n = len(ind.close) - 1                     # [-1] is the forming bar
        if n <= 0:
            return False
        times = list(ind.time)[:n]
        last = st.t[-1] if st.t else None
        if last is not None and times[0] > last:   # gap not covered by IndData: start again from it
            st.t.clear(); st.h.clear(); st.l.clear(); st.c.clear()
            st.sig, st.fed, last = None, None, None
        added = False
        hi, lo, cl = list(ind.high), list(ind.low), list(ind.close)
        for k in range(n):
            if last is None or times[k] > last:
                st.t.append(times[k]); st.h.append(float(hi[k])); st.l.append(float(lo[k]))
                st.c.append(float(cl[k]))
                added = True
        return added

    # ------------------------------------------------------------------- step
    def step(self, ind: IndData, sid: int, position_side: Optional[SIG]) -> SIG:
        """BUY / SELL / CLOSE / NOSIG for the last closed bar (call once per closed bar)."""
        side = position_side if position_side in (SIG.BUY, SIG.SELL) else SIG.NOSIG
        st = self._state(int(sid), self._tf_minutes(ind))
        added = self._sync(st, ind)
        if not st.c:
            return SIG.NOSIG
        if added or st.sig is None:
            fs, ss, bs = kv4_slopes(list(st.c), list(st.h), list(st.l), st.tf,
                                    periods=self._periods(st.tf))
            times = list(st.t)
            if st.sig is None or st.fed not in times:
                st.sig = self.cfg.make_sig(st.tf)
                w = kv4_window(st.tf, self.cfg.window_days)
                st.sig.prime(ss[-w - 1:-1], bs[-w - 1:-1])
                todo = [len(times) - 1]
                st.need_fresh, st.prev_side = False, side
            else:
                todo = list(range(times.index(st.fed) + 1, len(times)))
            for k in todo:                         # missed bars first (same position), then the last
                st.last = st.sig.update(fs[k], ss[k], bs[k], side)
                st.fed = times[k]
            st.action = self._apply_modes(st, side)
        return st.action

    def _periods(self, tf: int) -> tuple:
        return kv4_periods(tf, self.cfg.base_hours)

    def _apply_modes(self, st: _SymState, side: SIG) -> SIG:
        r = st.last
        a = r.action
        if st.prev_side in (SIG.BUY, SIG.SELL) and side == SIG.NOSIG and self.cfg.reentry == "fresh":
            st.need_fresh = True                   # just exited (by signal or by hand)
        st.prev_side = side
        if st.need_fresh and r.sig == SIG.NOSIG:
            st.need_fresh = False
        if side == SIG.NOSIG:
            if st.need_fresh and a in (SIG.BUY, SIG.SELL):
                return SIG.NOSIG
            return a
        if self.cfg.exit == "manual" and (a == SIG.CLOSE or (a in (SIG.BUY, SIG.SELL) and a != side)):
            return SIG.NOSIG
        return a

    # ---------------------------------------------------------------- reading
    def last_reading(self, sid: int) -> Optional[KineticV4Reading]:
        st = self._st.get(int(sid))
        return st.last if st else None

    def close_reason(self, sid: int, position_side: Optional[SIG] = None) -> str:
        r = self.last_reading(sid)
        if r is None:
            return "CLOSE (kinetic)"
        why = ("all three slopes flat" if r.action == SIG.CLOSE else f"opposite {r.sig.name}")
        return (f"CLOSE (kinetic {why}: fs {r.fs:+.3f} ss {r.ss:+.3f} bs {r.bs:+.4f} ATR/bar, "
                f"TL {r.tl:.3f} TLb {r.tlb:.4f})")

    def describe(self, sid: int) -> str:
        r = self.last_reading(sid)
        if r is None:
            return "kinetic: no reading"
        return (f"kinetic {r.zone} sig={r.sig.name} act={r.action.name} fs={r.fs:+.3f} ss={r.ss:+.3f} "
                f"bs={r.bs:+.4f} TL={r.tl:.3f} TLb={r.tlb:.4f}")

    def reset(self, sid: Optional[int] = None) -> None:
        if sid is None:
            self._st.clear()
        else:
            self._st.pop(int(sid), None)
