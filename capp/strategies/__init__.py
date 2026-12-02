"""
capp.strategies — strategy layer over capp.signals for CTraderApp.

Migrated from cBot CStrategies / mq4 SanStrategies for the active execution path.
MarketFirewall (V1-T55) is the outer TRADE / NOTRADE shell over entries.
"""

from .firewall import FirewallDecision, MarketFirewall
from .strategies import CStrategies, ProfitTrail, trail_exit

__all__ = ["CStrategies", "FirewallDecision", "MarketFirewall", "ProfitTrail", "trail_exit"]
