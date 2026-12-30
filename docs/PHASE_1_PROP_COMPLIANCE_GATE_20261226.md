# Prop-Firm Compliance Gate — 2026-12-26

## Scope

Implemented the first deterministic compliance layer for simulation research. The gate is independent of strategy and AI code and is called by `PaperTrader` before `RiskEngine.authorize` when a gate is explicitly supplied.

## Enforced by this increment

- MNQ-only paper-engine identity is checked; a different requested instrument is rejected.
- Allowed-instrument rules are checked.
- Entry sessions are derived from the UTC bar-close timestamp using the existing DST-aware session calendar and its documented bar-open convention.
- Naive timestamps fail closed.
- Closed-trade realized P&L is grouped by CME trading date.
- Best-day share of total net realized P&L is reported against the configured consistency percentage.
- The paper snapshot exposes the consistency report when a compliance gate is present.
- A paper-path integration test confirms a disallowed session is rejected before risk authorization.

## Deliberate limitations / safety boundary

- Consistency is reported, not used as a simplistic pre-entry block: under common consistency formulations, further profitable days can reduce the best-day share. The precise firm rule must be verified before translating it into a pass/fail evaluation condition.
- Evaluation and payout conditions remain descriptive text, not machine-enforceable numeric conditions.
- News-policy variants beyond the existing RiskEngine behavior are not yet fully enforced.
- The profile factory still blocks all PROP_FIRM paper runs. This is intentional: this increment is not a declaration that all firm rules are enforced end-to-end.
- No actual prop firm has been selected or verified; test fixtures use synthetic example rules only.
- No broker routing, live trading, paid services, or real orders were enabled.

## Files

- `src/nasdaq_trader/risk/prop_compliance.py`
- `src/nasdaq_trader/live/paper.py`
- `tests/test_prop_compliance.py`
- `tests/test_paper_reliability.py`

## Validation

- Prop compliance and account-profile tests: 23 passed.
- Full paper reliability suite: passed.
- Full project suite: 221 collected, 221 passed (exit code 0).
- Python compileall: passed (exit code 0).
- Original-file integrity: 337 manifest entries, 0 changed, 0 missing; verdict UNCHANGED.
- Ruff was not installed in the project virtual environment or PATH, so no Ruff result is claimed.

## Next required work

1. Define structured, source-backed evaluation and payout fields rather than parsing free text.
2. Enforce all required prop limits through the deterministic risk/compliance path, including any firm-specific news and consistency rules.
3. Add replay/checkpoint persistence and tests for compliance state.
4. Only then reconsider removing the PROP_FIRM paper-run block, after owner selects a firm and its current official rules are verified.
## Preservation

- Verified USB snapshot: `<USB_ROOT>\JARVIS_NASDAQ_PRESERVE\CLEAN_RECOVERY_PACKAGE\AI_NASDAQ_TRADER\PHASE_1_PROP_COMPLIANCE_GATE_20261226`
- Final snapshot verification after documentation refresh: 489 source files, 489 destination files, 0 missing, 0 extra, 0 SHA-256 mismatches; robocopy exit code 3 (successful copy/update status).
