"""Swing label (TASK 41): y marks the trades a simple, repeatable swing rule
would have taken, independent of the bot's own signal.

Swing rule (ZigZag on closes): a turning point is confirmed once the close has
moved swing_pips (default 10; or k_atr × ATR pips when k_atr is set) away from
the leg's extreme. For two consecutive pivots P_j → P_j+1:
    bars P_j+1 … P_j+1 − 1  → y = BUY (up leg) / SELL (down leg)
    bar  P_j+1              → y = CLOSE
so the next leg's entry is the bar after the CLOSE (the execution policy: an
opposite signal only closes). Bars before the first pivot, and the unfinished
leg at a gap / flush, get y = "" (no trade).

Per row, over the next H bars (horizon):
    y_ret = close[t+H] − close[t]                     (pips, + = price up)
    mfe / mae = best / worst excursion of the y side  (pips, from highs / lows;
                                                       empty unless y is BUY / SELL)
A row is released once its label is final and its H bars are known, so live
rows reach the file late (a leg can last hours); flush() releases everything.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

LABEL_COLUMNS = ["y", "y_ret", "mfe", "mae"]


class SwingLabeler:
    def __init__(self, swing_pips: float = 10.0, k_atr: Optional[float] = None,
                 horizon: int = 30, max_pending: int = 4320) -> None:
        self.swing_pips, self.k_atr, self.horizon = float(swing_pips), k_atr, int(horizon)
        self.max_pending = int(max_pending)
        self.reset()

    def reset(self) -> None:
        self.seq = -1
        self.pending: List[Tuple[int, Dict[str, Any]]] = []    # (seq, row), oldest first
        self.final: Dict[int, str] = {}                         # seq → y once known
        self.bars: Dict[int, Tuple[float, float, float]] = {}   # seq → close, high, low (prices)
        self.pip = 0.0
        self.pivot: Optional[int] = None                        # last confirmed pivot seq
        self.dir = 0                                            # +1 up leg, −1 down leg, 0 none yet
        self.ext = self.hi = self.lo = 0.0
        self.ext_seq = self.hi_seq = self.lo_seq = -1

    def push(self, row: Dict[str, Any], close: float, high: float, low: float,
             pip: float, atr_pips: float = float("nan")) -> List[Dict[str, Any]]:
        """Add one closed bar's row; return the rows that are now complete."""
        self.seq += 1
        s, self.pip = self.seq, pip
        self.pending.append((s, row))
        self.bars[s] = (close, high, low)
        if close == close:
            k = self.k_atr
            thr = (k * atr_pips if k and atr_pips == atr_pips else self.swing_pips) * pip
            self._step(s, close, thr)
        out = self._release(force=False)
        while len(self.pending) > self.max_pending:             # no swing for days: give up on the oldest
            self.final.setdefault(self.pending[0][0], "")
            out += self._release(force=True, upto=self.pending[0][0])
        return out

    def flush(self) -> List[Dict[str, Any]]:
        """Release every pending row (gap, restart, shutdown); unknown y → ""."""
        out = self._release(force=True)
        self.reset()
        return out

    # ------------------------------------------------------------------ swing
    def _step(self, s: int, c: float, thr: float) -> None:
        if self.dir == 0:
            if self.hi_seq < 0 or c > self.hi:
                self.hi, self.hi_seq = c, s
            if self.lo_seq < 0 or c < self.lo:
                self.lo, self.lo_seq = c, s
            if c - self.lo >= thr:
                self._first_pivot(self.lo_seq, +1, c, s)
            elif self.hi - c >= thr:
                self._first_pivot(self.hi_seq, -1, c, s)
            return
        if self.dir * (c - self.ext) >= 0:                      # leg extends
            self.ext, self.ext_seq = c, s
        elif self.dir * (self.ext - c) >= thr:                  # reversal confirms the extreme
            side = "BUY" if self.dir > 0 else "SELL"
            for q in range(self.pivot + 1, self.ext_seq):
                self.final[q] = side
            self.final[self.ext_seq] = "CLOSE"
            self.pivot, self.dir = self.ext_seq, -self.dir
            self.ext, self.ext_seq = c, s

    def _first_pivot(self, p: int, d: int, c: float, s: int) -> None:
        for q in range(self.pending[0][0] if self.pending else p, p + 1):
            self.final[q] = ""
        self.pivot, self.dir, self.ext, self.ext_seq = p, d, c, s

    # ---------------------------------------------------------------- release
    def _release(self, force: bool, upto: Optional[int] = None) -> List[Dict[str, Any]]:
        out = []
        while self.pending:
            s, row = self.pending[0]
            if upto is not None and s > upto:
                break
            if not force and (s not in self.final or self.seq < s + self.horizon):
                break
            self.pending.pop(0)
            row.update(self._label(s, self.final.pop(s, "")))
            out.append(row)
        oldest = self.pending[0][0] if self.pending else self.seq + 1
        for q in [q for q in self.bars if q < oldest]:
            del self.bars[q]
        return out

    def _label(self, s: int, y: str) -> Dict[str, Any]:
        r: Dict[str, Any] = {"y": y, "y_ret": None, "mfe": None, "mae": None}
        H, pip = self.horizon, self.pip
        if pip <= 0 or self.seq < s + H or any(q not in self.bars for q in (s, s + H)):
            return r
        c0 = self.bars[s][0]
        fut = [self.bars[q] for q in range(s + 1, s + H + 1) if q in self.bars]
        r["y_ret"] = (self.bars[s + H][0] - c0) / pip
        hi = max(b[1] for b in fut)
        lo = min(b[2] for b in fut)
        if y == "BUY":
            r["mfe"], r["mae"] = (hi - c0) / pip, (lo - c0) / pip
        elif y == "SELL":
            r["mfe"], r["mae"] = (c0 - lo) / pip, (c0 - hi) / pip
        return r
