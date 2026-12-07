"""Column registry (TASK 41). Each column is fn(ind, ctx) -> value, read at the
closed bar (shift 1; the forming bar is never used). NaN / None → empty cell
(= NULL, ignore). Distances, slopes and ATR in pips (user rule); price levels
stay prices. ctx carries the live context: quote (bid, ask), t_sig, sig,
position, symbol. Add a column with @column("name"); a preset is a list of names."""
from __future__ import annotations

from typing import Any, Callable, Dict, List

from capp.signals.stats import ma_slope_angles, mql_at, mql_index, resolve_pip

Column = Callable[[Any, Dict[str, Any]], Any]
COLUMNS: Dict[str, Column] = {}


def column(name: str):
    def reg(fn: Column) -> Column:
        COLUMNS[name] = fn
        return fn
    return reg


def _at(series, shift: int = 1) -> float:
    try:
        return float(mql_at(series, shift))
    except (IndexError, TypeError, ValueError):
        return float("nan")


def pip_of(ind) -> float:
    return resolve_pip(getattr(ind, "pip_size", 0.0), getattr(ind, "point", 0.0))


def _angles(ctx: Dict[str, Any], ind) -> Dict[str, float]:
    if "_ang" not in ctx:                       # once per row (IMA 5 / 14 / 30, 5-bar slopes)
        ctx["_ang"] = ma_slope_angles(ind)
    return ctx["_ang"]


@column("time")
def _time(ind, ctx):
    t = ind.time[mql_index(len(ind.time), 1)]
    return t.isoformat() if hasattr(t, "isoformat") else t


@column("symbol")
def _symbol(ind, ctx):
    return ctx.get("symbol", "")


for _name, _attr in (("o", "open"), ("h", "high"), ("l", "low"), ("c", "close"), ("v", "tick_volume"),
                     ("ima5", "ima5"), ("ima14", "ima14"), ("ima20", "ima20"), ("ima30", "ima30"), ("ima60", "ima60"),
                     ("ima120", "ima120")):
    COLUMNS[_name] = (lambda a: lambda ind, ctx: _at(getattr(ind, a, ())))(_attr)

for _name, _key in (("slopeFast", "ima5_slope"), ("slopeMedium", "ima14_slope"), ("slopeSlow", "ima30_slope"),
                    ("angleFast", "ima5_angle"), ("angleMedium", "ima14_angle"), ("angleSlow", "ima30_angle")):
    COLUMNS[_name] = (lambda k: lambda ind, ctx: _angles(ctx, ind)[k])(_key)


@column("atr_pips")
def _atr_pips(ind, ctx):
    return _at(getattr(ind, "atr", ())) / pip_of(ind)


@column("bid")
def _bid(ind, ctx):                              # last live quote at the bar close; empty offline
    q = ctx.get("quote")
    return q[0] if q and q[0] > 0 else None


@column("ask")
def _ask(ind, ctx):
    q = ctx.get("quote")
    return q[1] if q and q[1] > 0 else None


@column("pt_sig")
def _pt_sig(ind, ctx):                           # inner signal (peak_trough_sig) at this bar
    s = getattr(ctx.get("t_sig"), "peak_trough_sig", None)
    return getattr(s, "name", None)


@column("sig")
def _sig(ind, ctx):                              # the active strategy's decision
    return getattr(ctx.get("sig"), "name", None)


@column("position")
def _position(ind, ctx):                         # live position side before this bar's order
    return getattr(ctx.get("position"), "name", None)


STD: List[str] = ["time", "symbol", "o", "h", "l", "c", "v", "bid", "ask",
                  "ima5", "ima14", "ima30", "ima60", "ima120",
                  "slopeFast", "slopeMedium", "slopeSlow", "angleFast", "angleMedium", "angleSlow",
                  "atr_pips", "pt_sig", "sig", "position"]
PRESETS: Dict[str, List[str]] = {"std": STD}
