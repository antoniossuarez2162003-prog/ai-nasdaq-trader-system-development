# Deployment readiness

**Verdict: NOT READY for live trading. Approved for simulation and research only.**

This is not a close call, and it is not mainly a software question. No strategy has demonstrated an edge
(`STRATEGY_RESULTS.md`). Deploying capital behind any of them would be gambling on hypotheses that failed their
out-of-sample test.

## Gate checklist

| Gate | Required before any live consideration | Status |
|---|---|---|
| G1 Edge | A pre-registered hypothesis accepted on untouched out-of-sample data | **FAIL**: 0 of 3 accepted; all three lost on the holdout |
| G2 Robustness | Positive in more than one independent period and regime, under stress costs | **FAIL**: EMA baselines negative in 2025 and on the holdout; ICT drawdowns very large |
| G3 Risk of ruin | P(drawdown ≥ budget) small at the intended size, out of sample | **FAIL**: holdout P(ruin at $1k drawdown) is 0.84 for V5B and 0.98 for ICT |
| G4 Paper period | A forward paper-trading period on a live feed that matches the backtest | **NOT DONE**: replay parity only (`PAPER_TRADING_REPORT.md`) |
| G5 Risk engine | Deterministic limits that cannot be bypassed; rejected orders never execute | **PASS** (tests in `AUDIT_REPORT.md`, "Safety properties verified") |
| G6 Execution | Broker-independent interface; simulated fills conservative and tested | **PASS** for simulation. No live adapter exists, by design. |
| G7 Data | Validated data with provenance; no look-ahead | **PASS** for MNQ Dec-26. Holdout proxy has an unadjusted roll (DATA-05); 2025 provenance unverified. |
| G8 Reliability | Crash recovery, kill switch, stale-feed halt, tamper-evident journal | **PASS** (tests) |
| G9 Security | No credentials in code; live mode refused; AI cannot override risk | **PASS** (tests) |
| G10 Audit | No open CRITICAL findings | **PASS** (0 CRITICAL). One HIGH data finding open and disclosed. |
| G11 Human authorization | Owner's explicit decision, broker due diligence, verified prop/broker rules | **NOT GIVEN**, and out of scope for this assignment |

G1–G4 are failing or not done. Software quality (G5–G10) is necessary, but it cannot make up for the absence of an
edge.

## What would have to happen first (in order)

1. **New hypothesis work on new data.** The holdout is spent. Any change to a strategy is a new hypothesis and needs
   a new, untouched test period. Single-contract MNQ data is preferred (no continuous-series roll).
2. **Longer and more varied history.** Several regimes, plus the ES/YM data SMT needs, and an economic calendar for
   news blackouts.
3. **Acceptance on untouched data** under the same pre-registered rule (§5 of `PREREGISTRATION.md`).
4. **Forward paper trading** for several weeks on a real-time feed. It must reconcile with a replay of the same
   bars, which `paper-parity` makes possible.
5. **Only then** would a human decide, outside this system, whether to build and audit a live adapter. That adapter
   would need its own review, credential handling and kill-switch drills.

## What is ready now

* Research: running the pre-registered pipeline on new data (`tools/real_data_runs.py` stages, `nasdaq_trader research`).
* Paper replay on recorded data, with journals and a dashboard (`nasdaq_trader paper-replay`, `dashboard`).
* The risk engine and prop-style profiles, as templates to check against the owner's verified rules.
