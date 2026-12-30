"""Deterministic risk engine - independent of every strategy and AI component.

* Configuration is a frozen dataclass: nothing (including the AI assistant) can
  loosen a limit at runtime. Changing limits means constructing a new engine.
* ``authorize`` is the ONLY way to obtain an ``AuthorizedOrder``. Each one is
  HMAC-signed with a per-process secret and carries a single-use nonce; brokers
  call ``verify`` and refuse unsigned, tampered, replayed or stale orders.
* Position size is fixed-fractional from the configured risk budget and the
  stop distance, including estimated commission and slippage. Size can never
  increase after a loss (martingale prohibited) and never exceeds max_contracts.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import secrets
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path

import pandas as pd

from ..contracts import MNQ, ContractSpec
from ..data.sessions import trading_date
from ..execution.orders import AuthorizedOrder, OrderIntent


@dataclass(frozen=True)
class RiskConfig:
    name: str
    account_balance: float
    risk_per_trade_usd: float
    max_contracts: int
    daily_loss_limit_usd: float
    weekly_loss_limit_usd: float
    max_drawdown_usd: float
    trailing_drawdown: bool = False
    max_consecutive_losses: int = 3
    max_trades_per_day: int = 5
    max_open_positions: int = 1
    min_stop_ticks: int = 4
    max_stop_points: float = 60.0
    est_commission_per_side: float = 1.00     # USD per contract per side (hypothetical; verify with broker)
    est_slippage_ticks: int = 1               # per side, used for sizing
    max_observed_slippage_ticks: int = 8      # slippage protection: halt if a fill is worse than this
    news_policy: str = "BLOCK_ON_BLACKOUT"    # or IGNORE
    authorization_ttl_seconds: int = 120

    def __post_init__(self):
        if self.max_contracts < 1 or self.risk_per_trade_usd <= 0 or self.account_balance <= 0:
            raise ValueError("invalid risk config")
        if self.news_policy not in ("BLOCK_ON_BLACKOUT", "IGNORE"):
            raise ValueError("bad news_policy")

    @classmethod
    def from_json(cls, path: str | Path) -> RiskConfig:
        return cls(**json.loads(Path(path).read_text()))

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class RiskState:
    equity: float
    peak_equity: float
    day_pnl: float = 0.0
    week_pnl: float = 0.0
    consecutive_losses: int = 0
    trades_today: int = 0
    open_positions: int = 0
    current_day: object = None
    current_week: object = None
    last_contracts: int = 0
    emergency_stop: bool = False
    emergency_reason: str = ""
    halted_reasons: list = field(default_factory=list)


@dataclass(frozen=True)
class RiskDecision:
    approved: bool
    reasons: tuple[str, ...]
    contracts: int
    order: AuthorizedOrder | None
    risk_per_contract_usd: float


class RiskEngine:
    def __init__(self, config: RiskConfig, spec: ContractSpec = MNQ):
        self.config = config
        self.spec = spec
        self.state = RiskState(equity=config.account_balance, peak_equity=config.account_balance)
        self.__key = secrets.token_bytes(32)
        self._issued: dict[str, pd.Timestamp] = {}
        self._consumed: set[str] = set()

    # ------------------------------------------------------------------ signing
    def _payload(self, intent: OrderIntent, contracts: int, auth_id: str, issued: pd.Timestamp, max_risk: float) -> bytes:
        d = {"intent": intent.intent_id, "strategy": intent.strategy, "v": intent.strategy_version,
             "dir": intent.direction, "type": intent.entry_type.value, "entry": intent.entry_price,
             "stop": intent.stop_price, "target": intent.target_price, "rr": intent.reward_risk,
             "contracts": contracts, "auth": auth_id, "issued": str(issued), "max_risk": round(max_risk, 6)}
        return json.dumps(d, sort_keys=True).encode()

    def verify(self, order: AuthorizedOrder, now: pd.Timestamp, consume: bool = True) -> tuple[bool, str]:
        if not isinstance(order, AuthorizedOrder):
            return False, "NOT_AN_AUTHORIZED_ORDER"
        expected = hmac.new(self.__key, self._payload(order.intent, order.contracts, order.authorization_id,
                                                      order.issued_at, order.max_risk_usd), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, order.signature):
            return False, "BAD_SIGNATURE"
        if order.authorization_id not in self._issued:
            return False, "UNKNOWN_AUTHORIZATION"
        if order.authorization_id in self._consumed:
            return False, "AUTHORIZATION_ALREADY_USED"
        if (now - order.issued_at).total_seconds() > self.config.authorization_ttl_seconds:
            return False, "AUTHORIZATION_EXPIRED"
        if self.state.emergency_stop:
            return False, "EMERGENCY_STOP_ACTIVE"
        if consume:
            self._consumed.add(order.authorization_id)
        return True, "OK"

    # ------------------------------------------------------------- state hooks
    def _roll_periods(self, now: pd.Timestamp) -> None:
        td = trading_date(pd.DatetimeIndex([now]))[0]
        wk = pd.Timestamp(td).to_period("W-FRI")
        if self.state.current_day != td:
            self.state.current_day = td
            self.state.day_pnl = 0.0
            self.state.trades_today = 0
            self.state.consecutive_losses = 0 if self.config.max_consecutive_losses > 0 else self.state.consecutive_losses
            self.state.halted_reasons = [r for r in self.state.halted_reasons if not r.startswith("DAY:")]
        if self.state.current_week != wk:
            self.state.current_week = wk
            self.state.week_pnl = 0.0
            self.state.halted_reasons = [r for r in self.state.halted_reasons if not r.startswith("WEEK:")]

    def on_position_opened(self, contracts: int, now: pd.Timestamp) -> None:
        self._roll_periods(now)
        self.state.open_positions += 1
        self.state.trades_today += 1
        self.state.last_contracts = contracts

    def on_trade_closed(self, net_pnl: float, now: pd.Timestamp) -> None:
        self._roll_periods(now)
        s = self.state
        s.open_positions = max(0, s.open_positions - 1)
        s.equity += net_pnl
        s.day_pnl += net_pnl
        s.week_pnl += net_pnl
        s.peak_equity = max(s.peak_equity, s.equity) if self.config.trailing_drawdown else s.peak_equity
        s.consecutive_losses = s.consecutive_losses + 1 if net_pnl < 0 else 0

    def on_fill_slippage(self, slippage_ticks: float, now: pd.Timestamp) -> None:
        if slippage_ticks > self.config.max_observed_slippage_ticks:
            self.engage_emergency_stop(f"slippage {slippage_ticks:.1f} ticks exceeded limit", now)

    def engage_emergency_stop(self, reason: str, now: pd.Timestamp | None = None) -> None:
        self.state.emergency_stop = True
        self.state.emergency_reason = reason

    def reset_emergency_stop(self, operator_confirmation: str) -> None:
        if operator_confirmation != "I CONFIRM RESET":
            raise PermissionError("explicit operator confirmation required")
        self.state.emergency_stop = False
        self.state.emergency_reason = ""

    def drawdown_usd(self) -> float:
        base = self.state.peak_equity if self.config.trailing_drawdown else self.config.account_balance
        return max(0.0, base - self.state.equity)

    def allowance(self) -> dict:
        c, s = self.config, self.state
        return {
            "daily_remaining_usd": c.daily_loss_limit_usd + min(0.0, s.day_pnl),
            "weekly_remaining_usd": c.weekly_loss_limit_usd + min(0.0, s.week_pnl),
            "drawdown_remaining_usd": c.max_drawdown_usd - self.drawdown_usd(),
            "trades_remaining_today": c.max_trades_per_day - s.trades_today,
            "consecutive_losses": s.consecutive_losses,
            "emergency_stop": s.emergency_stop,
        }

    # --------------------------------------------------------------- authorize
    def risk_per_contract(self, stop_points: float) -> float:
        c = self.config
        return (stop_points * self.spec.point_value + 2 * c.est_commission_per_side
                + 2 * c.est_slippage_ticks * self.spec.tick_value)

    def authorize(self, intent: OrderIntent, now: pd.Timestamp, reference_price: float | None = None,
                  news_blackout: tuple[bool, str] = (False, ""), news_status: str = "UNKNOWN") -> RiskDecision:
        self._roll_periods(now)
        c, s = self.config, self.state
        reasons: list[str] = []
        ref = intent.entry_price if intent.entry_price is not None else (reference_price or intent.reference_price)
        if ref is None or not math.isfinite(ref):
            reasons.append("NO_REFERENCE_PRICE")
            return RiskDecision(False, tuple(reasons), 0, None, 0.0)
        stop_points = (ref - intent.stop_price) * intent.direction
        if s.emergency_stop:
            reasons.append("EMERGENCY_STOP_ACTIVE")
        if stop_points <= 0:
            reasons.append("STOP_ON_WRONG_SIDE")
        elif stop_points < c.min_stop_ticks * self.spec.tick_size:
            reasons.append("STOP_TOO_TIGHT")
        elif stop_points > c.max_stop_points:
            reasons.append("STOP_TOO_WIDE")
        if not self.spec.on_grid(intent.stop_price):
            reasons.append("STOP_OFF_TICK_GRID")
        if s.open_positions >= c.max_open_positions:
            reasons.append("MAX_OPEN_POSITIONS")
        if s.trades_today >= c.max_trades_per_day:
            reasons.append("MAX_TRADES_PER_DAY")
        if s.consecutive_losses >= c.max_consecutive_losses:
            reasons.append("MAX_CONSECUTIVE_LOSSES")
        allow = self.allowance()
        if allow["daily_remaining_usd"] <= 0:
            reasons.append("DAILY_LOSS_LIMIT")
        if allow["weekly_remaining_usd"] <= 0:
            reasons.append("WEEKLY_LOSS_LIMIT")
        if allow["drawdown_remaining_usd"] <= 0:
            reasons.append("MAX_DRAWDOWN")
        if c.news_policy == "BLOCK_ON_BLACKOUT" and news_blackout[0]:
            reasons.append("NEWS_BLACKOUT")
        rpc = self.risk_per_contract(stop_points) if stop_points > 0 else float("inf")
        budget = min(c.risk_per_trade_usd, allow["daily_remaining_usd"], allow["weekly_remaining_usd"],
                     allow["drawdown_remaining_usd"])
        contracts = int(math.floor(budget / rpc)) if rpc > 0 and math.isfinite(rpc) and budget > 0 else 0
        contracts = min(contracts, c.max_contracts)
        if intent.contracts_requested is not None:
            contracts = min(contracts, intent.contracts_requested)
        if s.consecutive_losses > 0 and s.last_contracts and contracts > s.last_contracts:
            contracts = s.last_contracts  # martingale prohibition: never size up after a loss
        if contracts < 1 and not reasons:
            reasons.append("RISK_BUDGET_TOO_SMALL_FOR_ONE_CONTRACT")
        if reasons:
            return RiskDecision(False, tuple(reasons), 0, None, rpc if math.isfinite(rpc) else 0.0)
        auth_id = uuid.uuid4().hex
        max_risk = rpc * contracts
        sig = hmac.new(self.__key, self._payload(intent, contracts, auth_id, now, max_risk), hashlib.sha256).hexdigest()
        self._issued[auth_id] = now
        order = AuthorizedOrder(intent, contracts, auth_id, now, max_risk, sig)
        return RiskDecision(True, ("APPROVED", f"news_status={news_status}"), contracts, order, rpc)
