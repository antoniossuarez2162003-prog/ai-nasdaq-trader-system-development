"""Kraken perpetual futures research engine.

Simulation only. This package reads Kraken's PUBLIC market data and simulates trading locally. It contains no
private-endpoint client, no credential handling, no request signing and no order submission. It is independent of
the MNQ project and must not import ``nasdaq_trader``.
"""
SIMULATION_ONLY = True
__version__ = "0.1.0"


class SimulationOnlyError(RuntimeError):
    """Raised if anything tries to run this package outside simulation."""


def assert_simulation_only() -> None:
    if SIMULATION_ONLY is not True:
        raise SimulationOnlyError("kraken_perps is simulation-only; live trading is not supported")
