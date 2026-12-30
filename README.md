# AI NASDAQ TRADER v2.0 — MNQ research and paper-trading system (simulation only)

This system tests whether intraday strategies on Micro E-mini Nasdaq-100 futures (MNQ) have an edge, controls their
risk deterministically, and executes them in simulation. **It cannot place real orders.** The live broker adapter
raises `LiveTradingDisabledError`, and no flag or environment variable changes that.

## Result in one paragraph

* 16 hypotheses were pre-registered, including the frozen EMA V5B/V5C and ICT/SMC baselines. They were tested
  with realistic costs, no look-ahead, multiple-testing control, walk-forward, stress costs and 10,000-path Monte
  Carlo.
* Three candidates reached a one-time out-of-sample holdout. **All three lost money there, and none met the
  pre-registered acceptance rule. The conclusion is "no demonstrated edge"** (`docs/STRATEGY_RESULTS.md`). The
  frozen EMA baselines also lost money on 2025 data.
* The system works as a measuring instrument. The strategies it measured did not pass.

**Phase N (edge discovery).** 14 new hypotheses were pre-registered and tested against 2 benchmarks on two
genuine MNQ samples, in 2025 and 2026. They cover structure, liquidity sweeps, displacement, volatility, volume,
session effects and SMC composites. **None passed in both samples, so the available evidence does not support a
defensible MNQ edge.** The holdout stayed locked. See `docs/phase_n/PHASE_N_REPORT.md`.

## Layout

```
src/nasdaq_trader/   data, engines, strategies, risk, execution, backtest, stats, research, ml, ai, live, dashboard
tests/               156 tests (see docs/TEST_PLAN.md); tests/legacy_reference = verbatim copies of original code
tools/               real_data_runs.py (staged real-data research), run_legacy_tests.py, post_holdout/
docs/                all reports (index below)
```

The original research folder (`..\`) is read-only. A SHA-256 manifest of 337 original files is checked by the
`integrity` stage.

## Install and test

Python 3.11 or later, with numpy and pandas (tested with Python 3.13, pandas 3.1.2, numpy 2.5.5).

```
python -m venv .venv
.venv\Scripts\pip install -e .[dev]
.venv\Scripts\python -m pytest
```

## Use

```
python -m nasdaq_trader strategies
python -m nasdaq_trader validate <file> --kind EXACT_MNQ
python -m nasdaq_trader backtest <file> --strategy EMA_V5B --start 2026-11-14 --end 2026-11-21 --out out
python -m nasdaq_trader research <file> --label DEV --start ... --end ... --out out --mc 10000
python -m nasdaq_trader paper-replay <file> --strategy EMA_V5B --run-dir runs/p1 --start ... --end ...
python -m nasdaq_trader verify-journal runs/p1/journal.jsonl
python -m nasdaq_trader dashboard out --port 8765      # local, read-only
python tools/real_data_runs.py <stage>   # validate | parity | frozen | impact | dev | val | exploratory | screening | ml | funnel | integrity | holdout-dryrun | paper-parity
python tools/phase_n_runs.py <stage>     # data05 | integrity | failure | ict | replicate  (Phase N)
python tools/phase_n_sensitivity.py      # Phase N post-review sensitivity run (not registered)
```

The `holdout` stage refuses to run a second time: the lock file `reports/real/HOLDOUT_EVALUATED.lock` exists.

## Documents

| Document | Contents |
|---|---|
| `docs/PROJECT_PLAN.md` | Phases, what was done, what remains |
| `docs/REQUIREMENTS.md` | Requirements and where each is met or not |
| `docs/ARCHITECTURE.md` | Components, interfaces, time and fill model |
| `docs/DATA_DICTIONARY.md` | Instruments, datasets, splits, record formats |
| `docs/STRATEGY_RULES.md` | Exact rules of every strategy |
| `docs/RISK_POLICY.md` | Risk limits, sizing, authorization boundary |
| `docs/PREREGISTRATION.md` | Hypotheses, screening and holdout rules, amendments, outcome |
| `docs/STRATEGY_RESULTS.md` | Every strategy on every split; failed experiments |
| `docs/BACKTEST_REPORT.md` | Engine, ties to the original, look-ahead and cost impact |
| `docs/MONTE_CARLO_REPORT.md` | 10,000-run Monte Carlo by split |
| `docs/PAPER_TRADING_REPORT.md` | Paper engine, defect found, real-data parity |
| `docs/AUDIT_REPORT.md` | Independent audit findings with severity and evidence |
| `docs/TEST_PLAN.md` | Tests and what each proves |
| `docs/DEPLOYMENT_READINESS.md` | Readiness verdict: not ready for live; simulation only |
| `docs/PROJECT_INVENTORY.md`, `docs/BASELINE_AUDIT.md`, `docs/PROJECT_GAP_ANALYSIS.md` | Phase A audit |
| `docs/phase_n/PHASE_N_REPORT.md` | Phase N answer, evidence, independent review, limits, next steps |
| `docs/phase_n/HYPOTHESIS_REGISTRY.md`, `PHASE_N_RESULTS.md` | Pre-registered hypotheses and every result |
| `docs/phase_n/DATA05_ROLL_INVESTIGATION.md`, `DATA_INTEGRITY_PHASE_N.md` | NQ proxy roll; data integrity and regimes |
| `docs/phase_n/FAILURE_ANALYSIS.md`, `ICT_MTF_WEAKNESSES.md` | Why V5B, V5C and ICT_MTF failed |
| `CHANGELOG.md` | Change history |

## Safety

* Simulation only: no broker credentials, no network calls in simulation, and live mode is refused.
* Every order needs an HMAC-signed authorization from the deterministic risk engine. The simulated broker rejects
  anything else.
* The AI assistant is advisory. It has no path to change risk limits or strategies.


## Phase O data-source audit

See docs/phase_o/PHASE_O_DATA_ACQUISITION_REPORT_20261221.md for the zero-budget data-source inventory, local NinjaTrader investigation, source limitations, provenance hashes and outstanding data blockers. No new dataset is approved for strategy research by that report.


### Phase O multi-contract intake

The manifest-gated individual MNQ contract importer is available as `nasdaq_trader.data.multicontract.load_contract_manifest`. Start from `docs/phase_o/MNQ_CONTRACT_MANIFEST_TEMPLATE.csv`. It accepts NinjaTrader 1-minute Last bars with end-of-bar UTC timestamps, requires source/license metadata and matching SHA-256, validates MNQ tick-grid OHLCV, and returns separate per-expiry datasets. It does not stitch or back-adjust contracts. Only synthetic test fixtures have been used to test the adapter so far; no new market data was promoted.
