# NASDAQ (MNQ) Test Report

Only results from test runs that actually happened are listed. Command:
`PYTHONPATH=src python -m pytest -q -p no:cacheprovider tests --junitxml <file>`.

## Run 1: Linux development container, 2026-12-31, after commit f9956d8 (JUnit)

**247 tests, 0 failures, 0 errors, 0 skipped (128.9 s).** The baseline before JARVIS V2 was 234/0/0/0. The 13
new tests are:

| File | Tests | Covers |
|---|---|---|
| test_intelligence.py (new) | 5 | setup report identical when the future is replaced with garbage (no look-ahead); `explain_at` equals `explain` on the prefix; never authorises; no-trade outside RTH, in the first 5 minutes and with insufficient history; sweep detection drives the for/against factors |
| test_hypotheses_jv2.py (new) | 6 | H15–H19 prefix-invariant and well-formed (5); new IDs do not reuse the rejected H01–H14 |
| test_mnq_status.py (new) | 2 | status shows no fake workers or paper; holdout locked; JV2 results and review read correctly |
| existing 234 tests | 234 | unchanged and still passing (data, engines, risk and execution signing, prop compliance, quarantine, holdout warm-up, Phase N, security, paper reliability, …) |

## Run 2: Windows PC (owner's machine)

Started on 2026-12-31 at commit f9956d8 (log `pc_tests_20261231.txt`, JUnit `pc_*.xml` in the JV2 folder). When this report was committed it had **not finished**: the PC was also running JARVIS's own test suite, and the run was left alone. **No PC result is claimed here.** The earlier PC runs of the shared suite (12 passed) and of the JV2 tools are reported in the results docs.

## Other verification

* Compile check: `python -m compileall src tools` passed.
* JV2 real-data run: exit 0. Independent review 6/6 PASS; its negative test (an exit moved into the holdout)
  produced RUN REJECTED.
