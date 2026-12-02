"""
Tick-volume metrics — buy / sell pressure proxies (TASKS.txt TASK 28, V1-T50/T51/T52; not MQ4).

The single home for tick-volume code. V1-T52 merged in the user's
TickVolumeTracker (formerly capp/physics/tick_volume.py): its strict
pressure, its smoothed pressure EMA, its mid range and its streaming
time-of-day RVOL now live in TickPressure / TickBar / TodRVOL below.

FX has no central tape. The broker's trendbar ``volume`` is a **tick count**:
the number of price updates in the bar. More updates usually mean more
activity, so normalised tick counts are a relative activity gauge for one
broker feed, not real traded volume. Nothing here is wired into signals,
strategies or execution yet. These are building blocks for later exits.

Two data sources:

1. **Bars** (``IndData`` open/high/low/close/tick_volume, and the replay CSVs).
   Available live and historically. Everything in section A works on these.
2. **Live quotes** (``ProtoOASpotEvent`` bid/ask; one event per quote
   change). Live only: the Open API has no historical tick stream.
   ``TickPressure`` (section B) classifies each quote update as up / down /
   zero and aggregates per bar; ``TodRVOL`` (section C) keeps a streaming
   time-of-day baseline from closed bars so live RVOL works across days.

Conventions: series are oldest → newest (``[-1]`` newest), like ``IndData``.
Vectorised functions return arrays aligned with their input, NaN where the
window is not yet full. The current (forming) bar is never part of its own
baseline: averages use the ``n`` bars *before* bar t, so a spike is not
diluted by itself.

Heuristics (see docs/design_v1.txt V1-T50 for the usage table):
- RVOL, rolling: ticks[t] / mean(ticks[t-n .. t-1]) for n = 5 / 15 / 30 bars.
- RVOL, time of day: removes the Asia / London / New York cycle that
  dominates raw counts. Two forms:
  - offline / vectorised ``rvol_tod``: ticks[t] / median(ticks at the same
    UTC minute on the previous ≤ 5 dates, at least 2). The median is robust
    to one news day.
  - live / streaming ``TodRVOL``: ticks / mean of the per-day mean ticks in
    the same 5-minute slot over the last ≤ 10 finished days (at least 3).
- Spike: RVOL >= 2 (news, breakouts, stop runs).
- Effort vs result: effort = RVOL, result = bar range / mean range.
  result / effort < 0.5: absorption (many ticks, little movement);
  > 2: thin market (few ticks moved price far).
- Bar pressure (CLV split): buy share = (C − L) / (H − L), sell = 1 − buy.
  buy_ticks = ticks · share. A bar that closes at its high counts as all
  buying. Zero-range bars split 50 / 50. This is an inference from the bar
  shape, not order flow.
- Delta: buy_ticks − sell_ticks per bar, its EMA, and its cumulative sum
  (CVD). Price making a new high while CVD does not is a divergence.
- Volume-price agreement (VPA): sign of the k-bar price move times the sign
  of the RVOL trend. +1 = the move is backed by rising activity
  (continuation), −1 = the move continues on fading activity (exhaustion).
- Quote pressure (live): each quote update is up if the mid rose, down if
  it fell, zero if unchanged. Logged two ways so the data can decide:
  strict imbalance (zero-ticks ignored, TickVolumeTracker) and tick-rule
  imbalance (zero-ticks take the previous direction). Both in [-1, 1].
- Smoothing: M1 tick counts are noisy, so use ``ema`` or ``resample_ticks``
  to 5 / 15 / 30-minute buckets.
"""

from __future__ import annotations

import calendar
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Sequence

import numpy as np

ArrayLike = Sequence[float]

TV_WINDOWS = (5, 15, 30)   # rolling RVOL windows (bars)
TV_TOD_DAYS = 5            # days of history for the time-of-day baseline
TV_SPIKE = 2.0             # RVOL at or above this is a spike
TV_ABSORB = 0.5            # result / effort below this: absorption
TV_THIN = 2.0              # result / effort above this: thin market
TV_EMA = 5                 # EMA span for delta / RVOL smoothing
TV_VPA_BARS = 5            # bars for the volume-price agreement test

_NAN = float("nan")


def _arr(x: ArrayLike) -> np.ndarray:
    return np.asarray(x, dtype=float)


# ============================================================ A. bar metrics
def rolling_mean_prior(x: ArrayLike, n: int) -> np.ndarray:
    """Mean of the ``n`` values before each index (excludes the value itself).
    NaN for the first ``n`` indices. NaN inputs (e.g. bars without quotes)
    are skipped: the mean is over the finite values in the window, and NaN
    when fewer than half of the window is finite."""
    if n < 1:
        raise ValueError("n must be >= 1")
    v = _arr(x)
    out = np.full(len(v), _NAN)
    if len(v) <= n:
        return out
    ok = np.isfinite(v)
    c = np.concatenate(([0.0], np.cumsum(np.where(ok, v, 0.0))))
    k = np.concatenate(([0], np.cumsum(ok)))
    tot = c[n:-1] - c[:-n - 1]
    cnt = k[n:-1] - k[:-n - 1]
    with np.errstate(divide="ignore", invalid="ignore"):
        out[n:] = np.where(cnt * 2 >= n, tot / cnt, _NAN)
    return out


def rvol(ticks: ArrayLike, n: int) -> np.ndarray:
    """Rolling relative volume: ticks[t] / mean(ticks[t-n .. t-1])."""
    t = _arr(ticks)
    base = rolling_mean_prior(t, n)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(base > 0, t / base, _NAN)


def tod_baseline(times: Sequence[datetime], ticks: ArrayLike,
                 days: int = TV_TOD_DAYS, bucket_min: int = 1) -> np.ndarray:
    """Median tick count at the same UTC minute-of-day bucket on the previous
    ``days`` *calendar dates that have data* (weekends and gaps are skipped
    naturally). NaN until at least 2 earlier days exist for that bucket.
    ``bucket_min`` > 1 pools neighbouring minutes (e.g. 5) for stability."""
    t = _arr(ticks)
    if len(times) != len(t):
        raise ValueError("times and ticks must have the same length")
    if days < 1 or bucket_min < 1:
        raise ValueError("days and bucket_min must be >= 1")
    # bucket → {date: [ticks, …]} (dicts keep insertion order = date order)
    hist: Dict[int, Dict] = {}
    out = np.full(len(t), _NAN)
    for i, ts in enumerate(times):
        b = (ts.hour * 60 + ts.minute) // bucket_min
        d = ts.date()
        per_day = hist.setdefault(b, {})
        earlier = [dd for dd in per_day if dd < d][-days:]
        if len(earlier) >= 2:
            out[i] = float(np.median([np.mean(per_day[dd]) for dd in earlier]))
        per_day.setdefault(d, []).append(t[i])
        while len(per_day) > days + 1:          # keep days earlier dates + today
            del per_day[next(iter(per_day))]
    return out


def rvol_tod(times: Sequence[datetime], ticks: ArrayLike,
             days: int = TV_TOD_DAYS, bucket_min: int = 1) -> np.ndarray:
    """Time-of-day relative volume: ticks / tod_baseline."""
    t = _arr(ticks)
    base = tod_baseline(times, t, days, bucket_min)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(base > 0, t / base, _NAN)


def spike(rv: ArrayLike, threshold: float = TV_SPIKE) -> np.ndarray:
    """1.0 where RVOL >= threshold, 0.0 below, NaN where RVOL is NaN."""
    r = _arr(rv)
    return np.where(np.isnan(r), _NAN, (r >= threshold).astype(float))


def clv_share(high: ArrayLike, low: ArrayLike, close: ArrayLike) -> np.ndarray:
    """Close-location buy share (C − L) / (H − L) in [0, 1]; 0.5 on zero range."""
    h, l, c = _arr(high), _arr(low), _arr(close)
    rng = h - l
    with np.errstate(divide="ignore", invalid="ignore"):
        s = np.where(rng > 0, (c - l) / rng, 0.5)
    return np.clip(s, 0.0, 1.0)


def bar_pressure(high: ArrayLike, low: ArrayLike, close: ArrayLike,
                 ticks: ArrayLike) -> Dict[str, np.ndarray]:
    """CLV split of each bar's ticks into buy / sell, plus delta and
    imbalance = delta / ticks in [-1, 1] (NaN for empty bars)."""
    share = clv_share(high, low, close)
    t = _arr(ticks)
    buy = t * share
    sell = t - buy
    delta = buy - sell
    with np.errstate(divide="ignore", invalid="ignore"):
        imb = np.where(t > 0, delta / t, _NAN)
    return {"buy": buy, "sell": sell, "delta": delta, "imbalance": imb}


def ema(x: ArrayLike, span: int = TV_EMA) -> np.ndarray:
    """EMA with alpha = 2 / (span + 1); NaNs are skipped (carry the last
    value). Seeded with the first finite value."""
    v = _arr(x)
    out = np.full(len(v), _NAN)
    a = 2.0 / (span + 1.0)
    cur = _NAN
    for i, x_i in enumerate(v):
        if x_i == x_i:
            cur = x_i if cur != cur else cur + a * (x_i - cur)
        out[i] = cur
    return out


def cvd(delta: ArrayLike) -> np.ndarray:
    """Cumulative delta (NaN treated as 0)."""
    return np.cumsum(np.nan_to_num(_arr(delta)))


def effort_result(high: ArrayLike, low: ArrayLike, ticks: ArrayLike,
                  n: int = 30) -> Dict[str, np.ndarray]:
    """Effort = rolling RVOL(n); result = range / mean(range of the n bars
    before). ratio = result / effort. state: −1 absorption (< TV_ABSORB),
    +1 thin (> TV_THIN), 0 normal, NaN when undefined."""
    h, l = _arr(high), _arr(low)
    rng = h - l
    effort = rvol(ticks, n)
    base = rolling_mean_prior(rng, n)
    with np.errstate(divide="ignore", invalid="ignore"):
        result = np.where(base > 0, rng / base, _NAN)
        ratio = np.where(effort > 0, result / effort, _NAN)
    state = np.where(np.isnan(ratio), _NAN,
                     np.where(ratio < TV_ABSORB, -1.0, np.where(ratio > TV_THIN, 1.0, 0.0)))
    return {"effort": effort, "result": result, "ratio": ratio, "state": state}


def vpa(close: ArrayLike, rv: ArrayLike, k: int = TV_VPA_BARS,
        span: int = TV_EMA) -> np.ndarray:
    """Volume-price agreement over ``k`` bars: sign(close[t] − close[t−k]) ·
    sign(EMA(RVOL)[t] − EMA(RVOL)[t−k]). +1 move confirmed by rising
    activity, −1 move on fading activity (exhaustion), 0 flat, NaN early."""
    c = _arr(close)
    r = ema(rv, span)
    out = np.full(len(c), _NAN)
    if len(c) > k:
        dp = np.sign(c[k:] - c[:-k])
        dr = np.sign(r[k:] - r[:-k])
        out[k:] = np.where(np.isnan(dr), _NAN, dp * dr)
    return out


def resample_ticks(times: Sequence[datetime], high: ArrayLike, low: ArrayLike,
                   close: ArrayLike, ticks: ArrayLike, minutes: int) -> Dict[str, list]:
    """Aggregate M1 bars into ``minutes`` buckets aligned to the UTC hour
    (tick counts summed, high max, low min, last close). Returns lists
    keyed time / high / low / close / ticks."""
    if minutes < 1:
        raise ValueError("minutes must be >= 1")
    out: Dict[str, list] = {"time": [], "high": [], "low": [], "close": [], "ticks": []}
    key = None
    for ts, h, l, c, v in zip(times, high, low, close, ticks):
        k = ts.replace(minute=ts.minute - ts.minute % minutes, second=0, microsecond=0)
        if k != key:
            key = k
            for name, val in (("time", k), ("high", h), ("low", l), ("close", c), ("ticks", v)):
                out[name].append(val)
        else:
            out["high"][-1] = max(out["high"][-1], h)
            out["low"][-1] = min(out["low"][-1], l)
            out["close"][-1] = c
            out["ticks"][-1] += v
    return out


@dataclass
class TickVolumeSnapshot:
    """Per-bar tick-volume metrics for one closed bar (bar metrics only)."""

    ticks: float = _NAN
    rvol5: float = _NAN
    rvol15: float = _NAN
    rvol30: float = _NAN
    rvol_tod: float = _NAN
    spike: float = _NAN           # 1 / 0 on the rolling RVOL(30)
    imbalance: float = _NAN       # CLV imbalance of this bar [-1, 1]
    delta_ema: float = _NAN       # EMA of CLV delta (ticks)
    effort_ratio: float = _NAN    # result / effort
    effort_state: float = _NAN    # −1 absorption, 0 normal, +1 thin
    vpa: float = _NAN             # +1 confirmed, −1 exhaustion


def tick_volume_snapshot(times: Sequence[datetime], high: ArrayLike, low: ArrayLike,
                         close: ArrayLike, ticks: ArrayLike, shift: int = 1,
                         tod_days: int = TV_TOD_DAYS) -> TickVolumeSnapshot:
    """All bar metrics at one bar (``shift`` = 1: last closed bar of an
    IndData-style series whose [-1] is still forming)."""
    n = len(ticks)
    i = n - 1 - shift
    snap = TickVolumeSnapshot()
    if i < 0:
        return snap
    t = _arr(ticks)
    rv = {w: rvol(t, w) for w in TV_WINDOWS}
    bp = bar_pressure(high, low, close, t)
    er = effort_result(high, low, t, 30)
    snap.ticks = float(t[i])
    snap.rvol5, snap.rvol15, snap.rvol30 = (float(rv[w][i]) for w in TV_WINDOWS)
    if len(times) == n:
        snap.rvol_tod = float(rvol_tod(list(times), t, tod_days)[i])
    snap.spike = float(spike(rv[30])[i])
    snap.imbalance = float(bp["imbalance"][i])
    snap.delta_ema = float(ema(bp["delta"])[i])
    snap.effort_ratio = float(er["ratio"][i])
    snap.effort_state = float(er["state"][i])
    snap.vpa = float(vpa(close, rv[30])[i])
    return snap


# ================================================= B. live quote tick rule
def bar_start(ts: datetime, bar_seconds: int = 60) -> datetime:
    """Start of the ``bar_seconds`` bucket containing ``ts``, aligned to the
    UTC epoch. Naive datetimes are treated as UTC and stay naive."""
    epoch = calendar.timegm(ts.utctimetuple()) if ts.tzinfo is None else int(ts.timestamp())
    return ts.replace(microsecond=0) - timedelta(seconds=epoch % bar_seconds)


@dataclass
class TickBar:
    """Quote-update counts for one bar.

    Every update with both sides known is compared with the previous mid:
    ``up`` / ``down`` = mid rose / fell, ``zero`` = mid unchanged. Two
    pressure definitions are kept so the live log can show which works:
    - strict (TickVolumeTracker): unchanged mids carry no direction,
      imbalance = (up − down) / (up + down)
    - tick rule: an unchanged mid takes the previous direction
      (``zero_up`` / ``zero_down``; ``zero_none`` before any direction)
    """

    start: Optional[datetime] = None
    n: int = 0              # quote updates (incl. the very first, unclassified)
    up: int = 0             # mid strictly up
    down: int = 0           # mid strictly down
    zero: int = 0           # mid unchanged (zero_up + zero_down + zero_none)
    zero_up: int = 0        # unchanged, last direction up (tick rule → up)
    zero_down: int = 0      # unchanged, last direction down (tick rule → down)
    zero_none: int = 0      # unchanged / first quote, no direction yet
    bid_up: int = 0         # bid moved up
    ask_down: int = 0       # ask moved down
    mid_high: float = _NAN  # highest / lowest mid seen in the bar
    mid_low: float = _NAN

    @property
    def net(self) -> int:
        return self.up - self.down

    @property
    def imbalance(self) -> float:
        """Strict pressure (up − down) / (up + down) in [-1, 1]."""
        s = self.up + self.down
        return (self.up - self.down) / s if s else _NAN

    @property
    def up_rule(self) -> int:
        return self.up + self.zero_up

    @property
    def down_rule(self) -> int:
        return self.down + self.zero_down

    @property
    def imbalance_rule(self) -> float:
        """Tick-rule pressure (zero-ticks inherit the last direction)."""
        s = self.up_rule + self.down_rule
        return (self.up_rule - self.down_rule) / s if s else _NAN


@dataclass
class TickPressure:
    """Per-symbol accumulator over live quote updates.

    Feed every quote change with :meth:`on_quote`. A spot event may carry
    only the side that changed, so pass the cached pair (``bid`` / ``ask``
    may also be None to keep the previous side, as in TickVolumeTracker).
    Bars roll on ``bar_seconds`` aligned to the UTC epoch. Only bars that
    received quotes exist; empty gaps (host sleep, weekend) create no bars.
    Closed bars are kept in ``bars`` (bounded by ``keep``). ``pressure_ema``
    is the EMA of the strict imbalance across closed bars.
    """

    bar_seconds: int = 60
    keep: int = 2000
    ema_bars: int = TV_EMA
    bars: List[TickBar] = field(default_factory=list)
    current: Optional[TickBar] = None
    pressure_ema: float = _NAN
    _mid: float = _NAN
    _bid: float = _NAN
    _ask: float = _NAN
    _dir: int = 0

    def on_quote(self, bid: Optional[float], ask: Optional[float],
                 ts: datetime) -> Optional[TickBar]:
        """Classify one quote update. Returns the bar that just closed when
        ``ts`` starts a new bar, else None."""
        closed = None
        start = bar_start(ts, self.bar_seconds)
        if self.current is None or start != self.current.start:
            if self.current is not None:
                closed = self._close(self.current)
            self.current = TickBar(start=start)
        b = self.current
        b.n += 1
        nb = bid if bid is not None and bid > 0 else self._bid
        na = ask if ask is not None and ask > 0 else self._ask
        if not (nb == nb and na == na):          # one side still unknown
            self._bid, self._ask = nb, na
            b.zero += 1
            b.zero_none += 1
            return closed
        mid = 0.5 * (nb + na)
        b.mid_high = mid if b.mid_high != b.mid_high else max(b.mid_high, mid)
        b.mid_low = mid if b.mid_low != b.mid_low else min(b.mid_low, mid)
        if self._mid == self._mid:
            if mid > self._mid:
                b.up += 1
                self._dir = 1
            elif mid < self._mid:
                b.down += 1
                self._dir = -1
            else:
                b.zero += 1
                if self._dir > 0:
                    b.zero_up += 1
                elif self._dir < 0:
                    b.zero_down += 1
                else:
                    b.zero_none += 1
            if self._bid == self._bid and nb > self._bid:
                b.bid_up += 1
            if self._ask == self._ask and na < self._ask:
                b.ask_down += 1
        else:
            b.zero += 1
            b.zero_none += 1
        self._mid, self._bid, self._ask = mid, nb, na
        return closed

    def _close(self, b: TickBar) -> TickBar:
        self.bars.append(b)
        if len(self.bars) > self.keep:
            del self.bars[0]
        p = b.imbalance
        if p == p:
            a = 2.0 / (self.ema_bars + 1.0)
            self.pressure_ema = p if self.pressure_ema != self.pressure_ema else (
                self.pressure_ema + a * (p - self.pressure_ema))
        return b

    def bar_at(self, start: datetime) -> Optional[TickBar]:
        """The bar (closed or current) that starts at ``start``, else None.
        ``start`` must use the same convention as the fed timestamps (the app
        feeds naive UTC, like ``IndData.time``)."""
        if self.current is not None and self.current.start == start:
            return self.current
        for b in reversed(self.bars):
            if b.start == start:
                return b
            if b.start is not None and b.start < start:
                break
        return None

    def imbalance(self, n_bars: int = 1, rule: bool = False) -> float:
        """Strict (or tick-rule) imbalance over the last ``n_bars`` closed bars."""
        sel = self.bars[-n_bars:]
        up = sum(b.up_rule if rule else b.up for b in sel)
        dn = sum(b.down_rule if rule else b.down for b in sel)
        return (up - dn) / (up + dn) if up + dn else _NAN

    def reset(self) -> None:
        self.bars.clear()
        self.current = None
        self.pressure_ema = _NAN
        self._mid = self._bid = self._ask = _NAN
        self._dir = 0


# ===================================== C. streaming time-of-day RVOL (live)
TOD_SLOT_MIN = 5            # time-of-day slot width (minutes)
TOD_DAYS = 10               # days of history per slot
TOD_MIN_DAYS = 3            # days needed before RVOL is valid


@dataclass
class TodRVOL:
    """Streaming time-of-day RVOL (from TickVolumeTracker).

    Baseline for a slot = mean over the last ``days`` *finished* days of
    that day's mean ticks-per-bar in the slot. RVOL of a bar = ticks /
    baseline once ``min_days`` days exist, else NaN. A day's slot value is
    stored when a later slot (or day) arrives, so a bar never sees its own
    day in its baseline.

    Feed closed bars only, in time order, with :meth:`update` (``ts`` = bar
    open time, naive UTC; ``ticks`` = the broker's bar tick count). Bars that
    never arrive (host sleep, weekend) are not counted as zero, unlike the
    original tracker, whose quote-driven bar close also closed empty bars
    and pulled baselines towards zero after every gap. The state lives in
    memory, so a restart starts again from the seeded history.
    """

    slot_min: int = TOD_SLOT_MIN
    days: int = TOD_DAYS
    min_days: int = TOD_MIN_DAYS
    last_ts: Optional[datetime] = None
    _hist: Dict[int, List[float]] = field(default_factory=dict)        # slot → day means
    _acc: Dict[tuple, List[float]] = field(default_factory=dict)       # (date, slot) → [sum, n]

    def slot(self, ts: datetime) -> int:
        return (ts.hour * 60 + ts.minute) // self.slot_min

    def baseline(self, ts: datetime) -> float:
        h = self._hist.get(self.slot(ts), [])
        return sum(h) / len(h) if len(h) >= self.min_days else _NAN

    def update(self, ts: datetime, ticks: float) -> float:
        """Add one closed bar; returns its RVOL (NaN until enough days).
        Bars at or before ``last_ts`` are ignored (safe to re-feed history)."""
        if self.last_ts is not None and ts <= self.last_ts:
            return _NAN
        self.last_ts = ts
        day, sl = ts.date(), self.slot(ts)
        for key in [k for k in self._acc if k[0] < day or (k[0] == day and k[1] < sl)]:
            tot, n = self._acc.pop(key)
            h = self._hist.setdefault(key[1], [])
            h.append(tot / n)
            if len(h) > self.days:
                del h[0]
        base = self.baseline(ts)
        acc = self._acc.setdefault((day, sl), [0.0, 0])
        acc[0] += float(ticks)
        acc[1] += 1
        return float(ticks) / base if base == base and base > 0 else _NAN


# ======================================================== D. log row fields
TICK_FIELDS = ("q_n", "q_up", "q_down", "q_zero", "q_zero_up", "q_zero_down",
               "q_net", "q_imb", "q_imb_rule", "q_pressure_ema",
               "q_bid_up", "q_ask_down", "q_mid_range")


def tick_volume_fields(snap: Optional[TickVolumeSnapshot], tb: Optional[TickBar],
                       pressure_ema: float = _NAN, pip_size: float = 0.0) -> Dict[str, float]:
    """Flat dict for logs / CSV: snapshot fields prefixed ``tv_`` and quote
    counts ``q_*`` (NaN when no quotes were seen for the bar).
    q_imb = strict pressure, q_imb_rule = tick-rule pressure, q_mid_range =
    mid high − low in pips (price units if ``pip_size`` is 0)."""
    out: Dict[str, float] = {}
    for k, v in asdict(snap or TickVolumeSnapshot()).items():
        out[f"tv_{k}"] = v
    if tb is None:
        out.update({k: _NAN for k in TICK_FIELDS})
        return out
    rng = tb.mid_high - tb.mid_low
    out.update({
        "q_n": tb.n, "q_up": tb.up, "q_down": tb.down, "q_zero": tb.zero,
        "q_zero_up": tb.zero_up, "q_zero_down": tb.zero_down,
        "q_net": tb.net, "q_imb": tb.imbalance, "q_imb_rule": tb.imbalance_rule,
        "q_pressure_ema": pressure_ema,
        "q_bid_up": tb.bid_up, "q_ask_down": tb.ask_down,
        "q_mid_range": rng / pip_size if pip_size > 0 else rng,
    })
    return out
