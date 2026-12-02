"""
csys.ctypes — public types facade for the system layer.

Canonical definitions live in :mod:`csys.ctrader_api.ctypes`; this module
re-exports them so design.txt's ``ctypes → csys`` mapping is explicit.
"""

from csys.ctrader_api.ctypes import (  # noqa: F401
    DEFAULT_BAR_CAPACITY,
    DEFAULT_HISTORY_BARS,
    DECAY_STRATEGY,
    DTYPE,
    DataPointStats,
    PERIOD_MINUTES,
    PRICE_SCALE,
    IndData,
    MarketRegime,
    RegimeView,
    SIG,
    SymbolMeta,
    T_SIG,
    apply_symbol_meta,
    decode_trendbar,
    period_minutes,
    period_seconds,
    relative_to_price,
    symbol_meta_from_proto,
)

__all__ = [
    "PRICE_SCALE",
    "DEFAULT_BAR_CAPACITY",
    "DEFAULT_HISTORY_BARS",
    "PERIOD_MINUTES",
    "SIG",
    "DECAY_STRATEGY",
    "DTYPE",
    "DataPointStats",
    "T_SIG",
    "IndData",
    "MarketRegime",
    "RegimeView",
    "SymbolMeta",
    "relative_to_price",
    "decode_trendbar",
    "symbol_meta_from_proto",
    "apply_symbol_meta",
    "period_minutes",
    "period_seconds",
]
