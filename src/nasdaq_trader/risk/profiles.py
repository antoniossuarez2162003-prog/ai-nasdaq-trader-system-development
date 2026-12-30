"""Account / prop-firm risk profiles.

These are TEMPLATES. Prop-firm rules change frequently; no profile here claims
to reproduce any specific firm's current rules. Load the owner's verified
rules from JSON (``RiskConfig.from_json``) before paper trading an evaluation.
"""
from __future__ import annotations

from .engine import RiskConfig

PROFILES: dict[str, RiskConfig] = {
    # Mirrors the owner's prior paper-session constraints: $100 max planned loss, 1 MNQ max.
    "PERSONAL_MICRO": RiskConfig(
        name="PERSONAL_MICRO", account_balance=10_000.0, risk_per_trade_usd=100.0, max_contracts=1,
        daily_loss_limit_usd=300.0, weekly_loss_limit_usd=600.0, max_drawdown_usd=1_000.0,
        trailing_drawdown=False, max_consecutive_losses=3, max_trades_per_day=4),
    "RESEARCH_1LOT": RiskConfig(  # used for strategy research backtests: fixed 1 contract, wide limits
        name="RESEARCH_1LOT", account_balance=10_000.0, risk_per_trade_usd=10_000.0, max_contracts=1,
        daily_loss_limit_usd=1e9, weekly_loss_limit_usd=1e9, max_drawdown_usd=1e9, trailing_drawdown=False,
        max_consecutive_losses=10**6, max_trades_per_day=10**6, max_stop_points=1e9, min_stop_ticks=1,
        max_observed_slippage_ticks=10**6, news_policy="IGNORE"),  # research measures the strategy, not operational halts
    "EVAL_50K_TEMPLATE": RiskConfig(
        name="EVAL_50K_TEMPLATE", account_balance=50_000.0, risk_per_trade_usd=250.0, max_contracts=5,
        daily_loss_limit_usd=1_000.0, weekly_loss_limit_usd=2_000.0, max_drawdown_usd=2_000.0,
        trailing_drawdown=True, max_consecutive_losses=4, max_trades_per_day=6),
    "EVAL_100K_TEMPLATE": RiskConfig(
        name="EVAL_100K_TEMPLATE", account_balance=100_000.0, risk_per_trade_usd=400.0, max_contracts=10,
        daily_loss_limit_usd=2_000.0, weekly_loss_limit_usd=3_000.0, max_drawdown_usd=3_000.0,
        trailing_drawdown=True, max_consecutive_losses=4, max_trades_per_day=6),
}

# Presets that may drive the paper engine directly (CLI paper-replay). Prop-firm evaluation templates are
# NOT among them: prop-firm paper trading stays blocked until a verified, owner-approved AccountProfile
# with every firm rule enforced end-to-end exists (see risk/accounts.py, assert_paper_ready).
PAPER_PRESETS = frozenset({"PERSONAL_MICRO", "RESEARCH_1LOT"})


def is_prop_template(risk_name: str) -> bool:
    name = (risk_name or "").upper()
    return name.startswith("EVAL_") or name.endswith("_TEMPLATE") or "PROP" in name
