"""DatasetBuilder + DatasetConfig (TASK 41). One builder for live and offline:
on_bar() is called once per closed bar with the IndData after
compute_indicators (and, live, the signal context). Rows are deduplicated by
(symbol, bar time) so history reseeds don't repeat bars; a time gap (weekend,
host sleep) flushes the symbol's pending rows and restarts its swing."""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Sequence

from capp.dataset.columns import COLUMNS, PRESETS, _at, pip_of
from capp.dataset.labels import LABEL_COLUMNS, SwingLabeler
from capp.dataset.writer import DatasetWriter
from capp.signals.stats import mql_index


@dataclass
class DatasetConfig:
    preset: str = "std"                    # a PRESETS name, or "off"
    out_dir: str = "logs/datasets"
    rotation: Any = "day"                  # "day" | "hour" | seconds
    swing_pips: float = 10.0               # swing rule threshold (pips) …
    swing_k_atr: Optional[float] = None    # … or k × ATR pips when set
    horizon: int = 30                      # H bars for y_ret / mfe / mae
    columns: Optional[Sequence[str]] = field(default=None)   # overrides the preset's list

    @property
    def enabled(self) -> bool:
        return self.preset != "off"


class DatasetBuilder:
    def __init__(self, cfg: DatasetConfig) -> None:
        cols = list(cfg.columns or PRESETS.get(cfg.preset) or [])
        if not cols:
            raise ValueError(f"unknown dataset preset {cfg.preset!r} (presets: {sorted(PRESETS)}, or 'off')")
        bad = [c for c in cols if c not in COLUMNS]
        if bad:
            raise ValueError(f"unknown dataset columns {bad}")
        self.cfg, self.cols = cfg, cols
        meta = {"label": {"rule": "swing", "swing_pips": cfg.swing_pips, "swing_k_atr": cfg.swing_k_atr,
                          "horizon": cfg.horizon}}
        self.writer = DatasetWriter(cfg.out_dir, cfg.preset, cols + LABEL_COLUMNS,
                                    rotation=cfg.rotation, meta=meta)
        self._lab: Dict[int, SwingLabeler] = {}
        self._last: Dict[int, datetime] = {}

    def on_bar(self, ind, symbol_id: int, symbol: str = "", **ctx: Any) -> int:
        """Build, label and (when complete) write rows; returns rows written."""
        if len(ind.close) < 2:
            return 0
        t = ind.time[mql_index(len(ind.time), 1)]
        sid = int(symbol_id)
        last = self._last.get(sid)
        if last is not None and t <= last:
            return 0                                      # reseed / duplicate bar
        lab = self._lab.setdefault(sid, SwingLabeler(self.cfg.swing_pips, self.cfg.swing_k_atr,
                                                     self.cfg.horizon))
        n = 0
        period = float(getattr(ind, "period", 60) or 60)
        if last is not None and (t - last).total_seconds() > 1.5 * period:
            n += self._write(lab.flush())                 # gap: no labels across it
        self._last[sid] = t
        ctx["symbol"] = symbol
        row: Dict[str, Any] = {c: COLUMNS[c](ind, ctx) for c in self.cols}
        row["_t"] = t
        pip = pip_of(ind)
        atr_p = _at(getattr(ind, "atr", ())) / pip
        return n + self._write(lab.push(row, _at(ind.close), _at(ind.high), _at(ind.low), pip, atr_p))

    def close(self) -> int:
        n = sum(self._write(lab.flush()) for lab in self._lab.values())
        self.writer.close()
        return n

    def _write(self, rows: List[Dict[str, Any]]) -> int:
        for r in rows:
            t = r["_t"]
            self.writer.write(r, t if t.tzinfo else t.replace(tzinfo=timezone.utc))
        return len(rows)
