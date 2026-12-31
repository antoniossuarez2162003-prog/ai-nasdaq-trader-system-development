# Kraken Perpetuals: Test Report

Only results from test runs that actually happened are listed. Command:
`cd kraken_perps && PYTHONPATH=src python -m pytest -q -p no:cacheprovider --junitxml <file>`.

## Run 1: Linux development container, 2026-12-31, after commit 74053d6 (JUnit)

**110 tests, 0 failures, 0 errors, 0 skipped (4.5 s).**

| File | Tests | Covers |
|---|---|---|
| test_public_client.py | 22 | public endpoints only; host allow-list; rate limiting; no private calls |
| test_dept.py | 30 | ledger (idempotency, roles, dependencies, leases, append-only), risk policy (1x ceiling, override words), emergency stop (file + JARVIS read-only, fail closed), partial fills, spread and leverage, simulator emergency stop, funding merge, S2 prefix invariance and guard, all 7 workers, 8-stage loop end to end, tamper detection, stage skip refused, emergency stop blocks research, data gap blocks, paper books (benchmark only, no repaint, write-once), status contract (including the heartbeats of the reviewer and supervisor) |
| test_limit_orders.py | 11 | post-only, regular, cancel/replace, expiry, maker rebate, trade-through fills |
| test_sim.py | 11 | fees, funding, margin, liquidation, daily-loss and drawdown kill switches |
| test_capture.py / test_daily_capture.py | 9 / 5 | write-once day folders, manifests, SHA-256, USB mirror verification |
| test_research_s1.py | 8 | S1 rules causal; Holm; bootstrap |
| test_contracts.py | 6 | specs taken from live instruments, not hard-coded |
| test_fees.py | 4 | fee schedules from the public endpoint |
| test_isolation.py | 4 | no `nasdaq_trader` import; no private-API terms; no credentials |

## Run 2: Windows PC (owner's machine)

Started on 2026-12-31 at commit f9956d8 (log `pc_tests_20261231.txt`, JUnit `pc_*.xml` in the JV2 folder). When this report was committed it had **not finished**: the PC was also running JARVIS's own test suite, and the run was left alone. **No PC result is claimed here.** The earlier PC runs of the shared suite (12 passed) and of the JV2 tools are reported in the results docs.

## Operational checks (real systems, not unit tests)

* Daily capture task: ran 2026-12-31, result 0, 15 of 15 days USB-verified.
* Daily department job (manual run 2026-12-31 17:48 UTC): exit 0, 3 tasks APPROVED, data 360 candles per symbol
  with 0 gaps, 4 funding breaks reported, emergency stop not engaged, JARVIS readable.
* Bridge self-test against the real JARVIS `TaskStore(":memory:")`: 8/8 checks; `jarvis.db` unchanged.
