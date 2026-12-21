"""AI NASDAQ TRADER v2 - unified, simulation-only MNQ research system.

Hard rule: this package contains NO live order routing. ``SIMULATION_ONLY`` is a
constant, not a setting; ``nasdaq_trader.security.assert_simulation_only`` is
called by every broker adapter and refuses any attempt to enable live trading.
"""
__version__ = "2.0.0"
SIMULATION_ONLY = True
