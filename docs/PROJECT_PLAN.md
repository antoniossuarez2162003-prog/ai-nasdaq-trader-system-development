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
