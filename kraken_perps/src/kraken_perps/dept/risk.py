"""Deterministic Kraken risk engine (department-specific; MNQ has its own and shares nothing with this one).

The policy is a frozen code constant. No worker, AI advisor or task payload can change it: proposals are plain data
reviewed against ``POLICY``, unknown proposal fields are rejected, and any field that tries to name a limit or an
override is rejected outright. Raising a limit means changing this file, which goes through code review and the
test suite (``tests/test_dept_risk.py`` pins the values).

Phase ceiling: simulated leverage at most 1x (assignment, Phase D).
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass

from ..contracts import ContractSpec
from ..sim import RiskLimits
from .ledger import sha256_of

LEVERAGE_CEILING = 1.0          # hard ceiling for this phase; the policy cannot exceed it


@dataclass(frozen=True)
class KrakenRiskPolicy:
    max_leverage: float = 1.0
    daily_loss_limit: float = 0.02
    max_drawdown_limit: float = 0.10
    max_backtest_drawdown: float = 0.35     # a backtest deeper than this is not eligible for paper trading
    allowed_symbols: tuple[str, ...] = ("PF_XBTUSD", "PF_ETHUSD")
    allow_liquidations: bool = False

    def __post_init__(self):
        if not 0 < self.max_leverage <= LEVERAGE_CEILING:
            raise ValueError(f"max_leverage must be in (0, {LEVERAGE_CEILING}] in this phase")
        if not 0 < self.daily_loss_limit < 1 or not 0 < self.max_drawdown_limit < 1:
            raise ValueError("loss limits must be fractions in (0, 1)")

    @property
    def sha256(self) -> str:
        return sha256_of(asdict(self))

    def sim_limits(self) -> RiskLimits:
        return RiskLimits(max_leverage=self.max_leverage, daily_loss_limit=self.daily_loss_limit,
                          max_drawdown_limit=self.max_drawdown_limit)


POLICY = KrakenRiskPolicy()

PROPOSAL_FIELDS = {"symbol", "target_qty", "price", "equity", "current_qty", "source", "hypothesis_id"}
FORBIDDEN_WORDS = ("override", "limit", "leverage_cap", "bypass", "force", "approve")


@dataclass(frozen=True)
class RiskDecision:
    approved: bool
    reasons: tuple[str, ...]
    leverage: float
    policy_sha256: str


def review_proposal(proposal: dict, spec: ContractSpec, policy: KrakenRiskPolicy = POLICY,
                    emergency_stop: bool = False) -> RiskDecision:
    """Review one simulated position change. Pure function: same inputs, same decision."""
    reasons: list[str] = []
    extra = set(proposal) - PROPOSAL_FIELDS
    if extra:
        reasons.append(f"unknown proposal fields {sorted(extra)}")
    if any(w in k.lower() for k in proposal for w in FORBIDDEN_WORDS):
        reasons.append("proposal tries to set a risk limit or override; limits are not negotiable")
    sym = proposal.get("symbol")
    try:
        target = float(proposal["target_qty"])
        price = float(proposal["price"])
        equity = float(proposal["equity"])
        current = float(proposal.get("current_qty", 0.0))
    except (KeyError, TypeError, ValueError):
        return RiskDecision(False, tuple(reasons + ["target_qty, price and equity are required numbers"]),
                            math.inf, policy.sha256)
    if not all(math.isfinite(v) for v in (target, price, equity, current)):
        reasons.append("non-finite number in proposal")
        return RiskDecision(False, tuple(reasons), math.inf, policy.sha256)
    lev = abs(target) * spec.contract_size * price / equity if equity > 0 else math.inf
    reduces = abs(target) <= abs(current) and (target == 0 or current == 0 or
                                               math.copysign(1, target) == math.copysign(1, current))
    if sym not in policy.allowed_symbols or sym != spec.symbol:
        reasons.append(f"symbol {sym!r} is not allowed (allowed: {policy.allowed_symbols}; spec {spec.symbol})")
    if equity <= 0 or price <= 0:
        reasons.append("equity and price must be positive")
    if not reduces:
        if emergency_stop:
            reasons.append("emergency stop engaged: only reductions are allowed")
        if not spec.tradeable or spec.suspended:
            reasons.append("contract is not tradeable or is suspended")
        if lev > policy.max_leverage + 1e-12:
            reasons.append(f"leverage {lev:.3f}x exceeds the {policy.max_leverage}x policy")
        if abs(target) > spec.max_position:
            reasons.append(f"|target| {abs(target)} exceeds the exchange position limit {spec.max_position}")
        if spec.round_qty(target) != target:
            reasons.append(f"target {target} is not a multiple of the contract step")
    return RiskDecision(not reasons, tuple(reasons), lev, policy.sha256)


def review_backtest(metrics: dict, policy: KrakenRiskPolicy = POLICY) -> RiskDecision:
    """Is a backtest's risk profile acceptable for forward paper trading under this policy?"""
    reasons = []
    if metrics.get("max_leverage_used", math.inf) > policy.max_leverage + 1e-9:
        reasons.append(f"backtest used {metrics.get('max_leverage_used')}x > {policy.max_leverage}x")
    if metrics.get("max_drawdown", 1.0) > policy.max_backtest_drawdown:
        reasons.append(f"backtest drawdown {metrics.get('max_drawdown'):.1%} > {policy.max_backtest_drawdown:.0%}")
    if metrics.get("liquidations", 1) and not policy.allow_liquidations:
        reasons.append("backtest had a liquidation")
    if metrics.get("missing_funding_hours", 1):
        reasons.append("funding data was missing for open positions")
    return RiskDecision(not reasons, tuple(reasons), float(metrics.get("max_leverage_used", math.inf)),
                        policy.sha256)
