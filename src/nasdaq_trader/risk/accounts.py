"""Owner-controlled personal and prop-firm account profiles.

Templates are never paper-enabled. A verified profile creates an isolated,
immutable paper-run directory. This module does not enable live trading.
"""
from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from ..data.sessions import SESSION_WINDOWS
from .engine import RiskConfig

ENVIRONMENTS = {"PERSONAL", "PROP_FIRM"}
STATUSES = {"TEMPLATE", "VERIFIED"}
REQUIRED_PROP_RULE_FIELDS = {
    "daily_loss_limit_usd",
    "max_drawdown_usd",
    "trailing_drawdown",
    "max_contracts",
    "max_trades_per_day",
    "max_consecutive_losses",
    "allowed_instruments",
    "allowed_sessions",
    "news_policy",
    "consistency_rule",
}
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


class AccountProfileError(ValueError):
    """Account profile is invalid or not authorized for paper operation."""


def _safe_id(value: str, field: str) -> str:
    if not isinstance(value, str) or not _SAFE_ID.fullmatch(value):
        raise AccountProfileError(
            f"{field} must be 1-64 safe characters: letters, digits, dot, underscore or hyphen"
        )
    return value


def _aware_utc(value: str) -> str:
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError) as exc:
        raise AccountProfileError("verified_at_utc must be a valid ISO-8601 timestamp") from exc
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise AccountProfileError("verified_at_utc must include a timezone")
    from datetime import timezone
    return stamp.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True)
class PropFirmRuleSet:
    """Explicit, source-backed prop-firm constraints; never a guessed template."""

    rule_set_version: str
    official_source_url: str
    effective_date: str
    daily_loss_limit_usd: float
    max_drawdown_usd: float
    trailing_drawdown: bool
    max_contracts: int
    max_trades_per_day: int
    max_consecutive_losses: int
    max_open_positions: int
    allowed_instruments: tuple[str, ...]
    allowed_sessions: tuple[str, ...]
    news_policy: str
    consistency_max_day_pct: float
    evaluation_fee_usd: float
    evaluation_conditions: str
    payout_conditions: str

    def __post_init__(self):
        text_fields = (self.rule_set_version, self.official_source_url, self.effective_date,
                       self.news_policy, self.evaluation_conditions, self.payout_conditions)
        if any(not isinstance(value, str) or not value.strip() for value in text_fields):
            raise AccountProfileError("prop rule text fields must be non-empty strings")
        if not self.official_source_url.startswith("https://"):
            raise AccountProfileError("prop rule set requires an official HTTPS source")
        if type(self.trailing_drawdown) is not bool:
            raise AccountProfileError("trailing_drawdown must be a boolean")
        integer_fields = (self.max_contracts, self.max_trades_per_day,
                          self.max_consecutive_losses, self.max_open_positions)
        if any(type(value) is not int or value < 1 for value in integer_fields):
            raise AccountProfileError("prop-firm integer limits must be positive integers")
        numeric_fields = (self.daily_loss_limit_usd, self.max_drawdown_usd,
                          self.consistency_max_day_pct, self.evaluation_fee_usd)
        if any(type(value) not in (int, float) or not math.isfinite(value) for value in numeric_fields):
            raise AccountProfileError("prop-firm numeric values must be finite numbers")
        if not isinstance(self.allowed_instruments, tuple) or any(not isinstance(x, str) or not x for x in self.allowed_instruments):
            raise AccountProfileError("allowed_instruments must be a tuple of non-empty strings")
        if not isinstance(self.allowed_sessions, tuple) or any(not isinstance(x, str) for x in self.allowed_sessions):
            raise AccountProfileError("allowed_sessions must be a tuple of session labels")
        if set(self.allowed_sessions) - set(SESSION_WINDOWS):
            raise AccountProfileError("allowed_sessions contains unknown session labels")
        try:
            datetime.fromisoformat(self.effective_date)
        except (TypeError, ValueError) as exc:
            raise AccountProfileError("prop rule effective_date must be ISO-8601") from exc
        if min(self.daily_loss_limit_usd, self.max_drawdown_usd, self.consistency_max_day_pct) <= 0:
            raise AccountProfileError("prop loss and consistency limits must be positive")
        if not 0 < self.consistency_max_day_pct <= 100:
            raise AccountProfileError("consistency_max_day_pct must be in (0, 100]")
        if min(self.max_contracts, self.max_trades_per_day, self.max_consecutive_losses, self.max_open_positions) < 1:
            raise AccountProfileError("prop-firm numeric limits must be positive integers")
        if not self.allowed_instruments or "MNQ" not in self.allowed_instruments:
            raise AccountProfileError("MNQ must be explicitly present in allowed_instruments")
        if not self.allowed_sessions:
            raise AccountProfileError("allowed_sessions must not be empty")
        if self.news_policy not in ("BLOCK_ON_BLACKOUT", "NO_TRADING_NEAR_NEWS", "IGNORE"):
            raise AccountProfileError("unsupported prop-firm news policy")
        if self.evaluation_fee_usd < 0 or not self.evaluation_conditions.strip() or not self.payout_conditions.strip():
            raise AccountProfileError("evaluation fee, evaluation conditions and payout conditions must be explicit")


@dataclass(frozen=True)
class AccountProfile:
    profile_id: str
    account_alias: str
    environment: str
    status: str
    risk_config: RiskConfig
    owner_approved: bool = False
    firm: str | None = None
    product: str = "MNQ"
    rule_set_version: str | None = None
    verified_at_utc: str | None = None
    rule_sources: tuple[str, ...] = ()
    verified_rule_fields: tuple[str, ...] = ()
    verification_note: str = ""
    prop_rules: PropFirmRuleSet | None = None

    def __post_init__(self):
        _safe_id(self.profile_id, "profile_id")
        _safe_id(self.account_alias, "account_alias")
        if self.environment not in ENVIRONMENTS:
            raise AccountProfileError(f"environment must be one of {sorted(ENVIRONMENTS)}")
        if self.status not in STATUSES:
            raise AccountProfileError(f"status must be one of {sorted(STATUSES)}")
        if self.product != "MNQ":
            raise AccountProfileError("this account profile implementation is currently restricted to MNQ")
        if self.environment == "PERSONAL" and (self.firm or self.prop_rules):
            raise AccountProfileError("personal account profiles cannot contain prop-firm identity or rules")
        if self.status == "TEMPLATE":
            if self.owner_approved:
                raise AccountProfileError("a TEMPLATE profile cannot be owner-approved for paper use")
            return

        if not self.owner_approved:
            raise AccountProfileError("VERIFIED profile requires explicit owner_approved=true")
        if not self.verified_at_utc:
            raise AccountProfileError("VERIFIED profile requires verified_at_utc")
        object.__setattr__(self, "verified_at_utc", _aware_utc(self.verified_at_utc))

        if self.environment == "PROP_FIRM":
            if not self.firm or not self.firm.strip():
                raise AccountProfileError("verified prop-firm profile requires a firm name")
            if not self.rule_set_version or not self.rule_set_version.strip():
                raise AccountProfileError("verified prop-firm profile requires rule_set_version")
            if not self.rule_sources:
                raise AccountProfileError("verified prop-firm profile requires official rule source URLs")
            if any(not isinstance(url, str) or not url.startswith("https://") for url in self.rule_sources):
                raise AccountProfileError("prop-firm rule_sources must be HTTPS URLs")
            missing = REQUIRED_PROP_RULE_FIELDS - set(self.verified_rule_fields)
            if missing:
                raise AccountProfileError(
                    "prop-firm profile missing verified rule fields: " + ", ".join(sorted(missing))
                )
            if not isinstance(self.prop_rules, PropFirmRuleSet):
                raise AccountProfileError("verified prop-firm profile requires a complete structured prop_rules object")
            if self.prop_rules.rule_set_version != self.rule_set_version:
                raise AccountProfileError("prop rule version does not match profile rule_set_version")
            if self.prop_rules.official_source_url not in self.rule_sources:
                raise AccountProfileError("structured prop rule source must be listed in rule_sources")
            checks = {
                "daily_loss_limit_usd": self.risk_config.daily_loss_limit_usd <= self.prop_rules.daily_loss_limit_usd,
                "max_drawdown_usd": self.risk_config.max_drawdown_usd <= self.prop_rules.max_drawdown_usd,
                "trailing_drawdown": self.risk_config.trailing_drawdown == self.prop_rules.trailing_drawdown,
                "max_contracts": self.risk_config.max_contracts <= self.prop_rules.max_contracts,
                "max_trades_per_day": self.risk_config.max_trades_per_day <= self.prop_rules.max_trades_per_day,
                "max_consecutive_losses": self.risk_config.max_consecutive_losses <= self.prop_rules.max_consecutive_losses,
                "max_open_positions": self.risk_config.max_open_positions <= self.prop_rules.max_open_positions,
                "news_policy": self.risk_config.news_policy == self.prop_rules.news_policy,
            }
            failed = [name for name, ok in checks.items() if not ok]
            if failed:
                raise AccountProfileError("risk config violates prop-firm rules: " + ", ".join(failed))

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AccountProfile:
        if not isinstance(data, dict):
            raise AccountProfileError("profile JSON root must be an object")
        allowed = {
            "profile_id", "account_alias", "environment", "status", "risk", "owner_approved",
            "firm", "product", "rule_set_version", "verified_at_utc", "rule_sources",
            "verified_rule_fields", "verification_note", "prop_rules",
        }
        unknown = set(data) - allowed
        missing = allowed.intersection({"profile_id", "account_alias", "environment", "status", "risk"}) - set(data)
        if unknown:
            raise AccountProfileError("unknown profile fields: " + ", ".join(sorted(unknown)))
        if missing:
            raise AccountProfileError("missing profile fields: " + ", ".join(sorted(missing)))
        owner_approved = data.get("owner_approved", False)
        if not isinstance(owner_approved, bool):
            raise AccountProfileError("owner_approved must be a boolean")
        for field in ("rule_sources", "verified_rule_fields"):
            if field in data and not isinstance(data[field], (list, tuple)):
                raise AccountProfileError(f"{field} must be a list or tuple")
        risk_data = data["risk"]
        if not isinstance(risk_data, dict):
            raise AccountProfileError("risk must be a RiskConfig object")
        return cls(
            profile_id=data["profile_id"],
            account_alias=data["account_alias"],
            environment=data["environment"],
            status=data["status"],
            risk_config=RiskConfig(**risk_data),
            owner_approved=owner_approved,
            firm=data.get("firm"),
            product=data.get("product", "MNQ"),
            rule_set_version=data.get("rule_set_version"),
            verified_at_utc=data.get("verified_at_utc"),
            rule_sources=tuple(data.get("rule_sources", ())),
            verified_rule_fields=tuple(data.get("verified_rule_fields", ())),
            verification_note=str(data.get("verification_note", "")),
            prop_rules=(PropFirmRuleSet(**{
                **data["prop_rules"],
                "allowed_instruments": tuple(data["prop_rules"]["allowed_instruments"]),
                "allowed_sessions": tuple(data["prop_rules"]["allowed_sessions"]),
            }) if isinstance(data.get("prop_rules"), dict) else data.get("prop_rules")),
        )

    @classmethod
    def from_json(cls, path: str | Path) -> AccountProfile:
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise AccountProfileError(f"cannot read account profile: {exc}") from exc
        return cls.from_dict(data)

    def to_dict(self) -> dict:
        return {
            "profile_id": self.profile_id,
            "account_alias": self.account_alias,
            "environment": self.environment,
            "status": self.status,
            "risk": self.risk_config.to_dict(),
            "owner_approved": self.owner_approved,
            "firm": self.firm,
            "product": self.product,
            "rule_set_version": self.rule_set_version,
            "verified_at_utc": self.verified_at_utc,
            "rule_sources": list(self.rule_sources),
            "verified_rule_fields": list(self.verified_rule_fields),
            "verification_note": self.verification_note,
            "prop_rules": ({
                **self.prop_rules.__dict__,
                "allowed_instruments": list(self.prop_rules.allowed_instruments),
                "allowed_sessions": list(self.prop_rules.allowed_sessions),
            } if self.prop_rules else None),
        }

    def assert_paper_ready(self) -> None:
        if self.status != "VERIFIED" or not self.owner_approved:
            raise AccountProfileError(
                f"profile {self.profile_id} is a template/unapproved profile; paper trading is blocked"
            )
        if self.environment == "PROP_FIRM":
            raise AccountProfileError(
                "prop-firm paper trading is blocked: consistency, allowed-session, evaluation and payout "
                "conditions are captured for review but are not yet enforced end-to-end by the deterministic risk gate"
            )

    def run_directory(self, base_dir: str | Path) -> Path:
        base = Path(base_dir).resolve()
        target = (base / self.environment.lower() / self.account_alias / self.profile_id).resolve()
        try:
            target.relative_to(base)
        except ValueError as exc:
            raise AccountProfileError("account run directory escapes configured base directory") from exc
        return target

    def prepare_run_directory(self, base_dir: str | Path) -> Path:
        """Create an isolated run directory and immutable profile snapshot."""
        self.assert_paper_ready()
        target = self.run_directory(base_dir)
        target.mkdir(parents=True, exist_ok=True)
        snapshot = target / "account_profile.json"
        payload = json.dumps(self.to_dict(), sort_keys=True, indent=2)
        if snapshot.exists():
            existing = snapshot.read_text(encoding="utf-8")
            if existing != payload:
                raise AccountProfileError(
                    "account profile snapshot differs from existing run; use a new profile_id/version"
                )
        else:
            tmp = target / "account_profile.json.tmp"
            tmp.write_text(payload, encoding="utf-8")
            tmp.replace(snapshot)
        return target


def create_paper_trader(strategy, profile: AccountProfile, base_dir: str | Path, *,
                        paper_options: dict | None = None, **kwargs):
    """Create a paper trader only from a verified owner-approved account profile.

    Run directories are segregated by environment/account alias/profile ID and
    contain an immutable JSON snapshot of the exact risk and rule metadata.
    """
    from ..live.paper import PaperConfig, PaperTrader

    profile.assert_paper_ready()
    run_dir = profile.prepare_run_directory(base_dir)
    options = dict(paper_options or {})
    if "run_dir" in options:
        raise AccountProfileError("run_dir is assigned by the account profile and cannot be overridden")
    cfg = PaperConfig(run_dir=str(run_dir), **options)
    return PaperTrader(strategy, profile.risk_config, cfg, **kwargs)
