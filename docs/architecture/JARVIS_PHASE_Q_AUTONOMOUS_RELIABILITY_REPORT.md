# JARVIS V2 Phase Q: Autonomous Worker Reliability and Integration Report

Date: 2027-01-01. Branch: `feature/kraken-perpetuals-engine`. `main` is untouched at `474f849`.

Simulation and research only. No live trading, no exchange or broker account, no paid service. The JARVIS bridge is
still disabled, and nothing wrote to the live `jarvis.db`. The locked MNQ holdout was not read.

## Summary

### What is true now

* **Kraken workers:** the seven Kraken workers have a real lifecycle:
  * start with health checks, then run, then shut down gracefully;
  * heartbeats, ownership leases, bounded retries and duplicate prevention;
  * crash detection and orphan recovery;
  * a validated message contract;
  * a supervisor scheduler that escalates to the owner.
* **Proven on the owner's PC:** this was tested with real captured data, on copies of the production state:
  * a normal run;
  * an immediate re-run (no duplicates);
  * a concurrent run, which was refused;
  * USB disconnected;
  * a real abrupt process death mid-task, which was recovered with the task completed exactly once.
* **Kraken research cycle:** one complete 8-stage cycle re-ran the frozen S2 study and reproduced the published
  report exactly: 4 tests × 12 fields, 0 mismatches.
* **NASDAQ research cycle:** a staged cycle (7 stages, independent review in a separate process) ran on the real MNQ
  data. It reproduced the JARVIS V2 run exactly, and the reviewer accepted it.
* **Defects:** both NASDAQ defects have documented root causes and regression tests. H19 and the published results
  are unchanged.
* **Command Centre:** it now shows actual worker states, queues, rejections, escalations and last-job results. It
  was verified against real status files.
* **Defects found by the operational test:** it found three real defects that unit tests had missed (stale task
  keys, no status after a failure, a misleading funding label). All three are fixed and have regression tests.

### What is not true, and is not claimed

* **No worker runs continuously.** Workers run only inside scheduled or manual jobs: they are *autonomous per run*,
  not resident services. This was kept deliberately (section 6).
* **Nothing is a profitable strategy.** Every hypothesis remains REJECTED: S1, S2, Phase N H01–H14 and JV2 H15–H19.
  No paper book other than the two benchmarks exists.
* **MNQ's stages are not workers.** Its stages are tools run by one script. It has no worker processes, and the
  dashboard says so.

---

## 1. Exact changes

### Kraken (`kraken_perps/`)

| File | Change |
|---|---|
| `dept/messages.py` (new) | Message contract. It has 8 kinds (task_assigned, review_requested, review_result, work_request, work_result, error_report, escalation, note), each with required sender roles, recipient and body keys. It rejects self-sends, broadcasts other than notes, owner-bound messages other than escalations, wrong roles, missing keys, chains longer than 3 and circular chains |
| `dept/ledger.py` | Adds worker lifecycle columns (run_id, started/stopped/health timestamps, health_json), task priority, a receipts table (acks, deduplicated), `recover_orphans`, `integrity()` (the 4 append-only triggers), `activity`, `worker_stats`, `dependencies`, `inbox`/`ack`, and a requeue cap (MAX_REQUEUES=2). Migrates old ledgers in place (ALTER TABLE ADD COLUMN; no rows touched) |
| `dept/proclock.py` (new) | Non-blocking OS file lock per state directory (`fcntl`/`msvcrt`). A second process gets `DepartmentBusy`. It never signals any process |
| `dept/scheduler.py` (new) | Supervisor scheduling: one safe action per task state, priority order, dependency failure propagation, stall detection, escalation (once per task, to the owner), `request_work` (refuses own-role, circular and over-long requests; records provenance), `report_result` |
| `dept/workers.py` | `start()` runs role-specific health checks, and a worker is online only if all pass. `stop()`; `NotOnline` guard on every task. Role checks: capture readable; state writable and rules hashable; Holm self-test; risk policy ≤ 1× and refuses > 1×; ledger append-only; no self-review route. Stale-feed blocking. `error_report` messages. The funding monitor now scores the last S2 decision time and says why z is undefined |
| `dept/department.py` | Lock on construction; `start()` detects crashes and recovers orphans; `shutdown()`; context manager. Honest `health()`: NEVER_RAN, ONLINE_IDLE, ONLINE_BUSY, OFFLINE, UNHEALTHY, CRASHED. Daily keys versioned (`daily:v2:`). `DAILY_MAX_DATA_AGE_H=48`, `HEARTBEAT_TIMEOUT_S=900` |
| `dept/status.py` | Status lists the task queue, review queue, failed assignments, rejected reviews (with the reviewer's reason) and escalations |
| `tools/dept_daily.py` | Logs the run ID, worker health and recovered orphans; supervisor escalation pass; shutdown **before** the status is written (no false "online"); the status is now written even when the job fails, with `last_job` |
| `tools/research_repro.py` (new) | Runs one complete 8-stage cycle in a new state directory and compares every published figure |
| `tools/crash_drill.py` (new) | Real abrupt death (`os._exit`) while a task is RUNNING. It refuses to run unless the state has a `THIS_IS_A_DRILL_COPY` marker |
| `tests/test_reliability.py` (new, 28 tests), `tests/legacy_ledger_ddl.sql`, `tests/test_dept.py` | see section 3 |

### NASDAQ (`src/`, `tools/`, `tests/`); no Kraken code

| File | Change |
|---|---|
| `src/nasdaq_trader/research/breakdown.py` (new) | Corrected volatility-regime lookup; `h19_window_diagnostics` (counts only) |
| `tools/jv2_defect_diag.py` (new) | Reproduces both defects on the real samples into a new directory. Refuses to write if the published results change during the run |
| `tools/mnq_research_cycle.py` (new) | Staged cycle: validate_data, regime, structure_ict, backtest, reproduce, independent_review, publish. Each stage has a UUID and hashed inputs and outputs in `stages.jsonl`. It stops at the first failure or rejection |
| `tools/mnq_status.py` | `--cycle` adds the last research cycle from its own stage log (MISSING if absent, never inferred) |
| `tests/test_jv2_defects.py` (4), `tests/test_mnq_cycle.py` (2), `tests/test_mnq_status.py` (+1) | regression tests |
| `docs/nasdaq/NASDAQ_JV2_DEFECTS_ROOT_CAUSE.md` (new), addendum to `NASDAQ_STRATEGY_RESULTS_JV2.md` | root causes; original text preserved |

Frozen files are unchanged: `hypotheses_jv2.py` and `tools/jv2_mnq_runs.py`. The `code_hashes_match_registration`
review check passed on the PC.

### Shared Command Centre (`jarvis_trading/`)

| File | Change |
|---|---|
| `contract.py` | `worker_summary` counts online (only ONLINE_*) and failed (UNHEALTHY, CRASHED). `department_health()` returns critical, warning or good from the document alone: emergency stop, contract problems, failed workers, status older than 26 h, market data older than 48 h, failed or rejected tasks, failed research cycle, failed last job |
| `dashboard.py` | Every worker state shown as itself; workers table with last start, stop and health check, checks passed, completed, failed, reviews and last error; queues; rejected reviews with the reason; escalations; last job. Global view lists all registered workers, failed assignments and the review queue. NASDAQ view shows the research cycle stages and the risk engine. The funding z-score shows its decision time or the stated reason |

The live JARVIS dashboard was not modified. The panel proposal (`jarvis_trading/proposals/`) is still unapplied.

### Evidence added to `docs/studies/`

* `S2_REPRO_Q3_20270101.json`
* `JV2_DEFECT_DIAG_20270101.json`
* `MNQ_CYCLE_Q4_20270101_{stages.jsonl,report.json,review.json}`

All are byte-identical to the PC outputs (SHA-256 checked) and contain no local paths.

---

## 2. Worker-by-worker status

Kraken has seven workers. Each must pass its health checks on start before it takes work, and each was exercised in
`test_reliability.py::test_lifecycle_all_seven_workers_health_checked_and_do_real_work` and on the PC.

| Worker | Role health checks (on start) | Real work verified | Lifecycle tested |
|---|---|---|---|
| kraken-market-data | capture root readable | validate_data (PC: 384 candles per symbol, 12 h old) | start, busy, crash (PC drill: BUSY when killed), recovered |
| kraken-funding | capture root readable | analyse_funding; monitor_funding (PC: XBT/ETH funding, z at the last decision) | start, stop, crash |
| kraken-strategy | state dir writable; rules module hashable | propose_hypotheses, preregister (write-once, tamper-detected) | start, stop, crash |
| kraken-backtest | Holm self-test | backtest (S2 re-run: 4 tests match the published report); paper_update (benchmarks) | start, stop, crash |
| kraken-risk | policy ≤ 1×; refuses > 1×; policy hash | risk_review (policy hash unchanged after crash recovery) | failed check → UNHEALTHY, gets no work |
| kraken-audit | ledger append-only triggers | reviews every task but its own; rejection stops the pipeline | start, stop, crash |
| kraken-supervisor | ledger append-only; no self-review route; never reviews research | publish (reviewed by audit); scheduling; escalation | restart resumes without repeating a stage |

### PC state

* **First copy:** on the first run of the Phase Q code against a copy of the production state, all seven started
  ONLINE_IDLE with health checks passed. All were OFFLINE after shutdown. The status said so (`last_job` exit 0).
* **Real crash drill:** the next start detected the 7 workers as crashed. Market-data was BUSY when it died. The
  ledger also recorded 5 "legacy record" notes for the pre-Phase Q workers that had heartbeats.

### MNQ

MNQ has **no workers**. Its research stages are tools run in order by `mnq_research_cycle.py`, with review in a
separate process. The status document reports `workers: []` with that note, and the dashboard shows it as such.

---

## 3. End-to-end results

### Tests (final commit, this container)

| Suite | Tests | Failures | Errors | Skipped | Before Phase Q |
|---|---|---|---|---|---|
| MNQ | 254 | 0 | 0 | 0 | 247 |
| Kraken | 139 | 0 | 0 | 0 | 110 |
| Shared | 17 | 0 | 0 | 0 | 12 |

`compileall` exit 0.

On the owner's PC, at commit 15437cf (before the Q9 fixes): MNQ exit 0 (414 s), Kraken exit 0, shared exit 0,
compileall exit 0. At `b2c2116` (the final code): MNQ exit 0 (349 s), Kraken exit 0, shared exit 0, compileall exit 0. The clone was
clean after the run. Logs are in the backup (section 10).

### Kraken research cycle (Q3): research only

* **What was run:** the frozen S2 rules on the DISCOVERY window S2 had already consumed. No new hypothesis, no
  tuning, the CONFIRMATION window untouched.
* **Stages:** all 8 APPROVED, attempt 1 each, 6 ledger events each:
  1. validate_data → market-data
  2. analyse_funding → funding
  3. propose_hypotheses → strategy
  4. preregister → strategy
  5. backtest → backtest
  6. risk_review → risk
  7. audit → audit, reviewed by the supervisor
  8. publish → supervisor, reviewed by audit
* **Messages:** 21, all through the contract. Audit passed (10/10 checks).
* **Comparison with the published report:** 4 tests × 12 fields (verdict, active days, net return base and stress,
  Sharpe, p raw, p Holm, max drawdown, fees, funding, max leverage, risk approval), **0 mismatches**. All REJECTED;
  `eligible_for_paper: []`.
* **Evidence:** `docs/studies/S2_REPRO_Q3_20270101.json`.

### NASDAQ research cycle (Q4): real data on the PC

* **Result:** 7/7 stages OK in 100.9 s.
* **Reproduction:** 0 mismatches, 10/10 trade files byte-identical.
* **Independent review:** 6/6 checks, RUN ACCEPTED AS VALID EVIDENCE.
* **Details:** `docs/nasdaq/NASDAQ_JV2_DEFECTS_ROOT_CAUSE.md`.

### Collaboration (Q5) and supervisor (Q7): tests on synthetic data

* **Message contract:** 11 violations rejected and nothing stored.
* **Inbox:** an interrupted worker resumes from its inbox without acknowledging twice.
* **Work requests:** carry provenance and get exactly one work_result. Self, circular and over-long requests are
  refused. A dependency cycle cannot be expressed.
* **Scheduling:** priority order holds, and a failed dependency propagates.
* **Supervisor limits:** it cannot approve its own output, change the risk policy or clear the emergency stop. The
  emergency stop has no reset, clear or release method.

---

## 4. Defects fixed

| # | Defect | Found by | Fix | Regression test |
|---|---|---|---|---|
| D1 | Workers could be reported online only because a module existed or a heartbeat was recent | Q2 review | Online only after passing health checks in a live run; OFFLINE after shutdown; CRASHED if silent without stopping | `test_lifecycle_*`, `test_missed_heartbeat_*`, `test_status_document_*` |
| D2 | A crash mid-task left the task RUNNING until its lease expired, and could double-run it | Q8 | `recover_orphans` on start; late results refused | `test_crash_mid_task_*`; PC drill |
| D3 | Two processes could run the department at once | Q8 | OS file lock | `test_second_process_*`; PC concurrent run |
| D4 | market-data reported a data block with an ad-hoc `data_quality_blocking` message. Under the new contract that send would have been rejected, so the worker would have raised a contract error instead of BLOCKED (found while writing the contract, not seen in production) | Q5 contract | `error_report` {blocking}; contract rejections are permanent | `test_invalid_data_blocks_*` |
| D5 | Paper books could update on a stale feed | Q8 | `max_age_hours` (48 h) blocks validate_data, so paper_update never runs | `test_stale_feed_blocks_daily_job_*` |
| D6 | **Same-day key collision.** The old code's 03:47 run created `daily:<day>:validate_data`; the new payload under the same key was refused, so every run that day failed | **Q9 on the PC** | Daily keys carry a contract version (`daily:v2:`). The idempotency guard is unchanged | `test_daily_runs_on_a_day_the_pre_phase_q_code_already_ran` |
| D7 | **No status after a failed job.** The dashboard kept showing the previous good run | **Q9 on the PC** | Status is always written after shutdown, with `last_job` {run_id, exit_code, error}; the dashboard warns on a failed job | `test_daily_job_writes_status_even_when_the_job_fails` |
| D8 | **Misleading funding label.** z was scored at the next midnight (the rule needs funding that does not exist yet), so it was nearly always null and shown as "funding data stale" | **Q6 check on real status** | Score the last decision time, with `z_note` giving the rule's reason when undefined. Frozen `s2.py` unchanged. Real data: XBT −0.46, ETH +0.65 at 2026-12-30 00:00 | `test_funding_monitor_reports_z_*`, `test_funding_z_shows_*` |
| D9 | Volatility breakdown all UNKNOWN (JV2 defect B) | JV2 review | Integer day number converted to a date key in a new library function; corrected labels from the preserved trade files | `test_defect_b_*` (3) |
| D10 | H19 no trades in 2025 (JV2 defect A) | JV2 review | Root cause documented (strategy logic + data calendar, not warm-up); H19 frozen, not changed | `test_defect_a_partial_session_dates_starve_frozen_h19` |
| D11 | Dashboard read worker stats from a `stats` key the real document does not have, and the test fixture shared the mistake | Q6 render of real status | Reads the real top-level fields; fixture made to match the real shape | `test_dashboard_distinguishes_every_worker_state_*` |

---

## 5. Defects remaining

| # | Item | Why it remains | Reproducible as |
|---|---|---|---|
| R1 | H19's definition treats non-full-RTH dates as gaps | It is frozen. A corrected definition may only be a new hypothesis on new forward data | `tools/jv2_defect_diag.py` → `dates_with_20_day_mean: 0` for 2025 |
| R2 | The 2025 MNQU25 export contains 11 stray weekend bars | Original data; never filled, dropped or altered | same output, `partial_dates` |
| R3 | The funding history has 4 breaks per symbol, reported as data issues | Real gaps in Kraken's public history, reported and never filled. They keep Kraken department health at "attention" | status `data.issues` |
| R4 | The Kraken `data.py` test coverage is 52% | Loading real capture trees is exercised on the PC runs, not in unit tests | `coverage` on `kraken_perps` |
| R5 | There is no continuously running worker process | By design (section 6); a resident service needs an owner decision | — |
| R6 | JARVIS-owned USB manifests show files "missing" because their paths are relative to another root | Not ours; 0 mismatches were found | `usb_verify_all.ps1` |

---

## 6. Actual scheduled and running processes

### What runs continuously (ours)

**Nothing.** No Phase Q component is a resident process. Checked on the PC with `Win32_Process`: every Python
process running is JARVIS-owned. They are listed below and were not touched.

### What runs on a schedule (ours; existing approved tasks, unchanged)

| Task | When (PC local time) | What | Resources (measured) |
|---|---|---|---|
| KrakenPerpsDailyCapture | daily 03:17 | public-endpoint capture, USB mirror | unchanged by Phase Q (capture code not modified) |
| KrakenPerpsDeptDaily | daily 03:47 | `dept_daily.py`: 7 workers start, run validate_data, monitor_funding and paper_update, then shut down; status written | first run on a migrated copy: 14 s wall, 4.9 s CPU, 60 MB peak. Immediate second run: 1.5 s wall, 27 MB peak. Other drill runs: 1–2.3 s, at most 27 MB |

### Production Kraken clone

* The clone used by both tasks was updated from `aed092c` to `d61283f`.
* The first scheduled run on the Phase Q code is 2 Jan 03:47 PC time.
* A check-in is scheduled for after it, to verify the real scheduled run.
* To restore: `git checkout aed092c` in the clone, plus the state backup
  (`KRAKEN_PERPS\phase_q_20270101\dept_state_backup`, verified identical: 9 files, SHA-256). Owner approval is
  needed before restoring.

### First scheduled runs on the Phase Q code (verified 2027-01-02 02:15 UTC)

Read on the PC, read-only: Task Scheduler, the two logs, `kraken_status.json` and the ledger (opened `mode=ro`).
Nothing was changed, so no restore is needed.

| Check | Result |
|---|---|
| Production clone | `d61283f`. Its `kraken_perps/` code is identical to the Phase Q head `6853761` |
| KrakenPerpsDailyCapture | ran 2 Jan 03:17:01 local (01:17Z); LastTaskResult 0; 0 missed; next 3 Jan 03:17 |
| Capture log | `end: failures=0 requests=10`; `2027-01-01 mirror: mirrored and verified 21 files`; 2026-12-16 to 2026-12-31 already mirrored |
| Captured days | 17 (2026-12-16 to 2027-01-01). Status: `days_captured` 17, `usb_verified_days` 17 |
| KrakenPerpsDeptDaily | ran 2 Jan 03:47:01 local (01:47Z); LastTaskResult 0; 0 missed; next 3 Jan 03:47 |
| Department log | run `54da284b`: 7 workers started ONLINE_IDLE; `recovered orphans []`; day 2027-01-02; supervisor `escalations=0 stalled=0`; `status written: exit=0`, 9 approved, 0 failed, blocked or rejected |
| `last_job` in `kraken_status.json` | present: `exit_code` 0, `error` null, finished 01:47:09Z (the pre-Phase-Q status had none) |
| Day tasks | `daily:v2:2027-01-02:validate_data`, `monitor_funding` and `paper_update`: all APPROVED at the first attempt |
| Workers after the job | all 7 OFFLINE, `health_checks_passed` true, last heartbeat 01:47:09Z, no last error |
| Crash notes | none. No orphans had to be recovered, so no legacy crash note appeared on this first run |
| Emergency stop | not engaged. JARVIS stop readable and not engaged; no department stop |

### What runs only when manually requested (ours)

* **Kraken:** `research_repro.py`, `crash_drill.py` (drill copies only), `study_s1.py`.
* **NASDAQ:** `mnq_research_cycle.py`, `jv2_defect_diag.py`, `mnq_status.py`.
* **Shared:** dashboard rendering.

### JARVIS-owned (observed, not ours, untouched)

Observed 2027-01-01 12:16 UTC with `Win32_Process` and `Get-ScheduledTask`, read-only. Counts are Python processes,
including launcher and child pairs.

* **Processes:**
  * `jarvis mcp serve` (2 + 2 from a JARVIS dev snapshot);
  * `model_relay_worker` (2);
  * `jarvis assignment run --keep-running` (2);
  * the JARVIS dashboard on port 8765 (2);
  * `collab_monitor` (2);
  * the JARVIS backup engine (1).
  * No Python process belongs to Kraken or NASDAQ.
* **Scheduled tasks:**
  * JarvisBackupGuardian: every 5 min, last result 2147946720 (theirs; not investigated);
  * JARVIS V2 Supervisor: next run 2 Jan 00:00;
  * JARVIS V2 Autonomous Supervisor: no next run.
* **Our tasks at that time:** KrakenPerpsDailyCapture and KrakenPerpsDeptDaily both Ready, last result 0, next
  runs 2 Jan 03:17 and 03:47.

---

## 7. Dashboard verification

* **Real status files:** rendered from the PC's own documents:
  * Kraken: the first copy run with the Phase Q code, 12:02 UTC;
  * NASDAQ: with the research cycle, 11:55 UTC.
* **Screenshots:** taken in Chromium at desktop and mobile widths and inspected.
* **What the real page shows:**
  * 7 workers "offline (not running)", each with last start, stop and health check at 12:02, checks passed, and
    real completed and review counts (audit 9 reviews; market-data, funding and backtest 3 each);
  * last job "completed (exit 0)" with the run ID;
  * 9 APPROVED tasks with all queues empty;
  * market data 12.0 h old;
  * Kraken department health "attention", giving the 4 funding breaks per symbol as the reason;
  * the NASDAQ research cycle, 7 stages OK, health "healthy", holdout locked, live trading PROHIBITED.
* **Every state, from fixtures:** a fixture page rendered every state: online idle, online busy, offline, failed
  health check, crashed, never ran. It also rendered each queue, a rejected review with its reason, an escalation,
  and department health "failing". That page is a test fixture, never published and never presented as real.
* **Not shown as real:** no simulated activity is shown as real. Paper equity is labelled SIMULATED; study results
  are labelled RESEARCH.

---

## 8. Recovery results

### On the owner's PC (real data; copies of production state)

Folders `KRAKEN_PERPS\phase_q_20270101` (first pass) and `phase_q_20270101_b` (second pass).

| Scenario | Result |
|---|---|
| Normal run (schema migration of the production ledger copy) | exit 0; 3 new tasks APPROVED; workers OFFLINE after; status written |
| Immediate second run | exit 0; **the same 3 task IDs**; no duplicate work |
| Two runs at once | second refused (`DepartmentBusy`, exit 1, no status written); first completed (exit 0) |
| USB not reachable | exit 0; status `usb_verified_days: null`, "USB mirror not reachable from this run" |
| Real abrupt death mid-task (`os._exit(9)` with validate_data RUNNING) | next run: 7 crashes detected, orphan recovered. The same task went RUNNING → QUEUED → RUNNING → APPROVED with attempts 2 and **completed once**. Audit triggers intact |
| First pass (old-key collision, D6) | all runs failed visibly (exit 1, logged). Fixed, then re-run as the second pass above |
| Production state | hashed before and after both passes: **unchanged** |

### In isolated tests (synthetic data)

| Scenario | Result |
|---|---|
| Missed heartbeat | worker shown CRASHED |
| Duplicate task | executed once |
| Invalid data | BLOCKED, with error_report and escalation |
| Stale feed | validate_data BLOCKED; paper books not updated |
| Reviewer rejection | pipeline stops; stays visible, with its reason in status and escalation; no report |
| Supervisor restart | resumes; no stage repeated |
| Lease expiry | requeued, then FAILED; escalated; late result refused |
| Bounded retries | attempts capped at 3; requeue cap 2 |
| Emergency stop with an unreadable `jarvis.db` | fails closed: analyse_funding BLOCKED |
| Computer restart | same mechanism as the abrupt death (lock released by the OS; orphan recovery on start) |

---

## 9. Commits

All on `feature/kraken-perpetuals-engine`, pushed, with no history rewrite. `main` is at `474f849` locally and on the
remote.

| Commit | Area | Subject |
|---|---|---|
| dce52f9 | Kraken | worker lifecycle, message contract, supervisor scheduler, crash recovery |
| d6e6b4e | Kraken | Q3 end-to-end research cycle reproduces published S2 exactly |
| cad8111 | NASDAQ | root causes and regression tests for JV2 defects A and B |
| 1695c81 | NASDAQ | staged MNQ research cycle with fail-stop logging and separate-process review |
| 565c7b7 | Kraken | status lists queue, review queue, failures, rejections, escalations |
| 8607971 | Shared | Command Centre: actual worker states, queues and department health |
| 11ce94c | NASDAQ | status carries the last research cycle from its stage log |
| 15437cf | NASDAQ | keep phase_n_runs' import-time output folder inside the new run directory |
| 6d7f430 | Kraken | Q9 fixes: versioned daily keys, status always written, crash drill |
| eb98ba1 | Shared | show the last job result and warn on a failed job |
| 3809906 | Kraken | funding monitor scores the last S2 decision time and states why z is undefined |
| d61283f | Shared | show the S2 z-score with its decision time or the stated reason |
| 5517576 | NASDAQ | Q4 docs: defect root causes on real data, cycle evidence |
| b2c2116 | docs | this report, sections 1–9 and 11–12 (the commit backed up to USB) |

One more commit follows the table: this report's section 10 (USB verification).

Kraken and NASDAQ changes are in separate commits. No NASDAQ file imports or names `kraken_perps`.

---

## 10. USB verification

Destination: USB `E:\JARVIS_NASDAQ_PRESERVE\PHASE_Q_20270101`. This is a new folder; nothing existing was
overwritten or deleted.

### How the backup was made

* The script (`usb_backup_phase_q.py`, copied into the backup's `scripts/`) refuses to run if the destination or
  its staging folder already exists.
* It copies into `PHASE_Q_20270101.INCOMPLETE`. For each file it takes the source SHA-256 before the copy, hashes
  the copy, and hashes the source again afterwards.
* It then re-reads every file listed in `SHA256SUMS` from the USB, checks that the folder holds no unlisted files,
  and runs `git bundle verify` with a check of the bundle's heads.
* It renames the folder to its final name and writes `VERIFIED.txt` only if every check passes.

### What is in the backup (129 files, 2,465,941 bytes, plus `SHA256SUMS` and `MANIFEST.json`)

| Folder | Files | Contents |
|---|---|---|
| `code/` | 2 | git bundle of `feature/kraken-perpetuals-engine` at `b2c2116` and `origin/main` at `474f849`; zip of the exact tree at `b2c2116` |
| `docs/` | 13 | this report as of `b2c2116`, the defects root cause, the JV2 results with addendum, the autonomy policy, and `docs/studies/` (S2 reproduction, JV2 defect diagnostic, MNQ cycle stages, report and review) |
| `evidence/nasdaq_phase_q_20270101/` | 27 | PC test JUnit files (commit 15437cf), defect diagnostic, MNQ research cycle (stage log, reproduced run, review), NASDAQ status, run log |
| `evidence/nasdaq_final_tests_20270101/` | 4 | PC test run at `b2c2116`: MNQ exit 0 (349 s), Kraken exit 0, shared exit 0, compileall exit 0; the clone was still clean after the run |
| `evidence/kraken_phase_q_20270101/` | 36 | first operational pass (the failed runs that exposed D6), the verified production state backup and its SHA-256 list |
| `evidence/kraken_phase_q_20270101_b/` | 42 | second pass: logs, the five status documents, drill and state copies, inspection script |
| `scripts/` | 5 | the PowerShell drivers and the backup script |

### Verification results

| Check | Result |
|---|---|
| Backup script (`VERIFIED.txt`, 2027-01-01 12:25:49 UTC) | 129 of 129 files verified, **0 mismatches**; `git bundle verify` OK; bundle heads `b2c2116…` (branch) and `474f849…` (`origin/main`) |
| `SHA256SUMS` SHA-256 | `77afa87920749a8a4f344b1bf46a327c82f3cc7bc535ae5dbd527a0ae0aaff0d` |
| Independent re-check (separate process, `usb_verify_phase_q.py`) | 129 listed, 0 missing or different; bundle cloned into a temporary folder: HEAD `b2c2116219fb…`, `git fsck --full` exit 0, 255 tracked files, identical to the 255 files in the zip; no `.INCOMPLETE` folder left behind |

### Restoring and limits

* **Restore:** `git clone -b feature/kraken-perpetuals-engine <bundle>`. The bundle has no `HEAD` ref, so a plain
  clone checks nothing out. The first re-check failed for exactly that reason before the branch was named.
* **Later commits:** the backup holds this report as of `b2c2116`, without this section. This section and any later
  commits are on the remote branch.
* **Not included:** raw market data, because it already has its own verified copies (the capture mirror on the same
  USB and the MNQ preservation folders).

---

## 11. Blockers

* **No paid data and no account:**
  * MNQ forward data needs the owner's no-cost export. No exact-contract MNQ feed is free.
  * Kraken uses public endpoints only.
* **Nothing to paper-trade:** there is no candidate strategy, so there is nothing to paper-trade beyond the two
  benchmarks.
* **Owner decisions pending:**
  * a resident worker service, if wanted;
  * enabling the bridge (decision so far: keep it disabled);
  * applying the JARVIS dashboard panel;
  * merging to `main`.
* **Deferred verification:** the first scheduled run on the Phase Q code (2 Jan 03:47) has not happened yet. A
  check-in is scheduled.

---

## 12. Next phase

1. **Verify the scheduled run:** confirm the 2 Jan scheduled run (exit 0, `daily:v2` tasks, workers OFFLINE, 17
   capture days). After that, keep a 7-day record of scheduled runs (exit codes, durations, memory) as the
   operational baseline.
2. **Kraken forward data:** once the capture covers a full new window (after 2026-12-16), run the CONFIRMATION
   protocol only for a newly pre-registered hypothesis. S1 and S2 stay rejected.
3. **NASDAQ:**
   * If a corrected H19 is wanted, pre-register it as a new hypothesis that skips non-full-RTH dates.
   * Test it only on new forward MNQ data from the owner's export.
4. **Decide on resident operation:** the owner decides whether any worker should be a resident service. If so:
   * document its CPU, memory and network budget and its approval boundary first;
   * keep the bridge disabled unless separately approved.
