"""
capp.signals — signal primitives (SanSignals / init_sig path).

Types (DTYPE, T_SIG, SIG) live in :mod:`csys.ctypes` — not duplicated here.
Used by :mod:`capp.strategies` and :mod:`capp.ctraderapp`.
"""

from csys.ctypes import DTYPE, SIG, T_SIG

from .signals import (
    SanSignals,
    fast_slow_sig,
    fuse_sig,
    kinetic_acceleration_sig,
    kinetic_acceleration_sig_v1,
    kinetic_acceleration_sig_v2,
    peak_trough_sig_v2,
    slope_distribution_sig,
)
from .body_vote import body_vote
from .zig_zag import ZigZagReading, ZigZagSig, zig_zag_sides, zig_zag_sig, zigZagSIG
from .chaikin_sig import ChaikinSig, ChaikinSigReading, chaikinSIG
from .kinetic_v3 import KineticV3Sig, KineticV3Reading, KineticV3SignalTF, kineticV3SIG, kv3_signal_tf, kv3_slopes
from .kinetic_v4 import KineticV4Sig, KineticV4Reading, kineticV4SIG, kv4_periods, kv4_seed_bars, kv4_slopes, kv4_window
from .candle_sig import CandleSigReading, CandleSig, candleSIG
from .fall_sig import FallSig, FallSigReading, fallSIG
from .inflection_sig import InflectionSigReading, InflectionTurnSig, inflection_turn_sig, inflectionTurnSIG
from .turn_zone import TurnZoneReading, TurnZoneSig, turn_zone_sig, turnZoneSIG
from .oracle_trend import OracleTrendReading, OracleTrendSig, oracle_trend_sides, oracleTrendSIG
from .stats import (
    compute_stencil_kinematics,
    computeStencilKinematics,
    mql_at,
    slope_distribution,
    slope_val,
    slopeVal,
)

__all__ = [
    "ChaikinSig",
    "ChaikinSigReading",
    "chaikinSIG",
    "KineticV3Sig",
    "KineticV3Reading",
    "KineticV3SignalTF",
    "kv3_signal_tf",
    "kineticV3SIG",
    "kv3_slopes",
    "KineticV4Sig",
    "KineticV4Reading",
    "kineticV4SIG",
    "kv4_periods", "kv4_seed_bars",
    "kv4_slopes",
    "kv4_window",
    "CandleSigReading", "CandleSig", "candleSIG",
    "FallSig", "FallSigReading", "fallSIG",
    "InflectionSigReading",
    "InflectionTurnSig",
    "inflection_turn_sig",
    "inflectionTurnSIG",
    "TurnZoneReading",
    "TurnZoneSig",
    "turn_zone_sig",
    "turnZoneSIG",
    "ZigZagReading",
    "ZigZagSig",
    "zig_zag_sides",
    "zig_zag_sig",
    "zigZagSIG",
    "OracleTrendReading",
    "OracleTrendSig",
    "oracle_trend_sides",
    "oracleTrendSIG",
    "SanSignals",
    "T_SIG",
    "DTYPE",
    "SIG",
    "fast_slow_sig",
    "kinetic_acceleration_sig",
    "kinetic_acceleration_sig_v1",
    "kinetic_acceleration_sig_v2",
    "peak_trough_sig_v2",
    "body_vote",
    "slope_distribution_sig",
    "fuse_sig",
    "slope_distribution",
    "slope_val",
    "slopeVal",
    "compute_stencil_kinematics",
    "computeStencilKinematics",
    "mql_at",
]
