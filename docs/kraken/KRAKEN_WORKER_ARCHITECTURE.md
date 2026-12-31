# Kraken Perpetuals: Worker Architecture

Code: `kraken_perps/src/kraken_perps/dept/` (`workers.py`, `department.py`, `ledger.py`, `risk.py`, `estop.py`,
`paper.py`, `data.py`, `status.py`).

| Worker | Role | Task types | Reviewer |
|---|---|---|---|
| `kraken-market-data` | market_data | `validate_data` | kraken-audit |
| `kraken-funding` | funding | `analyse_funding`, `monitor_funding` | kraken-audit |
| `kraken-strategy` | strategy | `propose_hypotheses`, `preregister` | kraken-audit |
| `kraken-backtest` | backtest | `backtest`, `paper_update` | kraken-audit |
| `kraken-risk` | risk | `risk_review` | kraken-audit |
| `kraken-audit` | audit | `audit`, `review_task` | kraken-supervisor |
| `kraken-supervisor` | supervisor | `publish`, `review_task` (audit completeness only) | — |

## Behaviour common to all workers (`Worker.run_task`)

* It sends a heartbeat (BUSY, then IDLE).
* **Emergency stop:** when engaged, every task type except `validate_data` and `publish` is BLOCKED.
* **Error mapping:**
  * `Blocked` → BLOCKED (for example a data gap inside the study window);
  * `Permanent` or a ledger error → FAILED;
  * any other exception → retry until `max_attempts`.
* Outputs that matter are written once. Registrations and reports are opened with mode `"xb"`, so they are never
  overwritten.

## Not resident processes

Workers exist only while `tools/dept_daily.py` (scheduled task `KrakenPerpsDeptDaily`, 03:47 local) or a research
cycle is running. `KrakenDepartment.health()` reports NEVER_RAN, BUSY, IDLE_RECENT (26 h or less since the last
heartbeat) or STALE, always with the note "runs only during scheduled jobs; not a resident process".

**Defect found and fixed on 2026-12-31.** The PC status from the 17:48 UTC run shows kraken-audit and
kraken-supervisor as NEVER_RAN, although kraken-audit reviewed all three daily tasks. The cause: reviews and
supervision did not record heartbeats. `department.run_stage` now records a heartbeat for the supervisor when it
acts, and for the reviewer around each review. `test_status_contract_reports_only_real_state` checks that every
worker that acted shows IDLE_RECENT, and that the research-only workers that did not act (strategy, risk) stay
NEVER_RAN. The fix takes effect in the next scheduled daily run.
