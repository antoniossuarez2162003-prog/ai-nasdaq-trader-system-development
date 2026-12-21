"""Order, intent and fill types shared by strategies, risk and brokers."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum

import pandas as pd


class OrderType(StrEnum):
    MARKET = "MARKET"
    LIMIT = "LIMIT"
    STOP = "STOP"


class OrderStatus(StrEnum):
    WORKING = "WORKING"
    PARTIAL = "PARTIAL"
    FILLED = "FILLED"
    CANCELLED = "CANCELLED"
    REJECTED = "REJECTED"
    EXPIRED = "EXPIRED"


@dataclass(frozen=True)
class OrderIntent:
    """What a strategy WANTS. Carries no authority to trade."""
    intent_id: str
    strategy: str
    strategy_version: str
    signal_time: pd.Timestamp
    direction: int                 # +1 long, -1 short
    entry_type: OrderType          # MARKET (next bar), LIMIT or STOP
    stop_price: float
    entry_price: float | None = None
    target_price: float | None = None
    reward_risk: float | None = None   # target = fill +/- rr * (fill - stop) when target_price is None
    expiry_bars: int = 1
    contracts_requested: int | None = None
    reference_price: float | None = None  # last price at decision time (for sizing)
    meta: tuple = ()                   # (key, value) pairs; hashable for audit

    def __post_init__(self):
        if self.direction not in (1, -1):
            raise ValueError("direction must be +1 or -1")
        if self.entry_type != OrderType.MARKET and self.entry_price is None:
            raise ValueError("limit/stop entries need entry_price")
        if self.target_price is None and self.reward_risk is None:
            raise ValueError("need target_price or reward_risk")


@dataclass(frozen=True)
class AuthorizedOrder:
    """Only the RiskEngine can create a valid one (HMAC-signed, single use)."""
    intent: OrderIntent
    contracts: int
    authorization_id: str
    issued_at: pd.Timestamp
    max_risk_usd: float
    signature: str


@dataclass
class Order:
    order_id: str
    client_order_id: str
    bracket_id: str
    role: str                      # ENTRY | STOP | TARGET | FLATTEN
    side: int                      # +1 buy, -1 sell
    type: OrderType
    qty: int
    price: float | None = None     # limit price or stop trigger
    status: OrderStatus = OrderStatus.WORKING
    filled_qty: int = 0
    avg_fill_price: float = 0.0
    submitted_time: pd.Timestamp | None = None
    active_from_bar: int = 0
    expires_bar: int | None = None
    oco_group: str | None = None
    reject_reason: str = ""

    @property
    def remaining(self) -> int:
        return self.qty - self.filled_qty


@dataclass(frozen=True)
class Fill:
    order_id: str
    bracket_id: str
    role: str
    time: pd.Timestamp
    side: int
    qty: int
    price: float
    commission: float
    slippage_points: float  # signed: >0 adverse, <0 price improvement
    note: str = ""


@dataclass
class ClosedTrade:
    bracket_id: str
    strategy: str
    strategy_version: str
    authorization_id: str
    direction: int
    contracts: int
    signal_time: pd.Timestamp
    entry_time: pd.Timestamp
    entry_price: float
    stop_price: float
    target_price: float
    exit_time: pd.Timestamp
    exit_price: float
    exit_reason: str
    gross_pnl: float
    commission: float
    net_pnl: float
    risk_usd: float
    r_multiple: float
    mae_points: float
    mfe_points: float
    meta: dict = field(default_factory=dict)
