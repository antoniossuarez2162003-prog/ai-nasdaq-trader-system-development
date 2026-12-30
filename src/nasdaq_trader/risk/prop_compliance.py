"""Deterministic, simulation-side checks for source-verified prop-firm constraints.

This gate is deliberately separate from strategy and AI code. It enforces only
machine-readable entry constraints and reports the consistency metric; it does
not infer evaluation or payout rules from free text. Prop profiles remain blocked
until every required condition is enforced end-to-end.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

import pandas as pd

from ..data.sessions import session_labels, trading_date

if TYPE_CHECKING:
    from .accounts import PropFirmRuleSet


@dataclass(frozen=True)
class ComplianceDecision:
    allowed: bool
    reasons: tuple[str, ...]
    session: str


@dataclass
class PropFirmComplianceGate:
    """Fail-closed instrument/session gate plus realized consistency accounting."""

    rules: "PropFirmRuleSet"
    instrument: str = "MNQ"
    daily_realized: dict[str, float] = field(default_factory=dict)
    closed_trades: int = 0

    def check_entry(self, instrument: str, timestamp) -> ComplianceDecision:
        stamp = pd.Timestamp(timestamp)
        if stamp.tzinfo is None:
            return ComplianceDecision(False, ("TIMEZONE_REQUIRED",), "UNKNOWN")
        stamp = stamp.tz_convert("UTC")
        session = str(session_labels(pd.DatetimeIndex([stamp]))[0])
        reasons: list[str] = []
        if instrument not in self.rules.allowed_instruments:
            reasons.append("INSTRUMENT_NOT_ALLOWED")
        if session not in self.rules.allowed_sessions:
            reasons.append("SESSION_NOT_ALLOWED")
        if self.instrument != "MNQ" or instrument != self.instrument:
            reasons.append("PAPER_ENGINE_INSTRUMENT_MISMATCH")
        return ComplianceDecision(not reasons, tuple(reasons) or ("COMPLIANT",), session)

    def record_closed_trade(self, timestamp, net_pnl: float) -> None:
        stamp = pd.Timestamp(timestamp)
        if stamp.tzinfo is None:
            raise ValueError("closed-trade timestamp must be timezone-aware")
        if not isinstance(net_pnl, (int, float)) or isinstance(net_pnl, bool) or not pd.notna(net_pnl):
            raise ValueError("net_pnl must be a finite number")
        if not math.isfinite(float(net_pnl)):
            raise ValueError("net_pnl must be a finite number")
        day = str(trading_date(pd.DatetimeIndex([stamp.tz_convert("UTC")]))[0])
        self.daily_realized[day] = self.daily_realized.get(day, 0.0) + float(net_pnl)
        self.closed_trades += 1

    def consistency_status(self) -> dict:
        total_net = sum(self.daily_realized.values())
        best_day = max((pnl for pnl in self.daily_realized.values()), default=0.0)
        ratio = (100.0 * best_day / total_net) if total_net > 0 and best_day > 0 else None
        limit = float(self.rules.consistency_max_day_pct)
        status = "NOT_MEANINGFUL" if ratio is None else ("PASS" if ratio <= limit else "ABOVE_LIMIT")
        return {
            "status": status,
            "best_day_pct": ratio,
            "limit_pct": limit,
            "total_net_pnl": round(total_net, 2),
            "best_day_pnl": round(best_day, 2),
            "closed_trades": self.closed_trades,
            "daily_realized": dict(sorted(self.daily_realized.items())),
        }
