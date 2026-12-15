"""
cindicators — pure-Python TA indicators for IndData snapshots.

Design
------
* Each module takes **raw** series (list / deque / sequence) and returns a
  list of indicator values of length ``size`` (default fits IndData capacity).
* Indicators are intended to be computed **once per cycle** (on_bar / decision
  tick) via :func:`compute_indicators`, which writes into an :class:`IndData`
  snapshot. Downstream logic should read that snapshot, not re-call these
  modules multiple times within the same cycle.

Modules
-------
* :mod:`ma`      — SMA, EMA, WMA
* :mod:`atr`     — Average True Range (Wilder)
* :mod:`adx`     — ADX, DI+, DI-
* :mod:`stddev`  — rolling StdDev (prices or MA series)
* :mod:`rsi`     — RSI (Wilder) + MT4 applied prices
* :mod:`stochastic` — Stochastic %K / %D
* :mod:`obv`     — On-Balance Volume (tick volume)
* :mod:`chaikin` — A/D line, Chaikin Money Flow, Chaikin oscillator (V1-T145)
* :mod:`snapshot`— once-per-cycle fill of IndData
"""

from .adx import adx, adx_bundle, average_directional_index
from .atr import atr, average_true_range, true_ranges
from .ma import (
    ema,
    exponential_moving_average,
    ma,
    moving_average,
    simple_moving_average,
    sma,
    smma,
    smoothed_moving_average,
    weighted_moving_average,
    wma,
)
from .chaikin import (
    accumulation_distribution,
    ad_line,
    chaikin_money_flow,
    chaikin_oscillator,
    close_location_value,
    cmf,
)
from .obv import obv, on_balance_volume
from .rsi import applied_price, relative_strength_index, rsi
from .stochastic import stochastic, stochastic_oscillator
from .snapshot import (
    DEFAULT_ADX_PERIOD,
    DEFAULT_ATR_PERIOD,
    DEFAULT_STD_PERIOD,
    IMA_PERIODS,
    compute_indicators,
    compute_ma_series,
    compute_std_of_ma,
    default_size,
)
from .stddev import avg_std, rolling_std, standard_deviation, stddev, stddev_of_ma

__all__ = [
    # MA
    "sma",
    "ema",
    "smma",
    "smoothed_moving_average",
    "wma",
    "ma",
    "simple_moving_average",
    "exponential_moving_average",
    "weighted_moving_average",
    "moving_average",
    # ATR
    "atr",
    "average_true_range",
    "true_ranges",
    # ADX
    "adx",
    "adx_bundle",
    "average_directional_index",
    # StdDev
    "stddev",
    "standard_deviation",
    "rolling_std",
    "stddev_of_ma",
    "avg_std",
    # RSI / Stochastic / OBV (TASK 106)
    "rsi",
    "relative_strength_index",
    "applied_price",
    "stochastic",
    "stochastic_oscillator",
    "obv",
    "on_balance_volume",
    # Chaikin (V1-T145)
    "close_location_value",
    "ad_line",
    "accumulation_distribution",
    "chaikin_money_flow",
    "cmf",
    "chaikin_oscillator",
    # Snapshot / IndData
    "compute_indicators",
    "compute_ma_series",
    "compute_std_of_ma",
    "default_size",
    "IMA_PERIODS",
    "DEFAULT_ATR_PERIOD",
    "DEFAULT_ADX_PERIOD",
    "DEFAULT_STD_PERIOD",
]
