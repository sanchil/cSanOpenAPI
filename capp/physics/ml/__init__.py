"""
ml layer of capp.physics (2026-12-23): trained / fitted models that sit on the bar data and on other metrics.
L2 like the rest of physics (pure inputs → numbers, no I/O, no orders); a model may hold fitted state.

  boosted         BoostedMetric (TASK 136 / V1-T164): boosted trees, P(up / sideways / down) over H bars
                  from pruned indicator families (moved from capp/physics/boosted.py; the old path is a shim)
  exit_ensemble   ExitEnsemble (V1-T194): eight weak profit-gated exit layers combined by vote / weights /
                  logistic into one EXIT / HOLD reading
  candle_transformer  CandleTransformer (TASK 160 / V1-T197): candles as tokens for a small transformer encoder;
                  context vector + heads (next candle class, zz4 turn next 5 / last 3); torch imported lazily

Metrics with frozen fitted coefficients (breath, inflection, trend_health persistence) stay in capp.physics.
"""

from capp.physics.ml.boosted import BoostedMetric, BoostedReading
from capp.physics.ml.candle_transformer import TOKEN_FEATURES, CandleTransformer, candle_tokens
from capp.physics.ml.exit_ensemble import (DEFAULT_VARIANTS, LAYERS, BarReadings, ExitEnsemble, ExitEnsembleReading,
                                           TradeRows, bar_readings, layer_fires, trade_rows)

__all__ = ["BoostedMetric", "BoostedReading", "ExitEnsemble", "ExitEnsembleReading", "BarReadings", "TradeRows",
           "bar_readings", "layer_fires", "trade_rows", "LAYERS", "DEFAULT_VARIANTS",
           "CandleTransformer", "candle_tokens", "TOKEN_FEATURES"]
