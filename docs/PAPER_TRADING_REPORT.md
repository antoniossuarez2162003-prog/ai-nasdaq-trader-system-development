# Paper trading report

**What was done:** the paper-trading engine was built and tested. Its output was then checked trade by trade against
the backtester on real recorded MNQ data.

**What was not done:** paper trading on a real-time feed (a forward period). No authorized, free, real-time feed of
the required quality was available, and connecting to a broker is out of scope (simulation only). So this report
shows that paper mode **trades the strategy that was backtested**. It says nothing about future profitability, which
`STRATEGY_RESULTS.md` addresses: none was demonstrated.

## 1. The engine (`src/nasdaq_trader/live/paper.py`)

* **Bar by bar, as a live feed delivers bars.** Every accepted bar is appended to `bars.log` *before* it is
  processed (event sourcing).
* **Same path as the backtest.**
  * Every signal goes through `RiskEngine.authorize`.
  * Every order needs a signed authorization that `SimBroker` verifies.
  * Fills use the same `FillModel` and `CostModel`.
* **Feed hygiene.**
  * Duplicate bars are ignored. Out-of-order, malformed and off-grid bars are rejected.
  * Unscheduled gaps are flagged.
  * The feed is marked STALE when no bar arrives within `stale_seconds` while the market is open. A stale feed
    blocks new entries.
* **Kill switch.** A `KILL_SWITCH` file in the run directory, or `kill()`, engages the emergency stop and flattens.
* **Reconciliation on every bar.** The engine compares its expected position with the broker's. A mismatch, such as
  an unexpected fill, triggers the emergency stop.
* **Crash recovery.** `PaperTrader.recover` verifies the hash-chained journal and refuses to start if it is
  corrupted. It then replays `bars.log` (skipping a torn final line) and compares the result with the last
  checkpoint.
* **Live mode is refused.** `assert_simulation_only()` runs at construction.

## 2. Defect found while writing this report (V2-02, HIGH, fixed)

Before this work, `PaperConfig` had two defaults that made paper mode a different strategy from the one backtested:

| Setting | Old default | Effect | New default |
|---|---|---|---|
| `decision_every_minutes` | 5 | Decisions only on minutes divisible by 5. A test strategy that fires at minute 7 took **0 of 57** backtested trades. | 1 |
| `buffer_days` | 12 | The strategy saw only the last 12 days. Long-memory indicators (the V5 family's 1H EMA200 needs about 9 sessions of hourly bars) differ from the backtest. | `None` (full history) |
| warm-up | none | — | `trade_from`: bars before it only warm up indicators |

The fix was written test-first:

| Test | What it proves |
|---|---|
| `test_paper_matches_backtest_for_one_minute_and_long_memory_strategies[strategy0]` (OffMinuteProbe) | A minute-7 strategy trades identically to the backtest |
| `test_paper_matches_backtest_for_one_minute_and_long_memory_strategies[strategy1]` (LongMemoryProbe) | A strategy that depends on the first bar ever seen trades identically |
| `test_rolling_buffer_changes_long_memory_signals` | With `buffer_days=0.5`, results diverge. This documents the approximation the old default made. |
| `test_history_before_trade_from_is_warm_up_only` | No orders before `trade_from` |

Performance: the frame is now a slice of a growing NumPy buffer with a cached index, instead of a DataFrame rebuilt
from tuples on every bar. The paper test file went from 61 s to 34 s.

## 3. Reliability tests (`tests/test_paper_reliability.py`, 14 tests)

Windows, Python 3.13, pandas 3.1.2: **14 passed** (`work/pytest_patch5.log`).

| Test | Property |
|---|---|
| test_paper_matches_backtest (+2 parametrized, above) | Paper equals backtest on the same bars |
| test_feed_hygiene | Duplicates, out-of-order, malformed and off-grid bars handled |
| test_stale_feed_blocks_new_entries, test_stale_state_rejects_signal | A stale feed blocks entries |
| test_kill_switch_file_flattens_and_blocks | The kill-switch file flattens the position and blocks new trades |
| test_unexpected_fill_triggers_emergency | A reconciliation mismatch triggers the emergency stop |
| test_strategy_exception_is_contained | A strategy crash never crashes risk or execution |
| test_crash_recovery_is_deterministic | Replay after a crash rebuilds an identical state |
| test_corrupted_journal_refuses_resume | A tampered journal refuses to resume |
| test_live_mode_refused | Live mode cannot be constructed |

## 4. Real-data parity (stage `paper-parity`, `reports/real/paper_parity_VAL.json`)

Setup:
* The VAL week (MNQ Dec-26, 2026-11-14 to 11-21), preceded by the same 21-day in-sample warm-up the research
  suites use.
* Bars fed one at a time through `PaperTrader` with `RESEARCH_1LOT` and `trade_from` set to the VAL start.
* The paper trades were compared with `evaluate_window` (the backtest) on signal time, entry time, entry price,
  exit time, exit price and net P&L.

Run on Windows, 2026-12-21, 4,472 s in total. Warm-up: 20,700 bars from 2026-10-25 22:01 to 11-13 22:00. VAL: 6,900
bars from 2026-11-15 23:01 to 11-20 22:00. Dataset MNQZ26_EXT, sha256 `70e497bc…`.

| Strategy | Paper closed trades | Backtest trades | Compared trade by trade | Identical | Paper net | Backtest net | Paper position at end | Journal |
|---|---|---|---|---|---|---|---|---|
| EMA_V5B | 38 | 38 | 38 | **yes** | +$234.50 | +$234.50 | flat | OK |
| EMA_V5C | 12 | 12 | 12 | **yes** | +$73.50 | +$73.50 | flat | OK |
| ICT_MTF | 9 | 10 | 9 | **yes** | +$187.00 | +$1,645.00 | short 1 | OK |

**The ICT_MTF difference is the end of the data, not a mismatch.**
* The backtest's 10th trade is an `END_OF_DATA` exit (exit reasons: 7 STOP, 2 TARGET, 1 END_OF_DATA). The
  backtester liquidates any open position at the last close of the window.
* The paper trader has no "end of data", so it still holds that position (`net_position = -1`).
* All 9 trades that actually closed are identical.
* The arithmetic: $1,645.00 − $187.00 = **$1,458.00**. That much of ICT_MTF's VAL result is a mark-to-market of
  one position still open when the week ended, not a realised exit. `STRATEGY_RESULTS.md` §3 discloses this.

Health at the end of every run: feed LIVE, journal chain OK, no emergency stop, status OK.

Run directories with each strategy's `bars.log` and `journal.jsonl` are in `reports/real/paper_VAL_<strategy>/`.

## 5. Conclusion

* The paper engine is reliable on recorded data: it recovers, halts and refuses as specified, and it trades the
  backtested strategy exactly.
* The next step, a forward paper period on a real-time feed, has **not** been run. The strategies that would be
  traded have no demonstrated edge (`DEPLOYMENT_READINESS.md`), so a forward period would test plumbing, not
  profitability.
