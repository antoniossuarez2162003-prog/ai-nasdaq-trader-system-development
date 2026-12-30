"""Strategy interface.

A strategy maps 1-minute market data (and derived causal engines) to a list of
``Signal`` objects. A signal at bar time t may use only information available
at the close of bar t; this is verified for every strategy by prefix-invariance
tests (signals generated on data truncated at t are identical up to t).
Strategies NEVER size positions or place orders - that is the risk engine's job.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

import pandas as pd

from ..execution.orders import OrderIntent, OrderType


@dataclass(frozen=True)
class Signal:
    strategy: str
    version: str
    time: pd.Timestamp            # bar close at which the decision is made
    direction: int                # +1 / -1
    stop: float
    entry_type: OrderType = OrderType.MARKET
    entry_price: float | None = None
    reward_risk: float | None = 3.0
    target: float | None = None
    expiry_bars: int = 1
    reference_price: float | None = None   # close of the signal bar
    features: tuple = field(default_factory=tuple)  # ((name, value), ...)
    reason: str = ""

    def to_intent(self, rr_override: float | None = None, contracts: int | None = None) -> OrderIntent:
        rr = rr_override if rr_override is not None else self.reward_risk
        return OrderIntent(
            intent_id=f"{self.strategy}:{self.version}:{self.time.isoformat()}:{self.direction}",
            strategy=self.strategy, strategy_version=self.version, signal_time=self.time,
            direction=self.direction, entry_type=self.entry_type, stop_price=self.stop,
            entry_price=self.entry_price, target_price=self.target if rr_override is None else None,
            reward_risk=rr, expiry_bars=self.expiry_bars, contracts_requested=contracts,
            reference_price=self.reference_price, meta=self.features + (("reason", self.reason),))

    def feature_dict(self) -> dict:
        return dict(self.features)


class Strategy(ABC):
    name: str = "BASE"
    version: str = "0"
    uses_volume: bool = False
    description: str = ""

    @abstractmethod
    def generate(self, df: pd.DataFrame) -> list[Signal]:
        """Return signals in time order. ``df``: validated 1-minute OHLCV, UTC bar-close index."""

    def params(self) -> dict:
        return {k: v for k, v in vars(self).items() if not k.startswith("_")}
