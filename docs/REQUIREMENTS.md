# Requirements and traceability

Status shows what tests or recorded runs demonstrate:
* **MET**: shown by tests or runs.
* **PARTIAL**: works, with a stated limit.
* **NOT MET**: not achieved, with the reason.

## Functional

| ID | Requirement (assignment phase) | Status | Evidence |
|---|---|---|---|
| R-A1 | Inventory and hash originals; never modify them | MET | `PROJECT_INVENTORY.md`; 337-file manifest; `original_integrity.json` UNCHANGED |
| R-A2 | Run existing tests before changes | MET | `BASELINE_AUDIT.md` §2 (27 + 27 + 14 passed; liquidity scripts pass) |
| R-B1 | One architecture covering the 25 components | MET | `ARCHITECTURE.md` §2 |
| R-C1 | Strict data loading, validation, provenance (SHA-256) | MET | `test_data.py`; `data_validation.json` |
| R-C2 | Sessions in ET, DST-correct, maintenance break, rollover calendar | MET | `test_data.py` (sessions, 4H anchoring, third-Friday roll, back-adjust) |
| R-C3 | No look-ahead; higher timeframes visible only at close | MET | `test_data.py::test_align_to_never_uses_future`; prefix-invariance tests |
| R-C4 | Train / validation / untouched OOS split; no fabricated data | MET | `PREREGISTRATION.md`; holdout lock; SMT left blocked rather than given invented data |
| R-D1 | Non-repainting structure, liquidity, FVG/OB, regime, bias, news engines | MET | `test_engines.py` (prefix invariance, causal levels) |
| R-E1 | Strategies tested independently; failures recorded | MET | `STRATEGY_RESULTS.md` (15 testable, 1 blocked) |
| R-E2 | Original ICT/SMC and EMA baselines preserved and reproducible | MET | Frozen ports; V5B/V5C exact; V5 off by 1 trade (explained); ICT signal parity |
| R-F1 | Setup quality score 0–100 with data-derived weights | PARTIAL | Fitted on DEV and scored on VAL. The model comparison found no predictive skill, so the score is not used to filter trades. |
| R-G1 | Deterministic risk engine: MNQ $2/pt, $0.50/tick, all limits | MET | `RISK_POLICY.md`; `test_risk_execution.py` |
| R-G2 | No martingale; AI cannot override; rejected orders never execute | MET | `test_martingale_prohibited`, `test_risk_bypass_attempts_fail`, `test_rejected_or_forged_orders_never_reach_execution` |
| R-H1 | Event-driven backtest with realistic fills and costs | MET | `BACKTEST_REPORT.md`; fill tests |
| R-H2 | CIs, risk of ruin, walk-forward, multiple-testing control | MET | `research_*.json`; Holm/BH; `test_stats.py` |
| R-H3 | ≥ 10,000 Monte Carlo runs; cost stress | MET | `MONTE_CARLO_REPORT.md` |
| R-I1 | ML only after a rule baseline; complex model only if it beats a simpler one | MET | `ml/compare.py`; verdict NO_PREDICTIVE_SKILL, base rate kept |
| R-I2 | AI is an assistant only | MET | `ai/assistant.py`; `test_assistant_is_advisory_only` |
| R-J1 | Broker-independent interface; simulated execution | MET | `execution/broker.py`, `sim_broker.py`; the live adapter refuses to construct |
| R-K1 | Dashboard and trade journal | MET | `dashboard/`, hash-chained journal; `test_cli_dashboard.py` |
| R-L1 | Security and reliability tests | MET | `test_security.py`, `test_paper_reliability.py` |
| R-L2 | Paper trading matches the backtest | MET (replay) | Tests plus real-data parity (`PAPER_TRADING_REPORT.md`) |
| R-M1 | Independent audit with severity, location, evidence, impact, fix, test | MET | `AUDIT_REPORT.md` |
| R-X1 | Prove whether an edge exists | MET as a measurement | Answer: no demonstrated edge |

## Non-functional and constraints

| ID | Constraint | Status | Evidence |
|---|---|---|---|
| N-1 | Never activate live trading or submit real orders | MET | `LiveTradingDisabledError`; `test_simulation_flag_and_env_cannot_enable_live`; `test_live_mode_refused` |
| N-2 | No paid data or subscriptions | MET | Only files already on the machine were used |
| N-3 | No exposure of financial credentials | MET | No credentials exist; secrets only from the environment; redaction tested |
| N-4 | Do not delete backups or change frozen baselines | MET | Originals are read-only; patch backups kept in `work\patch_backup_*` |
| N-5 | Do not bypass deterministic risk controls | MET | The research profile widens limits for measurement only and is labelled as such; the authorization boundary is always enforced |
| N-6 | Do not claim unproven profitability or invent results | MET | Every figure comes from `reports/real/` files; negative results are reported |
| N-7 | Reproducible | MET | Seeds fixed; dataset SHA-256 recorded in each report |

## Not met (and why)

* **Forward paper-trading period on live data:** no authorized, free, real-time feed of the required quality.
* **SMT divergence:** no ES or YM data.
* **News blackouts in research:** no offline economic calendar.
* **Demonstrated edge:** none of the hypotheses passed. This is the finding, not a defect of the system.


## Owner-approved scope baseline — 2026-12-21

The binding account, budget, session, instrument, data-integrity and simulation-only decisions are recorded in [`PHASE_1_REQUIREMENTS_BASELINE_20261221.md`](PHASE_1_REQUIREMENTS_BASELINE_20261221.md). In summary: both personal and prop-firm environments; EUR 0 incremental development spend; all supported sessions; MNQ primary with NQ/ES/MES as references; research and simulation/paper only. The baseline distinguishes all-session research coverage from each strategy's existing eligibility windows. Account-rule isolation, unknown-rule fail-closed behavior, data provenance and holdout protection are mandatory. Code-level enforcement and tests remain implementation work and are not marked complete by this documentation update.
