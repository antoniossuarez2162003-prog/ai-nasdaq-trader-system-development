# Independent audit report (Phase M)

Scope:
* The original research in `AI_NASDAQ_TRADER_RECOVERED_20261219\`, which was read only.
* The v2 system in `unified_trader\`.
* The four datasets.
* The research results.

Every finding gives a severity, where it is, the evidence, the impact, the fix, and the test or report that shows
the fix. Status is one of FIXED (in v2), OPEN (still true; disclosed) or ACCEPTED (a limitation that cannot be fixed
with the data or authority available).

Severity scale:
* **CRITICAL**: could cause real financial loss or a false claim of edge.
* **HIGH**: invalidates a result or a safety property.
* **MEDIUM**: biases a result or reduces reliability.
* **LOW**: hygiene.

**No CRITICAL findings are open.** Live trading cannot be enabled: the live adapter raises
`LiveTradingDisabledError`, and neither a flag nor an environment variable changes that
(`test_security.py::test_simulation_flag_and_env_cannot_enable_live`, `test_paper_reliability.py::test_live_mode_refused`).
No credentials are stored or used.

## Summary

| ID | Severity | Area | Status |
|---|---|---|---|
| STRAT-01 | HIGH | Original V5 family: look-ahead in stop and entry | FIXED (causal mode) |
| STRAT-02 | HIGH | Original ICT backtester: look-ahead in stop-swing choice | FIXED (causal mode) |
| ICT-01 | HIGH | Original ICT backtester: overlapping trades (indentation) | FIXED |
| V2-01 | HIGH | v2 holdout would start cold (EMA200 not formed) | FIXED before the holdout |
| V2-02 | HIGH | v2 paper trader dropped 4 of 5 one-minute signals; short buffer | FIXED |
| V2-03 | HIGH | v2 backtest crashed on an empty window (would have used up the holdout) | FIXED before the holdout |
| DATA-05 | HIGH | Holdout NQ proxy contains an unadjusted Z26→H27 roll (confirmed across sources in Phase N) | CONFIRMED (disclosed; verdict unchanged) |
| RES-01 | HIGH | No hypothesis has evidence of edge; frozen baselines fail out of sample | ACCEPTED (it is the result) |
| ICT-02 | MEDIUM | Original ICT backtester crashes with zero trades | FIXED |
| DATA-02 | MEDIUM | Original fixed-UTC 4H candles mix trading days in summer | FIXED (session-anchored) |
| EXEC-01 | MEDIUM | Original base backtests use zero commission and touch fills | FIXED |
| STRAT-03 | MEDIUM | Bare swing stops with no buffer or maximum (ICT) | OPEN in the frozen ICT baseline (kept by design) |
| SESS-01 | MEDIUM | Entries allowed across the daily maintenance break | MITIGATED (realistic gap fills); not blocked |
| ENV-01 | MEDIUM | Original backtesters fail under pandas 3 | ACCEPTED (originals read-only; verbatim copy used) |
| DATA-03 | MEDIUM | NQ proxy prices rounded to 1 decimal | FIXED (A1 reversible snap) |
| DATA-04 | MEDIUM | MNQ→NQ seam in the holdout warm-up | OPEN (disclosed; affects warm-up only) |
| DATA-06 | MEDIUM | 2025 file provenance unverified | ACCEPTED (used as exploratory only) |
| V2-04 | MEDIUM | Signed slippage: price improvement tripped the halt | FIXED |
| V2-05 | MEDIUM | Data writer truncated prices to 6 significant digits | FIXED |
| RES-02 | MEDIUM | DEV period overlaps the data the frozen rules were built on | ACCEPTED (disclosed) |
| RES-03 | MEDIUM | Short, single-regime sample | ACCEPTED |
| RES-04 | MEDIUM | No news calendar; no ES/YM data | ACCEPTED |
| RES-05 | MEDIUM | No forward (real-time) paper-trading period | OPEN |
| RES-06 | MEDIUM | END_OF_DATA marks dominate some short-window results | OPEN (disclosed) |
| CODE-01 | LOW | Duplicated exit logic in cost-stress scripts | FIXED (one engine) |
| CODE-02 | LOW | END_OF_DATA exits mixed into results | FIXED (counted separately) |
| CODE-03 | LOW | `ict_backtester.py` is single-timeframe, despite its name | FIXED (`ict_mtf.py`) |
| CODE-04 | LOW | Three empty strategy files; seven copies of `backtester.py` | ACCEPTED (originals untouched; inventoried) |
| V2-06 | LOW | BOM-unsafe import check; manifest column name | FIXED |
| V2-07 | LOW | 65 pandas 4 deprecation warnings in the test run | FIXED |
| V2-08 | LOW | Paper frame rebuilt quadratically | FIXED |

## Findings in the original research

### STRAT-01 — HIGH — V5 family uses the next bar's open to decide (look-ahead)
* **Where:** `strategies\ema_experimental_v5.py:235-236`, `ema_experimental_v5b.py:239-240`,
  `ema_experimental_v5c.py:239-240`, `ema_experimental_v5_pre_sweep_integration.py:220`. The code is
  `entry = float(minute_data.iloc[entry_index]["open"])`, and this price is used to size and filter the stop
  *before* the trade is accepted.
* **Evidence:**
  * `tests/test_strategies_baseline.py::test_v5_faithful_has_lookahead_and_causal_does_not`: faithful signals at
    time t change when bar t+1 is removed.
  * On the frozen file, one V5 trade (2026-10-15 12:20, stop = signal close) exists only because of this
    (`BASELINE_AUDIT.md` §4).
* **Impact:** results depend on information not available at decision time. On this file the effect was small
  (one −$2 trade), and the causal version earns more (`BACKTEST_REPORT.md` §4). So this is a correctness defect
  rather than the source of the apparent edge.
* **Fix:** `strategies/ema_v5.py` `mode="causal"` decides at the signal bar's close. The risk engine rejects stops on
  the wrong side of the last known price.
* **Test:** the test above, plus `test_risk_execution.py::test_stop_validation`.

### STRAT-02 — HIGH — ICT stop swing chosen with the next bar's open plus slippage
* **Where:** `backtester.py:392` (`entry = raw_entry + apply_slippage(direction)`, with `raw_entry` taken from the
  next bar) feeds `choose_stop_swing` (`backtester.py:46`). The same code is in `baseline_original\backtester.py`
  and its copies.
* **Evidence:** `strategies/ict_mtf.py:134` reproduces both rules (`mode="faithful"` vs `"causal"`).
  `test_strategies_baseline.py::test_ict_causal_prefix_invariance` shows the causal version never changes past
  signals when later data arrives.
* **Impact:** the stop chosen can depend on a price that is not yet known.
* **Fix:** causal mode uses the signal bar's close. ICT_MTF is evaluated only in causal mode.
* **Test:** as above.

### ICT-01 — HIGH — overlapping trades (indentation error)
* **Where:** `backtester.py:462`, `baseline_original\backtester.py:462` and `precision_backtester.py:224`. The line
  `i = max(exit_index, i + 1)` sits outside the loop body that opened a trade, so the scan does not skip past an
  open trade.
* **Evidence:** in the original, new trades open while one is still running. Signal parity with the reference
  holds (26 = 26 on the first 12 days, `legacy_parity.json`), but executed trades overlap.
* **Impact:** more trades than a one-position account could take, and P&L that cannot be achieved.
* **Fix:** the v2 backtester rejects any signal while a position or order is active (`POSITION_OR_PENDING_ORDER`).
  The risk engine enforces `max_open_positions = 1` (`MAX_OPEN_POSITIONS`).
* **Test:** `test_risk_execution.py::test_backtest_end_to_end_and_journal_integrity` asserts that the second signal
  is blocked with `POSITION_OR_PENDING_ORDER`.

### ICT-02 — MEDIUM — crash when a run has zero trades
* **Where:** the same function as ICT-01. `exit_index` is unbound when no trade has opened.
* **Impact:** an empty period (holiday, quiet week) crashes the run instead of reporting zero trades.
* **Fix and test:** `test_risk_execution.py::test_backtest_no_signals_and_end_of_data` and
  `::test_backtest_on_empty_window_returns_empty_result`.

### DATA-02 — MEDIUM — fixed-UTC 4H candles mix two trading days in summer
* **Where:** `timeframes.py:115/122` (`resample_timeframe(df, "4h")`, anchored to UTC midnight).
* **Evidence:** `test_data.py::test_legacy_4h_merges_sessions_in_summer` shows it.
  `::test_session_4h_schedule_is_anchored_in_et` shows the fix.
* **Impact:** in summer (EDT), the 4H structure that decides the ICT bias straddles the 17:00–18:00 ET break, mixing
  two sessions.
* **Fix:** `data/timeframes.py` session-anchored 4H (18:00 ET). Legacy mode is kept only for parity.

### EXEC-01 — MEDIUM — zero commission and touch fills in the base backtests
* **Where:** the original V5 and ICT backtesters. Costs appear only in separate stress scripts.
* **Evidence:** `lookahead_cost_impact.json`. V5 at R:R 2 goes from +0.12 R (legacy costs) to −0.01 R (base costs).
* **Impact:** overstated per-trade edge.
* **Fix:** every v2 run names its cost model. Base and stress costs are always both reported. Targets need a 1-tick
  trade-through.
* **Test:** `test_risk_execution.py::test_market_entry_target_with_costs`, `::test_target_needs_trade_through_unless_legacy`
  and `::test_position_sizing_includes_costs`.

### STRAT-03 — MEDIUM — bare swing stops with no buffer or maximum (ICT)
* **Where:** `backtester.py:46` (`choose_stop_swing`). In v2, `strategies/ict_mtf.py` defaults to
  `stop_buffer_ticks=0`, and the research profile has no points cap.
* **Evidence:** ICT_MTF max drawdown is $2,533.50 on DEV. Monte Carlo P(ruin ≥ $1k drawdown) is 0.965 on DEV and
  0.980 on the holdout (`MONTE_CARLO_REPORT.md`).
* **Impact:** very large and dispersed per-trade risk. It is not tradable on a small drawdown budget.
* **Status:** OPEN by design. The frozen baseline is preserved as it was; adding a cap would create a new,
  untested strategy. Under every profile except RESEARCH_1LOT (PERSONAL_MICRO and the evaluation templates), the risk engine caps stop distance (`max_stop_points`, default 60) and
  per-trade risk, so ICT setups beyond the cap are rejected there.

### SESS-01 — MEDIUM — entries across the daily maintenance break
* **Where:** the original backtesters allow a signal on the last bar before 17:00 ET to fill after the break.
* **Status:** MITIGATED. In v2 such an entry fills at the actual first price after the break, and stops gap to the
  open (`test_risk_execution.py::test_stop_gap_fills_at_worse_open`), so no false fill is credited. Entries are
  **not blocked**; the frozen ports keep the original behaviour. A session filter would be a new hypothesis.

### ENV-01 — MEDIUM — the original backtesters fail under pandas 3
* **Evidence:** `frozen_reproduction.json`. The original V5 backtester raises
  `TypeError("float() argument must be ... not 'Series'")` after 2 trades.
* **Fix:** reproduction uses the verbatim copy in `tests/legacy_reference/` with screened imports
  (`tools/run_legacy_tests.py`). The originals are not modified.

### CODE-01..04 — LOW
* **CODE-01:** cost-stress scripts copy the exit logic. v2 has one fill engine (`execution/sim_broker.py`).
* **CODE-02:** END_OF_DATA liquidation was counted as a normal exit. v2 reports `end_of_data_exits` separately.
* **CODE-03:** `ict_backtester.py` uses one timeframe. The multi-timeframe logic is in `backtester.py`, which
  `ict_mtf.py` ports.
* **CODE-04:** `strategies\rsi_divergence.py`, `rsi_divergence_backup.py` and `volume_profile.py` are 0 bytes, and
  there are 7 identical copies of `backtester.py` (`PROJECT_INVENTORY.md` §4).

## Findings in v2, found by this work and fixed test-first

### V2-01 — HIGH — the holdout would have started cold
* **Evidence:** dry run on VAL without warm-up. EMA_V5B and EMA_V5C made **0** trades (expected 38 and 12), because
  the 1H EMA200 (`min_periods=200`) needs about 9 sessions.
* **Impact:** the one-time holdout would have tested an indicator that had not formed, giving a meaningless verdict.
* **Fix:** `research/holdout.py::warmup_frame` adds 21 days of in-sample warm-up and refuses a cold start
  (amendment A3, recorded before the holdout). The dry run then reproduced the VAL figures exactly.
* **Test:** `tests/test_holdout_warmup.py` (5 tests).

### V2-02 — HIGH — the paper trader decided only every 5 minutes and kept a 12-day buffer
* **Evidence:** a strategy that fires at minute 7 took 0 of 57 trades in paper mode. The 12-day rolling buffer is
  shorter than the EMA200 needs.
* **Impact:** paper results would not match the backtest; paper mode could not validate a strategy.
* **Fix:** `live/paper.py` `PaperConfig(decision_every_minutes=1, buffer_days=None, trade_from=...)`.
* **Test:** `test_paper_reliability.py::test_paper_matches_backtest_for_one_minute_and_long_memory_strategies`,
  `::test_rolling_buffer_changes_long_memory_signals` and `::test_history_before_trade_from_is_warm_up_only`. Also the
  real-data check in `PAPER_TRADING_REPORT.md`.

### V2-03 — HIGH — backtest crashed on an empty window
* **Evidence:** the holdout dry run raised `IndexError` on a weekend walk-forward fold.
* **Impact:** a crash after the lock is written would have used up the holdout without a result.
* **Fix:** an empty result for an empty window. The holdout frame is also built *before* the lock is written, and
  a failure is recorded in the lock.
* **Test:** `test_risk_execution.py::test_backtest_on_empty_window_returns_empty_result`.

### V2-04 — MEDIUM — slippage was unsigned
* **Fix and test:** `test_risk_execution.py::test_slippage_is_signed_and_improvement_does_not_halt` (commit 270b047).

### V2-05 — MEDIUM — the data writer truncated prices to 6 significant digits
* **Fix and test:** `test_data.py::test_writer_roundtrip_exact` (commit 88d92fa).

### V2-06 — LOW — BOM-unsafe import check and manifest column name
* **Fixed:** commit f7e477b.

### V2-07 — LOW — pandas 4 deprecation warnings (FIXED)
* 65 `Pandas4Warning`s in the Windows test run (pandas 3.1.2): `DatetimeIndex.weekday`/`dayofweek` in
  `data/synthetic.py:17` and `stats/metrics.py:40`, and tz-dropping `.values` in `tests/test_data.py:88`.
* **Fix:** use `day_of_week`, and compare explicit UTC arrays.
* **Test:** the whole suite passes on pandas 3.1.2 with
  `-W error::pandas.errors.Pandas4Warning` (156 passed). The command is in `TEST_PLAN.md`.

### V2-08 — LOW — paper frame rebuilt from tuples on every bar (quadratic)
* **Fixed:** a NumPy buffer and a cached index. The paper test file went from 61 s to 34 s.

## Data findings

### DATA-03 — MEDIUM — NQ proxy rounded to 1 decimal (FIXED)
* 49,705 of 103,012 prices were off the 0.25 grid by exactly 0.05.
* They were restored by a guarded, exactly reversible snap (`data/loader.py::restore_tick_precision`; amendment A1).
* **Test:** `test_data.py::test_restore_tick_precision_recovers_one_decimal_rounding`.

### DATA-04 — MEDIUM — MNQ→NQ seam (OPEN, disclosed)
* The holdout warm-up is MNQ Dec-26 and the evaluation bars are the NQ proxy. The gap at the seam is 273.25 pts
  over the weekend of 2026-11-20 to 11-22.
* The seam affects indicator warm-up only; signals and trades are confined to the window.
* Excluding the first holdout session: EMA strategies unchanged (0 trades in it); ICT_MTF −$1,427 instead of −$1,597.

### DATA-05 — HIGH — unadjusted roll inside the holdout (CONFIRMED in Phase N, disclosed)
* **Evidence:** `holdout_disclosure_diagnostics.json`. The proxy is an NQ1 *continuous* series. At
  2026-12-14 23:01 UTC (the session open, after a 61-minute gap) it jumps +216.75 pts (about 0.8%). That matches the
  Dec→Mar calendar spread in roll week before the 2026-12-18 expiry. It is not back-adjusted.
* **Impact:** two holdout trades were open across the jump: EMA_V5B −$448.50 and ICT_MTF −$341.50. Without them,
  EMA_V5B is still −$1,005.50 and ICT_MTF −$1,255.50, so the verdict does not change.
* **Fix for future work:** obtain the single-contract MNQ series, or back-adjust using the roll calendar
  (`data/rollover.py`, `test_data.py::test_back_adjust_removes_roll_gap`). This was **not** done after the fact,
  because changing holdout data after seeing results would be snooping.
* **Phase N confirmation** (`docs/phase_n/DATA05_ROLL_INVESTIGATION.md`):
  * The proxy equals raw NQ1 on 25,753 minutes.
  * NQ1 matches the Yahoo MNQZ26 contract through Dec 13 (median difference 0) and the genuine MNQZ26 export
    before the roll.
  * Yahoo MNQ=F rolled at 2026-12-14 16:31 UTC; NQ1 rolled at the 23:01 UTC session open.
  * Estimated H27 − Z26 spread: +272.6 pt.
  * Phase N uses only the genuine single-contract MNQ files.

### DATA-06 — MEDIUM — 2025 file provenance unverified (ACCEPTED)
* `MNQU25` passed validation but has no source record. It is used as exploratory only.

## Research findings

### RES-01 — HIGH — no demonstrated edge (the result)
* The holdout lost money for all three candidates; none met the §5 rule.
* The frozen EMA baselines also lost in 2025.
* No DEV result is significant after Holm adjustment.
* See `STRATEGY_RESULTS.md`. Anyone tempted to trade these strategies should read this first.

### RES-02 — MEDIUM — DEV overlaps the frozen file the V5 rules were built on
* So DEV results for the EMA family are in-sample, not independent evidence. They are reported as such.

### RES-03 — MEDIUM — short, single-regime sample
* About 9 weeks of DEV, 1 week of VAL and 4 weeks of holdout, all late 2026, plus one unverified 2025 file.

### RES-04 — MEDIUM — missing inputs
* There is no economic-calendar feed, so research runs record `news_policy="IGNORE"`.
* There are no ES or YM bars, so SMT_DIVERGENCE is blocked and was not run on substitute data.

### RES-05 — MEDIUM — no forward paper period
* Paper mode is verified on recorded-data replay only (`PAPER_TRADING_REPORT.md`).
* No real-time feed was connected; none is authorized or free at the required quality.

### RES-06 — MEDIUM — END_OF_DATA marks dominate some short-window results
* **Where:** `backtest/engine.py` (`end_policy="liquidate"`). The research suites include positions marked at the
  window's last close in net P&L. The `end_of_data_exits` count is reported, but the dollar amount is not shown
  separately.
* **Evidence:** in the trade files, ICT_MTF on VAL has one END_OF_DATA trade worth **+$1,458** out of +$1,645;
  ICT_MTF_NYAM on VAL, the same trade (+$608 total, −$850 without it). DEV ICT: +$234. Holdout ICT: −$6. The
  paper-parity run shows the same position still open in paper mode (`PAPER_TRADING_REPORT.md` §4).
* **Impact:** ICT's VAL figure looks far better than its closed trades (+$187). Screening was not affected:
  ICT_MTF passes the VAL criterion on closed trades alone, and the holdout verdict does not depend on it.
* **Fix (proposed, not applied):** report net P&L of closed trades and of END_OF_DATA marks separately in the suite
  tables. This was not changed after the holdout, so the pre-registered computation stays as it was.

## Safety properties verified

| Property | Evidence |
|---|---|
| Rejected or forged orders never reach execution | `test_risk_execution.py::test_rejected_or_forged_orders_never_reach_execution`, `::test_replay_and_expiry` |
| No martingale; size never grows after losses | `::test_martingale_prohibited` |
| Daily, weekly and trailing drawdown, consecutive-loss and trade-count limits | `::test_daily_weekly_drawdown_limits`, `::test_trailing_drawdown`, `::test_consecutive_losses_and_trade_count` |
| Risk config is immutable at runtime | `::test_config_is_immutable` |
| The AI assistant cannot change risk or strategies | `test_security.py::test_risk_bypass_attempts_fail`, `test_research.py::test_assistant_is_advisory_only` |
| No network imports outside an allowlist; no hard-coded secrets or live endpoints | `test_security.py::test_no_network_imports_outside_allowlist`, `::test_no_live_endpoints_or_hardcoded_secrets_in_source` |
| Journal tamper evidence; corrupted journal refuses resume | `test_risk_execution.py::test_backtest_end_to_end_and_journal_integrity`, `test_paper_reliability.py::test_corrupted_journal_refuses_resume` |
| Kill switch, stale feed and emergency stop | `test_paper_reliability.py::test_kill_switch_file_flattens_and_blocks`, `::test_stale_feed_blocks_new_entries`, `test_risk_execution.py::test_emergency_stop_blocks_and_needs_confirmation` |
| Originals unchanged | `reports/real/original_integrity.json`: 337 of 337 files UNCHANGED against the SHA-256 manifest |
