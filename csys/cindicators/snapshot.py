"""
Once-per-cycle indicator snapshot into IndData.

Call `compute_indicators(ind)` once on_bar (or once per decision cycle).
Within that cycle, read atr / adx / ima* etc. from the IndData snapshot —
do not re-invoke the raw indicator modules repeatedly for the same bar.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Optional, Sequence

from .adx import adx
from .atr import atr
from .chaikin import DEFAULT_CMF_PERIOD, chaikin_money_flow, chaikin_oscillator
from .ma import ma
from .obv import obv
from .rsi import applied_price, rsi
from .stochastic import stochastic
from .stddev import avg_std, stddev, stddev_of_ma
from ._utils import DEFAULT_SERIES_CAPACITY, write_series

if TYPE_CHECKING:
    from csys.ctypes import IndData

# Periods matching IndData.ima* fields
IMA_PERIODS: Sequence[int] = (5, 14, 30, 60, 120, 240, 500)

# MQ4 parity (SanStrategies::RefreshPhysicsData): every iMA is MODE_SMMA;
# ATR / ADX / StdDev use noOfCandles = 21; iStdDev is MODE_EMA; iATR is a
# simple mean of TR. ADX stays Wilder (MT4's EMA-based iADX is not ported —
# ADX is diagnostic only on the live path).
DEFAULT_MA_METHOD = "smma"
DEFAULT_ATR_PERIOD = 21
DEFAULT_ATR_METHOD = "sma"
DEFAULT_ADX_PERIOD = 21
DEFAULT_STD_PERIOD = 21
DEFAULT_STD_MA_METHOD = "ema"
# TASK 106: RSI as MQ4 iRSI(noOfCandles = 21, PRICE_WEIGHTED); Stochastic MT4
# defaults 5 / 3 / 3 (SMA, low/high); OBV on close with tick volume.
DEFAULT_RSI_PERIOD = 21
DEFAULT_RSI_PRICE = "weighted"
DEFAULT_STOCH = (5, 3, 3)


def compute_indicators(
    ind: "IndData",
    *,
    size: Optional[int] = None,
    ma_method: str = DEFAULT_MA_METHOD,
    atr_period: int = DEFAULT_ATR_PERIOD,
    atr_method: str = DEFAULT_ATR_METHOD,
    adx_period: int = DEFAULT_ADX_PERIOD,
    std_period: int = DEFAULT_STD_PERIOD,
    std_ma_method: str = DEFAULT_STD_MA_METHOD,
    std_ddof: int = 0,
    rsi_period: int = DEFAULT_RSI_PERIOD,
    rsi_price: str = DEFAULT_RSI_PRICE,
    stoch: tuple = DEFAULT_STOCH,
) -> "IndData":
    """
    Recompute all indicator series on `ind` from its OHLCV snapshot.

    Parameters
    ----------
    ind :
        Populated IndData (open/high/low/close already filled).
    size :
        Output length for every indicator series. Default = number of bars
        currently in IndData (fits the container's rolling window).
    ma_method :
        'smma' (MQ4 default) | 'sma' | 'ema' | 'wma' for ima* fields.
    atr_period / adx_period / std_period :
        Lookbacks for ATR, ADX/DI, and StdDev.
    atr_method :
        'sma' (MQL4 iATR) | 'wilder'.
    std_ma_method :
        MA the StdDev deviations are measured from ('ema' = MQL4 MODE_EMA).
    std_ddof :
        0 = population std (Bollinger-style), 1 = sample std.
    rsi_period / rsi_price :
        RSI lookback and applied price (close | weighted | typical | median).
    stoch :
        Stochastic (k_period, d_period, slowing).

    Returns
    -------
    The same IndData instance (mutated in place) for chaining.
    """
    n = len(ind.close)
    if n == 0:
        return ind

    # Align to bars currently held; never exceed IndData capacity
    out_size = size if size is not None else n
    out_size = min(int(out_size), ind.capacity, n)

    opens = list(ind.open)
    highs = list(ind.high)
    lows = list(ind.low)
    closes = list(ind.close)

    # --- Moving averages on close (ima*) ---
    ima_map = {
        5: ind.ima5,
        14: ind.ima14,
        20: ind.ima20,
        30: ind.ima30,
        60: ind.ima60,
        120: ind.ima120,
        240: ind.ima240,
        500: ind.ima500,
    }
    for period, target in ima_map.items():
        write_series(
            target,
            ma(closes, period=period, size=out_size, method=ma_method),
        )

    # --- ATR ---
    write_series(
        ind.atr,
        atr(highs, lows, closes, period=atr_period, size=out_size, method=atr_method),
    )

    # --- ADX / DI+ / DI- ---
    adx_s, di_p, di_m = adx(
        highs, lows, closes, period=adx_period, size=out_size
    )
    write_series(ind.adx, adx_s)
    write_series(ind.adx_plus, di_p)
    write_series(ind.adx_minus, di_m)

    # --- StdDev on close / open ---
    std_c = stddev(closes, period=std_period, size=out_size, ddof=std_ddof, ma_method=std_ma_method)
    std_o = stddev(opens, period=std_period, size=out_size, ddof=std_ddof, ma_method=std_ma_method)
    write_series(ind.std_close, std_c)
    write_series(ind.std_open, std_o)

    # avg_std: mean of close/open stddev series
    write_series(ind.avg_std, avg_std(std_c, std_o, size=out_size))

    # --- TASK 106: RSI / Stochastic / OBV ---
    write_series(
        ind.rsi,
        rsi(applied_price(closes, highs, lows, opens, rsi_price), period=rsi_period, size=out_size),
    )
    k_s, d_s = stochastic(highs, lows, closes, *stoch, size=out_size)
    write_series(ind.stoch_k, k_s)
    write_series(ind.stoch_d, d_s)
    write_series(ind.obv, obv(closes, list(ind.tick_volume), size=out_size))

    # --- V1-T145: Chaikin Money Flow (21) / Chaikin oscillator (3 / 10, normalised by EMA10 volume) ---
    vols = list(ind.tick_volume)
    write_series(ind.cmf, chaikin_money_flow(highs, lows, closes, vols, period=DEFAULT_CMF_PERIOD, size=out_size))
    write_series(ind.chaikin_osc, chaikin_oscillator(highs, lows, closes, vols, normalize=True, size=out_size))

    return ind


def compute_ma_series(
    data,
    period: int = 14,
    size: Optional[int] = None,
    method: str = "sma",
):
    """Thin wrapper: raw series → MA series (for ad-hoc use outside IndData)."""
    return ma(data, period=period, size=size, method=method)


def compute_std_of_ma(
    data,
    ma_period: int = 14,
    std_period: int = 20,
    size: Optional[int] = None,
    *,
    ma_method: str = "sma",
    ddof: int = 0,
):
    """StdDev of a moving average of `data` (close, open, or any series)."""
    return stddev_of_ma(
        data,
        ma_period=ma_period,
        std_period=std_period,
        size=size,
        ma_method=ma_method,
        ddof=ddof,
    )


def default_size(ind: "IndData") -> int:
    """Bars currently held, capped by capacity (IndData-fittable size)."""
    return min(len(ind.close), ind.capacity or DEFAULT_SERIES_CAPACITY)
