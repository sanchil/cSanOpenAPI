"""
capp.strategies — strategy layer over capp.signals for CTraderApp.

Migrated from cBot CStrategies / mq4 SanStrategies for the active execution path.
MarketFirewall (V1-T55) is the outer TRADE / NOTRADE shell over entries; since
V1-T57 each strategy owns one, configured by a StrategyProfile (profiles.py).
"""

from .firewall import FirewallDecision, MarketFirewall
from .profiles import DEFAULT_PROFILE, PROFILES, StrategyProfile, get_profile, with_overrides
from .strategies import CStrategies, ProfitTrail, trail_exit

__all__ = ["CStrategies", "DEFAULT_PROFILE", "FirewallDecision", "MarketFirewall", "PROFILES",
           "ProfitTrail", "StrategyProfile", "get_profile", "trail_exit", "with_overrides"]
