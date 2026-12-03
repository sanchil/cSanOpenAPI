"""DatasetWriter (TASK 41): CSV append with rotation by the row's BAR time
(so an offline build of many days lands in one file per day), a new
<name>_<n>.csv when the columns change, and a <file>.meta.json sidecar with
the columns and label parameters. NaN / None → empty cell."""
from __future__ import annotations

import csv
import json
import math
import os
from datetime import datetime
from typing import Any, Dict, List, Optional

from capp.tradelog.agent import period_label, period_start


class DatasetWriter:
    def __init__(self, out_dir: str, prefix: str, columns: List[str], *,
                 rotation="day", meta: Optional[Dict[str, Any]] = None) -> None:
        self.out_dir, self.prefix, self.columns = out_dir, prefix, list(columns)
        self.rotation, self.meta = rotation, meta or {}
        self._key: Optional[datetime] = None
        self._fh = None
        self._w: Optional[csv.writer] = None
        self.path: Optional[str] = None
        self.rows = 0

    def write(self, row: Dict[str, Any], when: datetime) -> None:
        key = period_start(when, self.rotation)
        if key != self._key:
            self._open(key)
        self._w.writerow([_cell(row.get(c)) for c in self.columns])
        self._fh.flush()
        self.rows += 1

    def _open(self, key: datetime) -> None:
        self.close()
        os.makedirs(self.out_dir, exist_ok=True)
        base = os.path.join(self.out_dir, f"{self.prefix}_{period_label(key, self.rotation)}")
        self.path, n = f"{base}.csv", 1
        while os.path.exists(self.path) and os.path.getsize(self.path) > 0:
            with open(self.path, newline="", encoding="utf-8") as fh:
                if next(csv.reader(fh), []) == self.columns:
                    break
            n += 1
            self.path = f"{base}_{n}.csv"
        new = not os.path.exists(self.path) or os.path.getsize(self.path) == 0
        self._fh = open(self.path, "a", newline="", encoding="utf-8")
        self._w = csv.writer(self._fh)
        if new:
            self._w.writerow(self.columns)
            with open(self.path + ".meta.json", "w", encoding="utf-8") as fh:
                json.dump({"columns": self.columns, **self.meta}, fh, indent=1)
        self._key = key

    def close(self) -> None:
        if self._fh is not None:
            self._fh.close()
        self._fh, self._w, self._key = None, None, None


def _cell(v: Any) -> Any:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return ""
    return round(v, 6) if isinstance(v, float) else v
