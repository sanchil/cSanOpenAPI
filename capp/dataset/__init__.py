"""Dataset builder (TASK 41, V1-T65): per-bar feature rows + swing label y → rotating CSVs.

    DatasetConfig  — preset / columns, output, rotation, label parameters (preset "off" = disabled)
    DatasetBuilder — on_bar(ind, symbol_id, ...) builds a row from the column registry, labels it
                     with SwingLabeler and writes it with DatasetWriter once the label is known
    COLUMNS / PRESETS / column — the column registry (add a column with @column("name"))
Used live by CTraderApp (one call per closed bar) and offline by tools/build_dataset.py.
"""
from capp.dataset.builder import DatasetBuilder, DatasetConfig
from capp.dataset.columns import COLUMNS, PRESETS, column
from capp.dataset.labels import LABEL_COLUMNS, SwingLabeler
from capp.dataset.writer import DatasetWriter

__all__ = ["COLUMNS", "DatasetBuilder", "DatasetConfig", "DatasetWriter", "LABEL_COLUMNS",
           "PRESETS", "SwingLabeler", "column"]
