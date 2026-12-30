"""Instrument specifications and tick arithmetic (deterministic, exact).

CME Micro E-mini Nasdaq-100 (MNQ): $2.00 per index point, 0.25-point tick,
$0.50 per tick. Prices are handled as integer tick counts internally wherever
exactness matters (risk sizing, tick-grid validation).
"""
from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class ContractSpec:
    symbol: str
    point_value: float
    tick_size: float
    description: str

    @property
    def tick_value(self) -> float:
        return self.point_value * self.tick_size

    def to_ticks(self, price: float) -> int:
        """Exact tick count of a price; raises if the price is off-grid."""
        ticks = round(price / self.tick_size)
        if not math.isclose(ticks * self.tick_size, price, rel_tol=0.0, abs_tol=1e-9):
            raise ValueError(f"{price} is not on the {self.tick_size} tick grid of {self.symbol}")
        return int(ticks)

    def on_grid(self, price: float) -> bool:
        return math.isclose(round(price / self.tick_size) * self.tick_size, price, rel_tol=0.0, abs_tol=1e-9)

    def round_down(self, price: float) -> float:
        return math.floor(price / self.tick_size + 1e-9) * self.tick_size

    def round_up(self, price: float) -> float:
        return math.ceil(price / self.tick_size - 1e-9) * self.tick_size

    def round_nearest(self, price: float) -> float:
        return round(price / self.tick_size) * self.tick_size

    def round_away(self, price: float, direction: int) -> float:
        """Round a stop-like price away from the position (worse for the trader)."""
        return self.round_down(price) if direction > 0 else self.round_up(price)

    def points_to_usd(self, points: float, contracts: int = 1) -> float:
        return points * self.point_value * contracts


MNQ = ContractSpec("MNQ", point_value=2.0, tick_size=0.25, description="CME Micro E-mini Nasdaq-100")
NQ = ContractSpec("NQ", point_value=20.0, tick_size=0.25, description="CME E-mini Nasdaq-100")

SPECS = {"MNQ": MNQ, "NQ": NQ}
