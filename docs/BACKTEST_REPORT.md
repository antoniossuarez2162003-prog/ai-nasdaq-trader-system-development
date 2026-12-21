# Backtest report

This report covers how the v2 backtester works, how its results tie back to the original research, and how much of
the original's apparent performance came from look-ahead and missing costs. Per-strategy results are in
`STRATEGY_RESULTS.md`; Monte Carlo is in `MONTE_CARLO_REPORT.md`.

## 1. Engine

`backtest/engine.py` is event-driven, one 1-minute bar at a time. On each bar:

1. The strategy sees only bars that have closed up to and including the current bar.
2. Any signal goes to the risk engine (`risk/engine.py`), which either rejects it, giving reason codes, or returns an
   HMAC-signed authorization.
3. Only authorized orders reach `SimBroker`. The broker refuses unsigned, tampered or replayed authorizations; this
   is proven in `tests/test_risk_execution.py`.
4. Fills happen on later bars under the fill model below. Every decision is written to the journal.

**Fill model** (full detail in `ARCHITECTURE.md` §5):
* 1-bar latency; market entries fill at the next open.
* Stops fill at the worse of the stop price and the open, so gaps fill at the open.
* Targets need a 1-tick trade-through.
* When a stop and a target are both touched in the same bar, the stop counts first.
* Partial fills are capped by participation in bar volume.
* Positions still open when the data ends are closed as `END_OF_DATA` and counted separately.

| Cost model | Commission | Entry slip | Stop slip | Target slip |
|---|---|---|---|---|
| BASE_COSTS | $1.00 / side | 1 tick | 1 tick | 0 |
| STRESS_COSTS | $1.50 / side | 2 ticks | 2 ticks | 1 tick |
| `legacy()` (parity only) | as in the original | 0 | 0 | 0; touch fills |

Contract arithmetic: MNQ is $2.00 per point, and one tick is 0.25 pt = $0.50 (`contracts.py`, tested).

## 2. Statistics attached to every run

* Metrics: net, profit factor, expectancy in $ and R, win rate, max drawdown and Sharpe (`stats/metrics.py`).
* Bootstrap 95% CI of expectancy, and a one-sided bootstrap p-value (10,000 resamples).
* Holm and Benjamini–Hochberg adjustments across each split's hypothesis family.
* Probabilistic and deflated Sharpe ratios are available in `stats/inference.py`.
* Walk-forward: 6 equal folds on DEV and 4 on the holdout, with the share of positive folds reported.
* Stress-cost rerun and a 10,000-path Monte Carlo (`MONTE_CARLO_REPORT.md`).

## 3. Ties to the original research (does v2 compute the same thing?)

| Check | Result | Source |
|---|---|---|
| Loader: v2 vs. original, frozen Dec-26 file (62,101 rows) | Index and OHLC identical | `legacy_parity.json` |
| Signals: V5 / V5B / V5C port vs. original | 363 / 337 / 87, identical | `legacy_parity.json` |
| Signals: ICT port vs. reference, first 12 days | 26 = 26 | `legacy_parity.json` |
| Executor: v2 with `legacy()` costs vs. the documented frozen results | V5B and V5C exact at R:R 2 and 3. V5 has one trade fewer (234 vs. 235). | `frozen_reproduction.json` |
| Original V5 backtester run directly | Fails under pandas 3 after 2 trades (`TypeError: float() argument must be ... not 'Series'`) | `frozen_reproduction.json` |

**The V5 difference of one trade is explained, not tolerated.** At 2026-10-15 12:20 the original sizes the stop
using the next bar's open (look-ahead, STRAT-01). That accepts a setup whose stop equals the signal bar's close.
v2 decides at the bar close without the future bar, so it rejects the setup with `STOP_ON_WRONG_SIDE`. The verbatim
legacy executor copy reproduces 235 trades and +$1,636.50 exactly, which shows the difference comes from that rule
and not from a bug in v2.

## 4. How much of the original performance was real?

Frozen Dec-26 file, V5 family. "Faithful" keeps the original's look-ahead; "causal" removes it.

| Variant | R:R | Configuration | Trades | Net | PF | Exp. (R) | Max DD |
|---|---|---|---|---|---|---|---|
| V5 | 2 | faithful, legacy costs | 234 | +1,638.50 | 1.36 | +0.12 | 363.50 |
| V5 | 2 | causal, legacy costs | 235 | +1,925.00 | 1.43 | +0.12 | 363.50 |
| V5 | 2 | causal, base costs | 235 | +1,455.00 | 1.31 | −0.01 | 429.50 |
| V5 | 2 | causal, stress costs | 235 | +1,011.00 | 1.20 | −0.11 | 517.50 |
| V5B | 2 | faithful, legacy costs | 215 | +1,796.00 | 1.43 | +0.15 | 317.50 |
| V5B | 2 | causal, base costs | 215 | +1,535.50 | 1.36 | +0.01 | 339.50 |
| V5B | 2 | causal, stress costs | 215 | +1,122.50 | 1.24 | −0.09 | 361.50 |
| V5B | 3 | causal, base costs | 198 | +2,215.00 | 1.49 | +0.14 | 369.50 |
| V5C | 2 | faithful, legacy costs | 59 | +1,323.50 | 2.66 | +0.45 | 136.00 |
| V5C | 2 | causal, base costs | 61 | +1,158.00 | 2.24 | +0.19 | 148.00 |
| V5C | 2 | causal, stress costs | 61 | +1,079.50 | 2.08 | +0.13 | 160.00 |
| V5C | 3 | causal, base costs | 59 | +1,754.00 | 2.71 | +0.46 | 148.00 |

The full 24-row table is in `lookahead_cost_impact.json`. Three things follow from it:

* **Removing look-ahead did not hurt V5 on this file.** The one affected trade was a loser.
* **Costs remove most of the per-trade edge.** V5 at R:R 2 goes from +0.12 R to −0.01 R once realistic costs and
  fills are applied. Net stays positive only because the winning trades carry larger risk.
* **All of these figures are in-sample.** The frozen file overlaps DEV, and the parameters were chosen on it. The
  same strategies lost money on the holdout and in 2025 (`STRATEGY_RESULTS.md` §5–6).

## 5. Walk-forward

| Strategy | DEV: positive folds of 6 | Holdout: positive folds of 4 |
|---|---|---|
| EMA_V5B | 0.80 of folds with trades | 1 of 4 |
| EMA_V5C | 0.80 | 1 of 4 |
| ICT_MTF | 0.67 | 1 of 4 |
| LIQ_SWEEP_REVERSAL | 1.00 | not sent |

The walk-forward R:R selection on DEV (choosing R:R in {1.5, 2, 3} on each training fold) gave out-of-sample results
of V5B 204 trades / +$1,898 and V5C 61 trades / +$1,602.50 (`walk_forward_rr_selection_DEV.json`). R:R 3 was chosen
in 3 of 4 folds. This is out-of-sample only within the DEV period, and it was not part of the holdout.

## 6. Defects found by the backtest work

| Defect | Effect | Fix and test |
|---|---|---|
| A backtest over a window with no bars raised `IndexError` | The holdout dry run crashed on an empty walk-forward fold | Return an empty result; `test_risk_execution.py::test_backtest_on_empty_window_returns_empty_result` (commit 4bdaa64) |
| Holdout started cold, so the 1H EMA200 needs about 9 sessions | EMA candidates made 0 trades on the VAL dry run | 21-day in-sample warm-up (amendment A3); `test_holdout_warmup.py` (commit 7e31605) |
| Fill slippage was not signed | Price improvement tripped the slippage halt | Signed slippage; `test_risk_execution.py::test_slippage_is_signed_and_improvement_does_not_halt` (commit 270b047) |
| Writer precision | Prices above 9,999.99 lost their last digits (6 significant digits) | Tick-grid formatting; `test_data.py::test_writer_roundtrip_exact` (commit 88d92fa) |

All four were found by running the system, fixed test-first, and re-run. The holdout itself was evaluated only after
the dry run reproduced the VAL figures exactly (V5B 38 trades / +$234.50, V5C 12 / +$73.50, ICT 10 / +$1,645).

## 7. Known limits of the backtest

* OHLC bars cannot show the order of prices inside a bar. Same-bar stop and target conflicts are resolved
  pessimistically (stop first).
* There is no order-book or queue model. The 1-tick trade-through rule for targets is a proxy for that.
* Commission is an assumption ($1 per side), not a broker quote.
* No news blackout was applied, because no calendar was available offline (`news_policy="IGNORE"` is recorded on
  each run).
* The holdout data is an NQ continuous proxy with a probable unadjusted roll at 2026-12-14 23:01
  (`AUDIT_REPORT.md` DATA-05).
