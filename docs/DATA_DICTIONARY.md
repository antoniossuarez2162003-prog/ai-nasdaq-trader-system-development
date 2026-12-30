# Data Dictionary — AI NASDAQ TRADER v2.0

All data is read-only. Raw files stay in the original project tree and are referenced by path and
SHA-256 (`audit/ORIGINAL_FILE_MANIFEST_SHA256.csv`). No data is fabricated. Synthetic bars
(`data/synthetic.py`) are used **only** in unit tests and are never written into a research dataset.

## 1. Instruments (`contracts.py`)

| Symbol | Point value | Tick | Tick value | Use |
|---|---|---|---|---|
| MNQ | $2.00 | 0.25 | $0.50 | all simulated P&L |
| NQ | $20.00 | 0.25 | $5.00 | price source for the NQ proxy only; P&L is still computed at MNQ $2/pt |

Prices are checked on the tick grid with exact integer tick arithmetic (`ContractSpec.to_ticks`).
Off-grid prices fail validation. The one exception is the documented precision repair (§4).

## 2. Raw bar file format (NinjaTrader export)

One bar per line: `YYYYMMDD HHMMSS;open;high;low;close;volume`, read with `utf-8-sig` so a BOM is tolerated.

| Field | Type | Meaning |
|---|---|---|
| timestamp | UTC, tz-aware | **bar close** time (NinjaTrader convention). The bar covers (t-1min, t]. |
| open/high/low/close | float, tick grid | prices in index points |
| volume | int | contracts traded in the bar; for the NQ proxy this is NQ volume, not MNQ |

Loaded frame (`data/loader.py`): `DatetimeIndex` named `timestamp`, columns `open, high, low, close, volume`.
Every load returns a `Provenance` record: path, sha256, bytes, rows, first/last close, instrument, kind, notes.

## 3. Datasets (`data/registry.py`)

| Key | File (relative to original root) | Kind | Contract | Notes |
|---|---|---|---|---|
| MNQZ26_EXT | `OOS_DATA/MNQ_DEC26_2026_09_TO_11.txt` | EXACT_MNQ | MNQZ26 | main v2 research file (DEV + VAL) |
| MNQZ26_MAIN_FROZEN | `mnq_dec26_1m_extended.txt` | EXACT_MNQ | MNQZ26 | original V5 development file, frozen; lies inside DEV |
| MNQU25 | `OOS_DATA/MNQ_SEP25_2025_06_TO_09.txt` | UNVERIFIED_MNQ | MNQU25 | provenance unverified, exploratory only |
| NQ_PROXY_DEC26 | `OOS_DATA/NQ_PROXY/NQ_PROXY_1M_20261122_TO_20261217.txt` | NQ_PROXY | — | public NQ1 continuous series, shifted to bar close; holdout |

## 4. Research splits (pre-registered, `docs/PREREGISTRATION.md`)

| Split | Dataset | Role | Start (UTC, incl.) | End (UTC, excl.) |
|---|---|---|---|---|
| DEV_2026 | MNQZ26_EXT | DEVELOPMENT | 2026-09-10 22:00 | 2026-11-14 00:00 |
| VAL_2026 | MNQZ26_EXT | VALIDATION | 2026-11-14 00:00 | 2026-11-21 00:00 |
| HOLDOUT_NQ_PROXY | NQ_PROXY_DEC26 | HOLDOUT (one look) | 2026-11-22 00:00 | 2026-12-18 00:00 |
| EXPLORATORY_2025 | MNQU25 | EXPLORATORY | 2025-06-12 22:00 | 2025-09-11 00:00 |

**Warm-up.** Suites prepend 21 days of earlier bars so indicators exist at the window start. Signals and trades
outside `[start, end)` are discarded (`research/runner.evaluate_window`). The holdout takes its warm-up from
MNQZ26_EXT bars before 2026-11-22 (amendment A3, `research/holdout.warmup_frame`).

**NQ proxy precision (amendment A1).** The source printed quarter-tick prices with one decimal (25625.25 became
25625.2). `restore_tick_precision` snaps to the 0.25 grid only if every residual is ≤ 0.05 pt. Otherwise it
raises. The raw file is never changed, and the correction is recorded in the provenance notes.

## 5. Sessions and calendar (`data/sessions.py`, `data/rollover.py`)

* Times are stored in UTC. Session logic converts to `America/New_York`, so DST is handled by the time-zone
  database, not by fixed offsets.
* Trading date: the CME day runs from 18:00 ET to 17:00 ET; a bar after 18:00 ET belongs to the next date.
* Session labels: ASIA, LONDON, NY_AM, NY_PM and others, computed from the bar-open ET minute.
* Gaps are classified as weekend, daily maintenance break, holiday or unexpected (`classify_gaps`).
* Contracts follow the H/M/U/Z cycle and expire on the third Friday. The roll date is the expiry minus 8 days.
  `front_month_report` checks that a file's dates belong to its labelled contract. `back_adjust` exists, but
  no research dataset is stitched across contracts.

## 6. Signal (`strategies/base.py: Signal`)

| Field | Meaning |
|---|---|
| strategy, version | identity; the version is bumped when rules change |
| time | close of the bar on which the decision is made (no later information) |
| direction | +1 long, −1 short |
| stop | protective stop price |
| entry_type / entry_price | MARKET (filled at the next bar's open) or LIMIT/STOP at entry_price |
| reward_risk / target | fixed target as an R multiple, or an explicit price |
| expiry_bars | bars an unfilled entry order stays working |
| reference_price | close of the signal bar; risk validates the stop side against it |
| features | name/value pairs used by scoring and the journal |
| reason | human-readable rationale |

## 7. Closed trade (`execution/orders.py: ClosedTrade`, trades CSVs)

| Column | Meaning |
|---|---|
| bracket_id, authorization_id | links to the risk authorization (HMAC-signed) |
| strategy, strategy_version, direction, contracts | — |
| signal_time, entry_time, exit_time | UTC |
| entry_price, stop_price, target_price, exit_price | fill prices after slippage |
| exit_reason | STOP, TARGET, or a flatten reason (END_OF_DATA, session/daily flat, kill switch) passed to `force_close_all` |
| gross_pnl, commission, net_pnl | USD; net = gross − commission (slippage is already in the prices) |
| risk_usd | initial risk = abs(entry − stop) × $2 × contracts |
| r_multiple | net_pnl / risk_usd. Costs are fixed per trade, so tight stops give a negative mean R while dollar P&L can still be positive |
| mae_points, mfe_points | maximum adverse and favourable excursion |
| meta | signal features and reason |

## 8. Cost and fill models (`execution/sim_broker.py`)

| Model | Commission/side | Entry slip | Stop slip | Target slip | Notes |
|---|---|---|---|---|---|
| BASE_COSTS | $1.00 | 1 tick | 1 tick | 0 | research default |
| STRESS_COSTS | $1.50 | 2 ticks | 2 ticks | 1 tick | cost-stress test |
| legacy | $0 | 1 tick | 1 tick | 0 | reproduces the original backtesters |

Fill model defaults: 1-bar latency, limit orders fill only when price trades 1 tick through, gap improvement,
stop checked before target within a bar, a 5 % price band, and a seeded RNG.

## 9. Metrics (`stats/metrics.compute_metrics`)

trades, net_pnl, gross_pnl, commission, win_rate, avg_win, avg_loss, payoff_ratio, profit_factor, expectancy_usd,
expectancy_r, r_std, max_drawdown_usd, max_drawdown_pct, recovery_factor, sharpe, sortino (daily),
trading_days_with_trades, days.

Inference (`stats/inference.py`): 10,000-sample bootstrap CIs for expectancy (USD and R) and PF; one-sided
bootstrap p-value of mean P&L; t-test; Holm and Benjamini-Hochberg adjustments; probabilistic and deflated Sharpe.

## 10. Journal (`journal.py`)

Append-only JSON lines. Each record holds `seq, ts, kind, payload, prev_hash, hash`, where
hash = SHA-256(prev_hash + canonical JSON). `verify_chain` detects any edit, deletion or reordering. Secrets
are redacted before writing (`security.py`).

## 11. Report outputs (`reports/real/` on the research machine)

| File | Content |
|---|---|
| data_validation.json | per-dataset validation and precision repair |
| integrity.json | manifest re-hash of the original files (337 files) |
| legacy_parity.json, frozen_reproduction.json | v2 port vs original code and the frozen published figures |
| research_DEV/VAL/EXPLORATORY_*.json/.csv | per-strategy metrics, CIs, Monte Carlo, walk-forward, cost stress |
| screening.json | pre-registered screen → holdout candidates |
| holdout_dryrun_on_VAL.json | holdout code path on VAL (code check) |
| HOLDOUT_EVALUATED.lock, holdout_results.json/.csv, trades_HOLDOUT_*.csv | the single holdout evaluation |
| strategy_funnel_dev.json, ml_scoring.json, lookahead_cost_impact.json | diagnostics |


## 12. Phase O individual-contract manifest intake

`data/multicontract.py` provides a fail-closed CSV-manifest loader for individual MNQ expiry files. The manifest schema is documented by `docs/phase_o/MNQ_CONTRACT_MANIFEST_TEMPLATE.csv`. Required metadata: contract code, project-relative file path, classification (EXACT_MNQ or UNVERIFIED_MNQ), data_type=LAST, source, license/access basis, timestamp convention, interval, retrieval timestamp and expected SHA-256. The current adapter accepts only 1-minute NinjaTrader end-of-bar UTC files. It validates file hashes and MNQ OHLCV/tick-grid constraints and returns one dataset per expiry. It never concatenates, rolls, back-adjusts, repairs or fills data. UNVERIFIED_MNQ remains explicitly exploratory. NQ proxy, adjusted continuous and synthetic sources are rejected by this importer.
