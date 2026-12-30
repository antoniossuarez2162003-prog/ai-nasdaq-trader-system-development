import pandas as pd
import pytest

from nasdaq_trader.risk.accounts import PropFirmRuleSet
from nasdaq_trader.risk.prop_compliance import PropFirmComplianceGate


def rules(**overrides):
    values = dict(
        rule_set_version="rules-test",
        official_source_url="https://example.com/rules",
        effective_date="2026-12-01",
        daily_loss_limit_usd=300.0,
        max_drawdown_usd=1000.0,
        trailing_drawdown=False,
        max_contracts=2,
        max_trades_per_day=6,
        max_consecutive_losses=4,
        max_open_positions=1,
        allowed_instruments=("MNQ",),
        allowed_sessions=("NY_AM", "ASIA"),
        news_policy="BLOCK_ON_BLACKOUT",
        consistency_max_day_pct=40.0,
        evaluation_fee_usd=49.0,
        evaluation_conditions="Structured evaluation conditions pending implementation.",
        payout_conditions="Structured payout conditions pending implementation.",
    )
    values.update(overrides)
    return PropFirmRuleSet(**values)


def test_entry_gate_accepts_allowed_mnq_session_and_uses_bar_open_time():
    gate = PropFirmComplianceGate(rules())
    # 15:01 UTC = 10:01 ET close; the bar opened at 10:00 ET (NY_AM).
    result = gate.check_entry("MNQ", pd.Timestamp("2026-12-22 15:01", tz="UTC"))
    assert result.allowed
    assert result.session == "NY_AM"
    assert result.reasons == ("COMPLIANT",)


def test_entry_gate_rejects_disallowed_session():
    gate = PropFirmComplianceGate(rules(allowed_sessions=("NY_AM",)))
    # 22:01 UTC = 17:01 ET close; bar open is the maintenance halt.
    result = gate.check_entry("MNQ", pd.Timestamp("2026-12-22 22:01", tz="UTC"))
    assert not result.allowed
    assert "SESSION_NOT_ALLOWED" in result.reasons
    assert result.session == "OFF"


def test_entry_gate_rejects_disallowed_instrument_and_engine_mismatch():
    gate = PropFirmComplianceGate(rules(allowed_instruments=("ES", "MNQ")))
    result = gate.check_entry("ES", pd.Timestamp("2026-12-22 15:01", tz="UTC"))
    assert not result.allowed
    assert "PAPER_ENGINE_INSTRUMENT_MISMATCH" in result.reasons


def test_entry_gate_fails_closed_on_naive_timestamp():
    result = PropFirmComplianceGate(rules()).check_entry("MNQ", pd.Timestamp("2026-12-22 15:01"))
    assert not result.allowed
    assert result.reasons == ("TIMEZONE_REQUIRED",)


def test_consistency_status_tracks_daily_realized_and_best_day():
    gate = PropFirmComplianceGate(rules())
    gate.record_closed_trade(pd.Timestamp("2026-12-22 15:30", tz="UTC"), 100.0)
    gate.record_closed_trade(pd.Timestamp("2026-12-22 16:00", tz="UTC"), 100.0)
    gate.record_closed_trade(pd.Timestamp("2026-12-23 15:30", tz="UTC"), 300.0)
    status = gate.consistency_status()
    assert status["closed_trades"] == 3
    assert status["total_net_pnl"] == 500.0
    assert status["best_day_pnl"] == 300.0
    assert status["best_day_pct"] == pytest.approx(60.0)
    assert status["status"] == "ABOVE_LIMIT"


def test_consistency_status_passes_below_limit_and_is_not_meaningful_at_nonpositive_profit():
    gate = PropFirmComplianceGate(rules())
    gate.record_closed_trade(pd.Timestamp("2026-12-22 15:30", tz="UTC"), 100.0)
    gate.record_closed_trade(pd.Timestamp("2026-12-23 15:30", tz="UTC"), 100.0)
    gate.record_closed_trade(pd.Timestamp("2026-12-24 15:30", tz="UTC"), 100.0)
    assert gate.consistency_status()["status"] == "PASS"
    loss_only = PropFirmComplianceGate(rules())
    loss_only.record_closed_trade(pd.Timestamp("2026-12-22 15:30", tz="UTC"), -50.0)
    assert loss_only.consistency_status()["status"] == "NOT_MEANINGFUL"


@pytest.mark.parametrize("timestamp,pnl", [
    (pd.Timestamp("2026-12-22 15:30"), 10.0),
    (pd.Timestamp("2026-12-22 15:30", tz="UTC"), float("inf")),
])
def test_closed_trade_accounting_rejects_invalid_values(timestamp, pnl):
    gate = PropFirmComplianceGate(rules())
    with pytest.raises(ValueError):
        gate.record_closed_trade(timestamp, pnl)
