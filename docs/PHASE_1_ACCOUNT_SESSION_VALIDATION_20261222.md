# Phase 1 account isolation and session reporting validation

Date: 2026-12-22

## Scope

This increment validates the owner-approved requirements baseline for personal and prop-firm account environments and all-session research reporting. It does not alter strategy rules, risk limits, historical datasets, holdout data, broker connectivity or live-trading permissions.

## Implemented

- Added dedicated `tests/test_accounts.py` coverage for personal/prop run-directory separation, template blocking, explicit owner approval, fail-closed missing prop-rule metadata, HTTPS rule-source validation, immutable profile snapshots, and rejection of caller-supplied run-directory overrides.
- Hardened `AccountProfile.from_dict`: `owner_approved` must be a real JSON boolean; truthy strings such as `"false"` are rejected rather than being coerced to `True`. Rule-source and verified-field collections must be lists or tuples.
- Added `session_breakdown` in `src/nasdaq_trader/stats/metrics.py`. Trades are grouped by their entry bar's ET session. All seven configured Globex session buckets are present even when no trades occurred; entries in the maintenance/off window are surfaced separately as `OFF`.
- Added the session table to the static HTML dashboard when trade rows include the required entry-time, P&L and R-multiple fields.
- Added tests for empty-session buckets, per-session calculations, OFF-window entries and dashboard rendering.

## Validation

Focused validation command:

`python -m pytest -q tests/test_accounts.py tests/test_session_metrics.py tests/test_data.py tests/test_risk_execution.py tests/test_cli_dashboard.py`

Result: completed with exit code 0 on the recovered Windows environment.

## Important limitations

- A verified prop-firm profile still requires current official rules to be supplied and verified. No actual firm account or rule set was created or approved in this increment.
- `verified_rule_fields` is a declaration of which rule categories were checked; it is not itself a complete machine-enforceable representation of every firm's numeric and conditional rules. Prop-firm paper operation must remain blocked unless the specific rule values and conditions are captured, reviewed and enforced by the risk gate. This increment does not claim that prop-firm rule enforcement is complete.
- Session reporting is descriptive only. Existing strategy session eligibility is unchanged; no strategy is enabled in a new session.
- No qualifying free exact-contract MNQ feed is connected. Prospective data collection and forward paper validation remain blocked. No live orders, paid services or API credits were used.


## Prop-firm rule model hardening (follow-through)

- Added immutable `PropFirmRuleSet` with explicit values for daily loss and max drawdown, trailing/static behavior, max contracts/trades/loss streak/open positions, permitted instruments and sessions, news policy, consistency percentage, evaluation fee, evaluation conditions, payout conditions, official source URL and effective date.
- Verified prop profiles now require this complete structured object and require its rule version/source to match the profile metadata. Risk limits are checked against the declared firm limits; a looser configured limit is rejected.
- JSON round-trip preserves the structured values.
- **Prop-firm paper trading remains explicitly blocked.** The current deterministic risk gate does not yet enforce every captured rule end-to-end (notably consistency, session restrictions and evaluation/payout conditions). Capturing values is not the same as enforcing them. No specific firm's current rules were researched, populated or owner-approved.
- Focused account/session suite after this change: 17 passed.


## Final full-suite and preservation verification (2026-12-23)

- Full Windows test suite: **210 collected, 210 passed**, process exit code 0.
- `compileall` for `src` and `tests`: exit code 0.
- Original-file integrity: 337 manifest entries, 0 changed, 0 missing; verdict `UNCHANGED`.
- USB snapshot: `<USB_ROOT>\\JARVIS_NASDAQ_PRESERVE\\CLEAN_RECOVERY_PACKAGE\\AI_NASDAQ_TRADER\\PHASE_1_PROP_RULE_MODEL_20261223`.
- Snapshot copied 486 files; 486 source/destination SHA-256 comparisons; 0 mismatches. `SHA256_MANIFEST.csv` SHA-256: `3374F56D1E0A40C8518ECCEF2CA2C69234DD7A2C0505C756F0FC9FCB6BCCA612`.


## Additional schema hardening and final rerun (2026-12-23)

- Prop rule numeric fields must be finite; booleans are not accepted as numeric limits; trailing-drawdown must be a true boolean; integer limits must be positive integers; allowed sessions must use known ET session labels.
- Focused account/session tests: 19 passed.
- Final full suite after schema hardening: **212 collected, 212 passed**, exit code 0; compile check exit code 0; original-file integrity remains 337/337 unchanged.
- USB snapshot was refreshed after this increment; see `PHASE_1_PROP_RULE_MODEL_20261223` for the latest manifest.
