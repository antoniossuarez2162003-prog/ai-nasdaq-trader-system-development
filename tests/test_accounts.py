import json

import pytest

from nasdaq_trader.risk.accounts import (
    AccountProfile,
    AccountProfileError,
    PropFirmRuleSet,
    create_paper_trader,
)
from nasdaq_trader.risk.engine import RiskConfig


def risk_config(**overrides):
    values = dict(
        name="account-test",
        account_balance=10_000,
        risk_per_trade_usd=50,
        max_contracts=1,
        daily_loss_limit_usd=150,
        weekly_loss_limit_usd=300,
        max_drawdown_usd=500,
    )
    values.update(overrides)
    return RiskConfig(**values)


def profile(**overrides):
    values = dict(
        profile_id="paper-v1",
        account_alias="research-account",
        environment="PERSONAL",
        status="VERIFIED",
        risk_config=risk_config(),
        owner_approved=True,
        verified_at_utc="2026-12-22T10:00:00Z",
    )
    values.update(overrides)
    return AccountProfile(**values)


def test_personal_and_prop_profiles_have_separate_run_directories(tmp_path):
    personal = profile()
    prop = profile(
        profile_id="prop-v1",
        account_alias="evaluation-account",
        environment="PROP_FIRM",
        status="TEMPLATE",
        owner_approved=False,
        verified_at_utc=None,
        firm="Example Firm",
        rule_set_version="rules-template",
    )
    pdir = personal.prepare_run_directory(tmp_path)
    qdir = prop.run_directory(tmp_path)
    assert pdir != qdir
    assert pdir.parts[-3] == "personal"
    assert qdir.parts[-3] == "prop_firm"
    assert json.loads((pdir / "account_profile.json").read_text())["environment"] == "PERSONAL"
    assert not qdir.exists()


def test_template_cannot_create_paper_run(tmp_path):
    template = profile(status="TEMPLATE", owner_approved=False, verified_at_utc=None)
    with pytest.raises(AccountProfileError, match="template/unapproved"):
        template.prepare_run_directory(tmp_path)


def test_verified_profile_requires_owner_approval():
    with pytest.raises(AccountProfileError, match="owner_approved"):
        profile(owner_approved=False)


def test_prop_profile_fails_closed_without_complete_rule_metadata():
    with pytest.raises(AccountProfileError, match="missing verified rule fields"):
        profile(
            environment="PROP_FIRM",
            firm="Example Firm",
            rule_set_version="rules-2026-12",
            rule_sources=("https://example.com/rules",),
            verified_rule_fields=("daily_loss_limit_usd",),
        )


def test_prop_profile_rejects_non_https_sources():
    with pytest.raises(AccountProfileError, match="HTTPS"):
        profile(
            environment="PROP_FIRM",
            firm="Example Firm",
            rule_set_version="rules-2026-12",
            rule_sources=("http://example.com/rules",),
            verified_rule_fields=tuple({
                "daily_loss_limit_usd", "max_drawdown_usd", "trailing_drawdown",
                "max_contracts", "max_trades_per_day", "max_consecutive_losses",
                "allowed_instruments", "allowed_sessions", "news_policy", "consistency_rule",
            }),
        )


def test_profile_snapshot_is_immutable_for_same_profile_id(tmp_path):
    original = profile()
    original.prepare_run_directory(tmp_path)
    changed = profile(risk_config=risk_config(risk_per_trade_usd=75))
    with pytest.raises(AccountProfileError, match="snapshot differs"):
        changed.prepare_run_directory(tmp_path)


def test_run_directory_override_is_rejected(tmp_path):
    class Strategy:
        pass

    with pytest.raises(AccountProfileError, match="cannot be overridden"):
        create_paper_trader(Strategy(), profile(), tmp_path, paper_options={"run_dir": str(tmp_path / "elsewhere")})


def test_from_dict_rejects_truthy_non_boolean_owner_approval():
    data = profile(status="TEMPLATE", owner_approved=False).to_dict()
    data["owner_approved"] = "false"
    with pytest.raises(AccountProfileError, match="boolean"):
        AccountProfile.from_dict(data)


def test_run_directory_rejects_path_traversal(tmp_path):
    with pytest.raises(AccountProfileError):
        profile(account_alias="..", profile_id="..")


def complete_prop_rules():
    return PropFirmRuleSet(
        rule_set_version="rules-2026-12",
        official_source_url="https://example.com/rules",
        effective_date="2026-12-01",
        daily_loss_limit_usd=300.0,
        max_drawdown_usd=1_000.0,
        trailing_drawdown=False,
        max_contracts=2,
        max_trades_per_day=6,
        max_consecutive_losses=4,
        max_open_positions=1,
        allowed_instruments=("MNQ",),
        allowed_sessions=("ASIA", "LONDON", "NY_PRE", "NY_AM", "NY_LUNCH", "NY_PM", "CLOSE"),
        news_policy="BLOCK_ON_BLACKOUT",
        consistency_max_day_pct=40.0,
        evaluation_fee_usd=49.0,
        evaluation_conditions="Evaluation target and drawdown conditions captured from official rules.",
        payout_conditions="Minimum days and payout eligibility captured from official rules.",
    )


def verified_prop_profile(**overrides):
    values = dict(
        profile_id="prop-rules-v1",
        account_alias="evaluation-account",
        environment="PROP_FIRM",
        status="VERIFIED",
        risk_config=risk_config(),
        owner_approved=True,
        verified_at_utc="2026-12-22T10:00:00Z",
        firm="Example Firm",
        rule_set_version="rules-2026-12",
        rule_sources=("https://example.com/rules",),
        verified_rule_fields=(
            "daily_loss_limit_usd", "max_drawdown_usd", "trailing_drawdown",
            "max_contracts", "max_trades_per_day", "max_consecutive_losses",
            "allowed_instruments", "allowed_sessions", "news_policy", "consistency_rule",
        ),
        prop_rules=complete_prop_rules(),
    )
    values.update(overrides)
    return AccountProfile(**values)


def test_verified_prop_profile_requires_structured_rule_values():
    with pytest.raises(AccountProfileError, match="structured prop_rules"):
        verified_prop_profile(prop_rules=None)


def test_prop_rule_values_round_trip_in_profile_snapshot():
    original = verified_prop_profile()
    restored = AccountProfile.from_dict(original.to_dict())
    assert restored.prop_rules == original.prop_rules
    assert restored.to_dict()["prop_rules"]["consistency_max_day_pct"] == 40.0
    assert restored.to_dict()["prop_rules"]["evaluation_fee_usd"] == 49.0


def test_prop_profile_rejects_risk_limits_looser_than_firm_rules():
    with pytest.raises(AccountProfileError, match="max_contracts"):
        verified_prop_profile(risk_config=risk_config(max_contracts=3))


def test_prop_profile_cannot_run_paper_until_all_rules_are_enforced(tmp_path):
    prop = verified_prop_profile()
    with pytest.raises(AccountProfileError, match="not yet enforced"):
        prop.prepare_run_directory(tmp_path)


def test_prop_rule_set_rejects_non_boolean_trailing_flag():
    with pytest.raises(AccountProfileError, match="trailing_drawdown must be a boolean"):
        PropFirmRuleSet(**{**complete_prop_rules().__dict__, "trailing_drawdown": "false"})


def test_prop_rule_set_rejects_unknown_session():
    with pytest.raises(AccountProfileError, match="unknown session"):
        PropFirmRuleSet(**{**complete_prop_rules().__dict__, "allowed_sessions": ("NY_AM", "OVERNIGHT_UNKNOWN")})
