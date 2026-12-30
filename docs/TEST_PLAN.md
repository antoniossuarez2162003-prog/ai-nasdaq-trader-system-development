# Test Plan — AI NASDAQ TRADER v2.0

The rule is that a component counts as working only when a test shows it. Results below are actual runs.

## 1. How to run

```
pip install -e .[dev]        # or: set PYTHONPATH=src
python -m pytest             # 156 tests
python -m pytest -W error::pandas.errors.Pandas4Warning   # pandas >= 3.1: no deprecated API use
ruff check src tests tools
python tools/run_legacy_tests.py          # original project's own suites, on screened copies
python tools/real_data_runs.py <stage>    # real-data stages (research machine only)
```

## 2. Unit and integration suites (`tests/`)

Counts are collected test cases, with parametrized cases counted separately (156 in total).

Latest full run on the research machine (Windows, Python 3.13, pandas 3.1.2), 2026-12-21: **156 passed in 210.5 s**
with `-W error::pandas.errors.Pandas4Warning`, and nothing on stderr. The integrity check run at the same time reported
337 of 337 original files UNCHANGED (`reports/real/original_integrity.json`).

| File | Tests | What it proves |
|---|---|---|
| test_data.py | 26 | ET sessions across DST, trading date rolls at 18:00 ET, gap classification, resampling matches a manual calculation and is prefix-invariant, `align_to` never uses future bars, legacy resample replicated, loader strict parsing, validation catches errors/outliers, third-Friday roll and front-month check, back-adjust, exact writer round trip, tick-precision restore |
| test_engines.py | 20 | swings/structure equal the original code; prefix invariance (no repainting); swing confirmation lag; FVG/OB known only after creation; PDH and opening range causal; regime causal; bias on a random walk shows no fabricated skill but learns a planted signal; news blackout; text sanitising |
| test_strategies_baseline.py | 7 | V5 faithful port equals the original exactly; faithful has look-ahead, causal does not; ICT faithful equals the original loop; ICT causal prefix-invariant; NY-AM filter is a subset |
| test_strategies_library.py | 26 | 12 library strategies: well-formed signals, prefix invariance, some fire on data, SMT blocked without a second instrument, emit diagnostics account for every candidate |
| test_risk_execution.py | 35 | sizing includes costs; stop validation (wrong side, equal to reference, too tight/wide); daily/weekly/trailing drawdown; budget caps size; loss streak and trade-count limits; **martingale prohibited**; emergency stop needs confirmation; news blackout; immutable config; profiles valid; **rejected or forged orders never reach execution**; replay/expiry; fills (target trade-through, gap stops, stop-first, limit touch, stop entry slip, partials, latency, seeded rejects); flatten and reconcile; backtest end-to-end with journal integrity; empty window; **parity with the original backtester**; signed slippage |
| test_stats.py | 7 | metrics and drawdown match hand calculations; Holm/BH known values; bootstrap CI coverage and p-values; deflated Sharpe penalises trials; Monte Carlo shapes; cost stress monotone |
| test_research.py | 7 | features causal; scorer learns a planted relationship and refuses with too little data; a complex model is used only if it beats a simple one; evaluate_window and walk-forward; suite applies multiple-testing correction; AI assistant is advisory only |
| test_holdout_warmup.py | 5 | warm-up bars come only from before the window, window bars only from the evaluation source; length respected; column mismatch, missing warm-up and empty window all raise |
| test_paper_reliability.py | 14 | paper trading equals the backtest on the same bars, including a strategy that fires off the 5-minute grid and one that needs the full history; a rolling buffer is shown to change long-memory signals; bars before `trade_from` only warm up; feed hygiene; stale feed and stale state block entries; kill-switch file flattens and blocks; unexpected fill triggers emergency; strategy exceptions contained; deterministic crash recovery; corrupted journal refuses resume; **live mode refused** |
| test_security.py | 7 | simulation flag and env vars cannot enable live; no network imports outside an allowlist; no live endpoints or hard-coded secrets in source; redaction; secrets only from the environment; untrusted text neutralised; risk-bypass attempts fail |
| test_cli_dashboard.py | 2 | CLI end to end; dashboard renders with no data |

## 3. Real-data verification stages (`tools/real_data_runs.py`)

| Stage | Check | Result |
|---|---|---|
| integrity | re-hash 337 original files against the manifest | UNCHANGED |
| validate | grid, OHLC consistency, monotonic time, duplicates, gaps, outliers for 4 datasets | all pass (NQ proxy after the A1 repair) |
| parity | v2 port = verbatim legacy copy = original on real data | V5 363, V5B 337, V5C 87 signals; ICT 26 = 26 |
| frozen | reproduce published frozen V5B/V5C figures | exact at RR2 and RR3; V5 differs by 1 trade (explained, BASELINE_AUDIT) |
| impact | cost of removing look-ahead and adding commission | see BACKTEST_REPORT |
| dev / val / exploratory | per-strategy suites with CIs, 10k MC, walk-forward, stress | see STRATEGY_RESULTS |
| screening | pre-registered screen | candidates EMA_V5B, EMA_V5C, ICT_MTF |
| holdout-dryrun | holdout code path on VAL; must reproduce the VAL suite | 38/12/10 trades, identical to the VAL suite |
| holdout | one evaluation, lock file | no candidate accepted: no demonstrated edge (STRATEGY_RESULTS §5) |
| paper-parity | VAL + warm-up fed bar by bar through `PaperTrader`; trades compared with the backtest | V5B 38 = 38 and V5C 12 = 12 identical; ICT 9 closed trades identical (10th is the backtest's END_OF_DATA mark, still open in paper) |

## 4. Regression found by tests or dry runs

| Defect | Found by | Test now guarding it |
|---|---|---|
| writer truncated prices to 6 significant digits | round-trip test | test_writer_roundtrip_exact |
| favourable slippage counted as adverse and tripped the halt | real-data run | test_slippage_is_signed_and_improvement_does_not_halt |
| backtest on an empty window raised IndexError | holdout dry run | test_backtest_on_empty_window_returns_empty_result |
| holdout window started cold (EMA200 not formed, 0 trades) | holdout dry run | test_missing_warmup_is_an_error_not_a_silent_cold_start + dry-run reproduction |
| stop equal to the reference price | V5 one-trade gap analysis | test_stop_validation[STOP_ON_WRONG_SIDE] |
| paper trader decided every 5 minutes and kept a 12-day buffer (0 of 57 trades for a minute-7 strategy) | writing the paper report | test_paper_matches_backtest_for_one_minute_and_long_memory_strategies, test_rolling_buffer_changes_long_memory_signals, test_history_before_trade_from_is_warm_up_only |
| 65 pandas 4 deprecation warnings | Windows test run (pandas 3.1.2) | full suite with `-W error::pandas.errors.Pandas4Warning` |

## 5. Not covered (limits of this plan)

* No live broker integration test: there is no live broker by design.
* No real news calendar: the blackout logic is tested on fixtures only.
* No ES/YM data, so SMT divergence is tested on synthetic bars only.
* No multi-week forward paper-trading period on live data has been run (PAPER_TRADING_REPORT).
