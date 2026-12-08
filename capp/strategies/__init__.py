"""
capp.strategies — strategy layer over capp.signals for CTraderApp.

Migrated from cBot CStrategies / mq4 SanStrategies for the active execution path.
MarketFirewall (V1-T55) is the outer TRADE / NOTRADE shell over entries; since
V1-T57 each strategy owns one, configured by a StrategyProfile (profiles.py).
"""

from .firewall import FirewallDecision, MarketFirewall
from .profiles import (DEFAULT_PROFILE, PROFILE_ALIASES, PROFILES, STRAT_CANDLE, STRAT_GUARD, STRAT_MQ4,
                       STRATEGIES, StrategyProfile, get_profile, resolve_profile_name, strategy_number,
                       with_overrides)
from .strategies import CStrategies, ProfitTrail, trail_exit

__all__ = ["CStrategies", "DEFAULT_PROFILE", "FirewallDecision", "MarketFirewall", "PROFILES",
           "PROFILE_ALIASES", "ProfitTrail", "STRATEGIES", "STRAT_CANDLE", "STRAT_GUARD", "STRAT_MQ4",
           "StrategyProfile", "get_profile", "resolve_profile_name", "strategy_number", "trail_exit",
           "with_overrides"]
