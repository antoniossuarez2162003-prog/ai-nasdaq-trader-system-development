# Changelog

All changes are in `unified_trader\`. The original research is unchanged (337 of 337 files verified against the
SHA-256 manifest). Dates are UTC.

## Public-repository privacy cleanup - 2026-12-30

- Replaced the Windows user name and machine-specific paths with placeholders (`<PROJECT_ROOT>`, `<USER_HOME>`,
  `<USB_ROOT>`, `<JARVIS_ROOT>`, `<JARVIS_DEV_ROOT>`, `<USER_DOWNLOADS>`) in the audit report, the Phase O and
  Phase 1 docs, this changelog, `tools/usb_inventory.py` and the two Phase N `replication_results.json` files.
  Only the `dataset` path strings changed in the JSON files; every number is unchanged.
- Added `data.loader.portable_path()`. `tools/phase_n_runs.py`, `tools/real_data_runs.py` and `cli backtest` now
  write `<PROJECT_ROOT>/...` instead of absolute paths, so future runs cannot reintroduce them. 1 regression test.
- Git history was not rewritten; earlier commits still contain the old paths (no credentials were found).
- Tests: 234 passed, 0 failed, 0 errors, 0 skipped.

## MNQ master audit (MNQ_MASTER_AUDIT_20261228) - 2026-12-28

Report: `docs/audits/MNQ_MASTER_AUDIT_20261228.md`.

### Fixed
- **C-1** `PaperTrader.recover()` no longer reports a truncated bar log or a tampered checkpoint as consistent. It
  verifies the replayed state at the checkpoint's bar (`checkpoint_verified`, `mismatched_fields`) and halts
  fail-closed with a journaled `RECOVERY_INCONSISTENT:<reason>` kill. 5 regression tests.
- **C-2** Prop-firm templates (`EVAL_*`, `*_TEMPLATE`, `*PROP*`) can no longer drive the paper engine; the CLI
  `paper-replay --profile` accepts only `PERSONAL_MICRO` and `RESEARCH_1LOT`. 3 regression tests.

### Added
- `tools/usb_inventory.py`, `tools/mnq_data_audit.py` (read-only audits), `tools/yahoo_forward_capture.py`
  (free exact-contract forward capture into `data/forward_mnq/`, admitted as UNVERIFIED_MNQ; 3 offline tests).
- MNQH27 forward data 2026-12-22 -> 2026-12-28 (4,564 bars, UNVERIFIED_MNQ).

### Results
- Full suite 233 passed, 0 failed, 0 errors, 0 skipped. compileall clean. Originals 337 UNCHANGED.
- No strategy, holdout, baseline or original dataset changed. No live trading authorization.

## Phase N — quantitative edge discovery — 2026-12-21

### Result
* **No defensible MNQ edge was found.** 14 pre-registered hypotheses and 2 benchmarks were tested on two genuine
  MNQ samples (2025 MNQU25 and 2026 MNQZ26). No hypothesis passed in both samples. H02 (intraday momentum)
  passed in 2025 only: Holm-adjusted p 0.50, and it lost in 2026. See `docs/phase_n/PHASE_N_REPORT.md` and
  `PHASE_N_RESULTS.md`.
* The final holdout stayed locked: it was not reused for optimization or selection.

### Added
* `2b4f216` Pre-registration, before any real-data evaluation:
  * `docs/phase_n/HYPOTHESIS_REGISTRY.md`;
  * the event-study pipeline (`research/eventstudy.py`), hypothesis detectors (`research/hypotheses.py`) and
    bracket simulator (`research/bracket.py`);
  * the quarantine guard for the holdout window (`data/registry.guard`, `DATA_INTEGRITY` exemption logged);
  * `tools/phase_n_runs.py`;
  * 26 tests: `test_phase_n.py` and `test_quarantine.py`.
* Phase N documents:
  * `DATA05_ROLL_INVESTIGATION.md`: DATA-05 confirmed across sources;
  * `DATA_INTEGRITY_PHASE_N.md`;
  * `FAILURE_ANALYSIS.md`;
  * `ICT_MTF_WEAKNESSES.md`;
  * `PHASE_N_RESULTS.md`;
  * `PHASE_N_REPORT.md`.
* Results: `reports/phase_n/*.json`, plus daily regime tables.
* Independent review (`PHASE_N_REPORT.md` §4), 9 findings, each resolved:
  * `data/cleaning.py` and `tests/test_cleaning.py`: removal of prints made while Globex is closed. Weekend
    prints in MNQU25 had created phantom trading dates that wiped out the previous-day features of nine 2025
    Mondays (review R1).
  * `tools/phase_n_sensitivity.py`: reruns the unchanged registered pipeline without those bars. Output in
    `reports/phase_n/sensitivity_closed_bars/`. 2026 is identical and no verdict changes.
  * Documents corrected: the power statement, the guard wording, the order of work, and seven misquotes.
* Windows verification after the review fixes: 184 tests passed, 0 failed (JUnit `work/pn4_junit.xml`);
  originals 337/337 UNCHANGED; registered code hashes equal to `2b4f216`.

### Changed
* AUDIT_REPORT DATA-05 is now **CONFIRMED**: unadjusted Z26→H27 switch at 2026-12-14 23:01 UTC, spread
  +272.6 pt. The v2.0 holdout verdict is unchanged.

## 2.0.0 — 2026-12-21

### Holdout and results
* The pre-registered holdout was evaluated once (lock 2026-12-21 03:55:12 UTC). EMA_V5B, EMA_V5C and ICT_MTF all
  lost money, and none was accepted. Conclusion: **no demonstrated edge** (`PREREGISTRATION.md` §8).
* Post-holdout disclosures: a probable unadjusted roll in the NQ proxy, the seam gap, and a single regime.
  Descriptive Monte Carlo of the holdout trades.
* Real-data paper parity on VAL: paper equals the backtest trade for trade (V5B 38, V5C 12, ICT 9 closed). Disclosure:
  ICT's VAL +$1,645 includes a +$1,458 END_OF_DATA mark (audit RES-06).
* Reports added: STRATEGY_RESULTS, BACKTEST_REPORT, MONTE_CARLO_REPORT, PAPER_TRADING_REPORT, AUDIT_REPORT,
  DEPLOYMENT_READINESS, REQUIREMENTS, PROJECT_PLAN and README.
* Final verification on the research machine: 156 tests passed (pandas 3.1.2, Pandas4 warnings treated as errors),
  and 337 of 337 original files are unchanged.

### Fixed (found by running the system; each fix came with a test written first)
* `e1dc27e` Pandas 4 deprecations: `day_of_week`, explicit UTC comparison. The suite passes with
  `-W error::pandas.errors.Pandas4Warning`.
* `ce6330d` The paper trader decided only every 5 minutes and kept a 12-day buffer. It now decides on every bar,
  keeps the full history by default, and uses `trade_from` for warm-up. A NumPy buffer replaces the quadratic
  frame rebuild.
* `7e31605` The holdout would have started cold (EMA200 not formed). It now gets 21 days of in-sample warm-up
  (amendment A3).
* `4bdaa64` A backtest over an empty window raised `IndexError`. The holdout frame is now built before the lock
  is written.
* `f7e477b` NQ proxy 1-decimal rounding is repaired with a reversible snap (amendment A1). BOM-safe import check;
  manifest column fix.
* `270b047` Fill slippage is signed, so price improvement no longer trips the slippage halt.
* `88d92fa` The data writer truncated prices to 6 significant digits.

### Added
* `ce6330d` `paper-parity` real-data stage; post-holdout scripts in `tools/post_holdout/`; DATA_DICTIONARY and
  TEST_PLAN.
* `2e5077f` Phase A documents (inventory, baseline audit). Explanation of the one-trade V5 difference. Holdout
  dry-run path.
* `dfafb91` Signal-funnel diagnostics; RISK_POLICY and ARCHITECTURE.
* `37197a7` Runner that executes the original project's own test suites on screened copies.
* `faf5a1f` Real-data orchestration: validation, legacy parity, frozen reproduction, look-ahead and cost impact,
  DEV/VAL/exploratory suites, screening, ML, one-shot holdout, integrity.
* `f5d40f8` Pre-registration of 16 hypotheses, screening rule and holdout acceptance rule, made before any v2 run
  on real data.
* `88d92fa` Paper trader (event-sourced recovery, feed hygiene, stale feed, kill switch, reconciliation); security
  tests; journal redaction; HTML dashboard; CLI.
* `76e56d0` Statistics (metrics, bootstrap CIs, Holm/BH, PSR/DSR), 10,000-run Monte Carlo, cost stress,
  walk-forward, setup score, model comparison, advisory AI assistant.
* `aaf0205` Frozen baseline ports (EMA V5/V5B/V5C, ICT MTF) with legacy parity. A 12-strategy research library with
  prefix-invariance tests.
* `f8d110e` Risk engine with HMAC-signed authorizations, simulated broker, event-driven backtester, hash-chained
  journal, and a legacy execution parity test.
* `4ef215f`, `2a35de1` Data layer (strict loader, validation, ET sessions, session-anchored timeframes, rollover)
  and quantitative engines with causal, prefix-invariant tests.


## Phase 1 requirements baseline - 2026-12-21

* Recorded owner decisions: personal + prop-firm account environments; EUR 0 development budget; all supported sessions; MNQ primary with NQ/ES/MES as references; simulation/paper only.
* Added `docs/PHASE_1_REQUIREMENTS_BASELINE_20261221.md` with account isolation, prop-rule verification, all-session coverage, zero-cost sourcing, data integrity, risk, acceptance criteria and change control.
* Appended the approved scope reference to `docs/REQUIREMENTS.md`.
* Documentation only: no strategy code, frozen results, datasets, holdout files or risk limits were changed. USB backup and SHA-256 verification recorded separately.

### Backup and verification record
* USB snapshot: <USB_ROOT>\JARVIS_NASDAQ_PRESERVE\CLEAN_RECOVERY_PACKAGE\AI_NASDAQ_TRADER\PHASE_1_REQUIREMENTS_BASELINE_20261221.
* The documentation snapshot was re-copied after the final baseline status update. The SHA-256 manifest compares every backed-up source file with its USB copy; final counts and manifest digest are recorded in the verification output for this milestone.


## Phase O - data acquisition audit (2026-12-21)

* Added docs/phase_o/PHASE_O_DATA_ACQUISITION_REPORT_20261221.md with local dataset inventory, SHA-256 fingerprints, NinjaTrader standard-path investigation, free-source comparison, format requirements and remaining blockers.
* No qualifying multi-year free individual-contract 1-minute MNQ dataset was identified. Existing one-week MarketParquet sample is continuous ratio-adjusted and parser-only; Yahoo MNQ remains rejected; NQ proxy remains segregated.
* No strategy code, raw datasets, frozen results, holdout files or risk controls changed. No purchase, paid trial, metered API usage or live order was initiated.
* Phase O is open; further importer/roll work is deferred until a suitable source exists.


### Phase O preservation record
* USB snapshot: <USB_ROOT>\JARVIS_NASDAQ_PRESERVE\CLEAN_RECOVERY_PACKAGE\AI_NASDAQ_TRADER\PHASE_O_DATA_AUDIT_20261221.
* The initial 29-file documentation snapshot was SHA-256 verified with zero mismatches. It was later expanded to include the importer, tests and integrity report; see the final snapshot record below.


### Phase O verification results
* Full Windows pytest run completed: 184 tests, exit code 0, runtime 440.47 seconds.
* Original-file integrity stage completed: 337 manifest entries, 0 changed, 0 missing; verdict UNCHANGED.


### Phase O engineering increment - MNQ manifest importer
* Added `src/nasdaq_trader/data/multicontract.py`: fail-closed individual-expiry importer with SHA-256, source/license, timestamp convention, interval, contract-code and MNQ validation gates.
* Added `tests/test_multicontract.py` and `docs/phase_o/MNQ_CONTRACT_MANIFEST_TEMPLATE.csv`; tests use synthetic fixtures only.
* Importer rejects proxy/adjusted/synthetic kinds, path escape, duplicate contract entries, hash mismatch and off-grid data. It preserves per-contract files and never auto-stitches or adjusts them.
* No live or research dataset was imported; no strategy, raw data or holdout changed.


### Phase O final importer verification
* Focused multi-contract importer tests: 9 passed.
* Full Windows suite: 193 tests completed, exit code 0, runtime 452.86 seconds.
* Python compile check passed. Ruff was not installed, so lint was not run.
* Original integrity re-run: 337/337 original files unchanged; 0 missing.


### Final Phase O USB snapshot
* Final snapshot includes docs, README, CHANGELOG, the manifest importer, its tests and original-integrity report.
* 33 files verified against source SHA-256 values; zero mismatches. The final SHA256_MANIFEST.csv is stored in the USB snapshot directory.


## Phase O follow-through — forward MNQ intake readiness (2026-12-22)

* Created `docs/phase_o/FORWARD_DATA_INTAKE.md` and the forward MNQ drop/raw/quarantine/manifests folder structure.
* The intake contract requires exact individual MNQ 1-minute Last bars, lawful no-cost access, UTC end-of-bar timestamps, SHA-256 provenance and fail-closed validation via `data/multicontract.py`.
* No qualifying feed is currently connected; the project remains flat. No strategy, dataset, holdout or risk setting was changed.


* Updated `docs/PROJECT_PLAN.md` with Phase N, Phase O, the forward-intake follow-through and the Phase P data-source gate. Phase P is explicitly blocked until a lawful, no-cost, exact-contract MNQ feed exists.


## Phase 1 account and session validation increment (2026-12-22)

* Added dedicated account-profile isolation and fail-closed tests; hardened JSON owner-approval parsing so non-boolean values cannot be coerced into approval.
* Added all-session performance breakdown by trade-entry session, including zero-trade sessions and explicit OFF-window rows, and integrated it into the HTML dashboard.
* Added `docs/PHASE_1_ACCOUNT_SESSION_VALIDATION_20261222.md` with validation scope and limitations.
* No strategy, risk thresholds, datasets, holdout files, broker connections or live-trading permissions were changed. Prop-firm rule-value enforcement and a qualifying exact-MNQ data feed remain blockers.


## Prop-firm rule model hardening (2026-12-23)

* Added an immutable structured prop-firm rule set with explicit loss/drawdown, trailing behavior, position/trade limits, permitted instruments/sessions, news, consistency, evaluation fee/conditions, payout conditions, source and effective date.
* Verified prop profiles now require complete structured rule values and check their risk configuration against those limits. No firm-specific rules were fabricated or approved.
* Prop-firm paper operation remains fail-closed because consistency, session, evaluation and payout controls are not yet enforced end-to-end. Personal paper profiles remain separate. Research/simulation only.


## Full validation and USB preservation (2026-12-23)

* Full Windows suite: 210/210 passed; Python compile check passed; original-file integrity 337/337 unchanged.
* USB snapshot `PHASE_1_PROP_RULE_MODEL_20261223`: 486 files SHA-256 verified with zero mismatches. Manifest SHA-256 `3374F56D1E0A40C8518ECCEF2CA2C69234DD7A2C0505C756F0FC9FCB6BCCA612`.


* Follow-up hardening: prop rule schema now rejects non-finite numeric values, bool-as-number coercion, non-boolean trailing flags, non-positive integer limits and unknown session labels. Final suite after this change: 212/212 passed; compile and original-integrity checks passed.

## 2026-12-26 — Prop-firm compliance gate increment
- Added deterministic MNQ instrument and DST-aware allowed-session checks ahead of paper RiskEngine authorization.
- Added CME trading-date realized-P&L accounting and best-day consistency reporting to paper snapshots.
- Added unit and paper-path integration tests. Prop-firm paper remains blocked until evaluation, payout, consistency and all other applicable rules are enforced end-to-end.
- No firm-specific rules, broker routing, live orders, paid services or market-data purchases were introduced.

- Final validation: 221/221 tests passed; compileall passed; all 337 original manifest files remain unchanged. Ruff was unavailable in the environment.

- USB preservation snapshot created at `PHASE_1_PROP_COMPLIANCE_GATE_20261226`; 489 project files were SHA-256 compared with no missing files or mismatches before the final documentation refresh.
