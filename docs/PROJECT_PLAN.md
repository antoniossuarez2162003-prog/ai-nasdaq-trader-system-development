# Project plan and status

Goal (from the assignment): build a trading system that can prove whether it has an edge, control its risk and
execute reliably, in simulation only.

## Phases

| Phase | Deliverable | Status | Where |
|---|---|---|---|
| A | Inventory, hashes, baseline test run, gap analysis | DONE | `PROJECT_INVENTORY.md`, `BASELINE_AUDIT.md`, `PROJECT_GAP_ANALYSIS.md` |
| B | Unified architecture (25 components) | DONE | `ARCHITECTURE.md` |
| C | Data integrity, sessions, DST, rollover, provenance, splits | DONE | `DATA_DICTIONARY.md`, `test_data.py` |
| D | Non-repainting engines | DONE | `test_engines.py` |
| E | Independent strategies; preserved baselines; failures recorded | DONE | `STRATEGY_RULES.md`, `STRATEGY_RESULTS.md` |
| F | Setup quality score 0–100, data-derived weights | DONE (no skill found) | `research/scoring.py`, `ml_scoring.json` |
| G | Deterministic risk engine | DONE | `RISK_POLICY.md` |
| H | Realistic backtester, statistics, walk-forward, MC ≥ 10k, cost stress | DONE | `BACKTEST_REPORT.md`, `MONTE_CARLO_REPORT.md` |
| I | ML after the rule baseline; AI as an assistant | DONE (no skill found) | `ml/`, `ai/` |
| J | Broker-independent simulated execution | DONE | `execution/` |
| K | Dashboard and journal | DONE | `dashboard/`, `journal.py` |
| L | Security and reliability | DONE | `test_security.py`, `test_paper_reliability.py`, `PAPER_TRADING_REPORT.md` |
| M | Independent audit | DONE | `AUDIT_REPORT.md` |

## Research sequence that was followed

1. Pre-register hypotheses and decision rules (`PREREGISTRATION.md`, before any v2 run on real data).
2. Validate the data. Prove parity with the original code. Reproduce the frozen results.
3. Measure the impact of removing look-ahead and of realistic costs.
4. Run the DEV, VAL and exploratory suites. Screen candidates.
5. Dry-run the holdout path on VAL until it reproduces the VAL suite. This found two defects: the empty-window
   crash and the cold start.
6. Evaluate the holdout once. Record the outcome and the disclosures.
7. Check that paper mode reproduces the backtest on real data.

## Outcome

No demonstrated edge (`STRATEGY_RESULTS.md`). The system is not ready for live use (`DEPLOYMENT_READINESS.md`).

## What could be done next (each needs the owner's decision; none is started)

* Acquire new, untouched data, preferably single-contract MNQ across several regimes, and pre-register any new
  hypothesis before looking at it.
* Add ES/YM data (for SMT) and an economic calendar (for news blackouts).
* Run a forward paper period on a real-time feed, if a suitable free or authorized feed is available, and
  reconcile it against a replay.

## Phase 1 - owner-approved requirements baseline (2026-12-21)

**Documentation baseline: COMPLETE.** The owner selected both personal and prop-firm account environments, EUR 0 development spend, and all supported trading sessions. The binding requirements and acceptance record are in docs/PHASE_1_REQUIREMENTS_BASELINE_20261221.md, referenced from docs/REQUIREMENTS.md.

This completes the requirements documentation only. Account-profile isolation tests, firm-rule source verification, all-session reporting tests and forward paper trading remain validation/development work. No edge is demonstrated; simulation only; the final holdout remains locked.


## Phase O - historical data acquisition and source audit (2026-12-21)

**Local inventory and public-source screening: COMPLETE.** Report: docs/phase_o/PHASE_O_DATA_ACQUISITION_REPORT_20261221.md. No qualifying multi-year free individual-contract 1-minute MNQ source was identified under the EUR 0 rule. The standard NinjaTrader 8 install/data locations were not found on the recovered machine. Existing exact-MNQ, unverified MNQ, ratio-adjusted sample, Yahoo MNQ and NQ proxy data remain separately classified. No new dataset was promoted to strategy testing.

**Phase O remains OPEN.** A new multi-contract ingestion adapter, roll construction, statistical power analysis on longer exact-MNQ history and clean forward paper feed require a qualifying data source. No purchases, paid trials, metered API credit, live orders or strategy changes were made.


### Phase O engineering increment - individual-contract intake (2026-12-21)

Implemented `src/nasdaq_trader/data/multicontract.py` and `tests/test_multicontract.py`. The loader requires a SHA-256 manifest, source and license/access basis, explicit NinjaTrader end-of-bar UTC timestamp convention, 1-minute interval and valid MNQ contract code. It rejects NQ proxy/adjusted data, duplicate contract rows, path traversal, hash mismatch and off-tick OHLCV. It returns separate expiry datasets and does not stitch or back-adjust. A header-only manifest template is in `docs/phase_o/MNQ_CONTRACT_MANIFEST_TEMPLATE.csv`. Validation currently uses synthetic fixtures only; real-data admission remains blocked by the lack of a qualifying source.


## Additional research phases

| Phase | Deliverable | Status | Evidence / next gate |
|---|---|---|---|
| N | Preregistered MNQ edge discovery and data-quality review | COMPLETE - no defensible edge found | `phase_n/PHASE_N_REPORT.md`; all 14 hypotheses rejected across reviewed samples; final holdout remains locked. |
| O | Historical data inventory, zero-cost source audit, multi-contract intake adapter | COMPLETE WITH DATA BLOCKER | `phase_o/PHASE_O_DATA_ACQUISITION_REPORT_20261221.md`; adapter and synthetic-fixture tests exist, but no qualifying free multi-year exact-MNQ 1-minute feed was identified. |
| O-follow-through | Forward data intake folder and admission protocol | COMPLETE - awaiting source | `phase_o/FORWARD_DATA_INTAKE.md`; drop/raw/quarantine/manifests folders created; no connected verified feed. |
| P | Prospective all-session MNQ paper-data collection and forward validation | BLOCKED - data source required | Start only after a lawful no-cost exact-contract MNQ feed is available. Until then remain flat; do not fabricate or backfill observations. |

### Current operating gate (2026-12-22)

- Account scope: personal and prop-firm environments, isolated configurations.
- Development budget: EUR 0; no paid subscriptions, trials, metered APIs or cloud services.
- Session coverage: all supported sessions for research and reporting; existing strategy eligibility filters remain frozen unless a new hypothesis is preregistered.
- Instruments: MNQ primary; NQ/ES/MES context only, never silently substituted for MNQ.
- Mode: research/replay/simulation only; no live orders.
- Evidence: no demonstrated MNQ edge. A lack of a qualifying feed is a hard stop for prospective paper trades, not permission to use an unverified proxy.


### Phase 1 follow-through - account isolation and session reporting (2026-12-22)

**Implementation increment complete; prop-rule enforcement remains incomplete.** Dedicated account tests now cover separate personal/prop run directories, template and approval gates, rule-source metadata, immutable snapshots and run-directory override rejection. JSON approval parsing now rejects non-boolean values. The metrics layer and HTML dashboard now show trade-entry performance for all seven configured ET session buckets, retaining zero-trade sessions and surfacing maintenance-window entries as `OFF`. See `docs/PHASE_1_ACCOUNT_SESSION_VALIDATION_20261222.md`.

This does not establish that any specific prop firm's rules are verified or enforced: verified rule-field names are not a substitute for captured rule values and conditions. No prop-firm profile was approved. Strategy session eligibility remains frozen. Phase P remains blocked by the lack of a qualifying lawful no-cost exact-contract MNQ feed. Simulation/research only; no live orders.


### Prop-firm rule model hardening (2026-12-23)

**Structured rule capture implemented; enforcement gate remains BLOCKED.** A verified prop profile must now carry explicit numeric and textual rule values, official HTTPS source and effective date. Profile validation rejects risk settings looser than the declared firm limits. The paper-run gate still rejects all prop-firm profiles until consistency, permitted-session, evaluation and payout conditions are enforced by the deterministic risk layer. No specific firm rules were populated or assumed. Personal profiles remain isolated. See `docs/PHASE_1_ACCOUNT_SESSION_VALIDATION_20261222.md`.


**2026-12-23 validation closeout:** 210 tests collected and passed, compile check exit 0, and the 337-file original-integrity manifest remains unchanged. The full 486-file project snapshot was SHA-256 verified to the USB with zero mismatches; see the Phase 1 account/session validation report for the manifest hash.


**2026-12-23 schema-hardening rerun:** 212/212 tests passed, compile check passed and 337 original files remain unchanged. The structured prop-rule model now rejects invalid types, non-finite limits and unknown session labels. Prop-firm paper remains blocked until all compliance conditions are enforced end-to-end.

## 2026-12-26 — Prop-firm compliance gate increment
- Implemented the first fail-closed deterministic gate for MNQ instrument identity and allowed sessions, plus realized consistency reporting.
- Integrated the optional gate into the PaperTrader decision path before RiskEngine authorization.
- PROP_FIRM profile creation remains blocked: free-text evaluation/payout conditions and full consistency/news enforcement are not yet machine-verifiable.
- Next: structured evaluation/payout fields, full rule enforcement, checkpoint/replay persistence, and full validation. No real firm rules are assumed.

- Validation result for the 2026-12-26 compliance increment: 221/221 tests passed, compileall passed, 337/337 original manifest entries unchanged. Ruff unavailable; not claimed.

- Compliance increment preserved to USB at `PHASE_1_PROP_COMPLIANCE_GATE_20261226`; final snapshot verification is recorded after documentation refresh.
- Final USB snapshot verification after documentation refresh: 489 source files / 489 destination files, 0 missing, 0 extra, 0 SHA-256 mismatches (robocopy exit code 3).
