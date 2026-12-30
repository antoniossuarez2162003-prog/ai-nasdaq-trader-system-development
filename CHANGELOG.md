# Changelog

All changes are in `unified_trader\`. The original research is unchanged (337 of 337 files verified against the
SHA-256 manifest). Dates are UTC.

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
