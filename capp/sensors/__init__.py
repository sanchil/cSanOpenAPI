"""capp.sensors — trade sensors for guard windows (TASKS.txt TASK 55 / 57 / 61,
V1-T73).

A sensor never opens a trade. Started at entry, it reads each closed
in-trade candle and answers HOLD / PASS / FAIL, with a value (its
probability or scale reading). Sensors consume candle probabilities from
capp.physics.candle_prob, or raw metrics (touch, ATR). GuardWindow wraps a
sensor with the window length; AnyOf / AllOf combine sensors. SENSORS
lists the built-in kinds and their compute cost.
"""

from capp.sensors.base import (EntryContext, Sensor, SensorReading, Verdict, SENSORS,
                               register_sensor)
from capp.sensors.sensors import (AllOf, AnyOf, BayesSensor, GuardWindow, LogitSensor,
                                  LOGIT_W_AUTO, LossDeepeningSensor, OracleTrendSensor,
                                  ProfitRetentionSensor, TouchSensor, ZigZagSensor,
                                  logit_w_for_tf, sensor_from_dict)

__all__ = ["AllOf", "AnyOf", "BayesSensor", "EntryContext", "GuardWindow", "LogitSensor",
           "LOGIT_W_AUTO", "LossDeepeningSensor", "OracleTrendSensor", "ProfitRetentionSensor",
           "ZigZagSensor", "logit_w_for_tf",
           "SENSORS", "Sensor", "SensorReading", "TouchSensor", "Verdict", "register_sensor",
           "sensor_from_dict"]
