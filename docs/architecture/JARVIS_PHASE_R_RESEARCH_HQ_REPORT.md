# JARVIS V2 Phase R: Unified Research HQ Integration Report

Date: 2027-01-02. Branch: `feature/phase-r-research-hq` (from the Phase Q head `6853761`). `main` is untouched at
`474f849`.

Research and paper simulation only. No live orders, no broker or exchange credentials, no paid service. The risk
limits and the emergency stop are unchanged. The locked MNQ holdout was not read. Nothing was written to the live
`jarvis.db`.

## Summary

### What is true now

* **One Research HQ coordinates both departments.** It runs as 7 worker processes plus a supervisor. Its own task
  store (`hq.db`) keeps a registry, a task lifecycle with leases and heartbeats, independent review, an approval inbox
  and an append-only audit.
  * The AI NASDAQ Trader department has 4 HQ workers that run the real MNQ research stages.
  * The Kraken Perpetuals department is driven through an adapter, and its own 7 workers are mirrored read-only from
    its status and ledger.
  * The two trading engines stay separate: Phase R changed no file under `kraken_perps/`.
* **A real daily cycle completed on the owner's PC** (run 2, on copies of the production Kraken data). All 12 tasks
  were approved, each by a different worker, with the checks recorded:
  * the MNQ backtest reproduced the published JARVIS V2 run, and the independent review (separate process) accepted it;
  * the Kraken S2 study reproduced the published report with 0 mismatches, on data the PC downloaded itself. Its 10
    candle parts are byte-identical to the study's.
  * Production Kraken folders were hashed before and after: unchanged.
* **Run 1 found four real defects** (three escalated by HQ, one seen in the test runs). All four are fixed, each with a
  regression test that fails on the old code (section 4).
* **Tests:** all three suites pass locally and on the PC at the final head (section 5). The recovery tests (worker
  crash, network failure, stale or corrupt data, review rejection, supervisor restart and more) pass on Windows.
* **The Command Centre page shows the real state:** the 17 registry entries, the 12 tasks with their reviews, and the
  approvals. Live trading shows as PROHIBITED (section 6).
* **Both departments are in the live JARVIS registry** (owner approval `appr-782caf49fe77`, given on 2027-01-02).
  * 15 agents were added through JARVIS's own classes, all suspended, with no effective permissions.
  * A verified backup was taken first, on the PC and on the USB.
  * The audit chain verifies, and JARVIS's own agents are unchanged (section 7).
* **The HQ daily cycle is scheduled** as `JarvisResearchHQDaily`, daily at 04:23 PC time (owner approval
  `appr-4b4cc92db554`). A hand-started test run of the scheduled wrapper completed 12/12 approved with exit 0
  (section 8).

### What is not true yet

* **The first scheduled HQ cycle** runs on 3 Jan at 04:23 PC time (02:23Z). Until it has run, only hand-started
  cycles are evidenced.
* **The registered agents are suspended.** JARVIS lists them but will not dispatch to them. Activating any of them is
  a separate owner decision.
* **HQ workers are not resident services.** They run only during a cycle or a manual run, and the page says so.
* **ChatGPT and Claude are not connected by API.** The collaboration relay is manual (prepare, submit, review) and is
  shown as "not connected".

## 1. Acceptance criteria

| # | Criterion | Status | Evidence |
|---|---|---|---|
| 1 | Phase Q baseline verified | Done | Local suites at `6853761`: MNQ 254/0, Kraken 139/0, shared 17/0. PC capture: 16 days, checksums OK. Phase Q USB: 129/129 files verified. First scheduled runs on the Phase Q code: both exit 0 (section 8) |
| 2 | Both departments in the real JARVIS registry | Done | 15 agents in the live `jarvis.db` (suspended, no effective permissions), applied 2027-01-02 09:37Z with owner approval `appr-782caf49fe77`; verified with JARVIS's own classes (section 7) |
| 3 | Workers exchange structured tasks | Done | Tasks, claims, leases and reviews in `hq.db`. Tests: `test_workers_communicate_through_task_system` and `test_no_self_review_and_correction_loop`. PC run 2: 12 tasks, each reviewed by another worker |
| 4 | The dashboard shows real state | Done | `test_dashboard_values_match_backend`. PC page screenshots (section 6) |
| 5 | The daily workflow completes | Done | PC run 2 and the scheduled wrapper's test run: 12/12 approved, exit 0. Scheduled daily as `JarvisResearchHQDaily` (section 8) |
| 6 | Recovery tests pass | Done | 19 recovery and safety tests in `test_hq.py`, passing locally and on Windows (section 5) |
| 7 | Backed up and checksum-verified | Done | USB folders `PHASE_R_20270102` (991/991) and `PHASE_R_20270102_ADDENDUM` (1001/1001): every file verified with two tools, and both git bundles clone and pass fsck (section 9) |
| 8 | No live trading possible | Done | `test_no_live_order_can_be_created`, `safety.prohibit`; no credential or order endpoint in the HQ code; the emergency stop fails closed |

## 2. Architecture (as built)

* **Store:** `hq.db` (SQLite WAL) holds:
  * workers;
  * tasks, with states QUEUED → ASSIGNED → RUNNING → COMPLETED → UNDER_REVIEW → APPROVED or REJECTED, plus FAILED,
    BLOCKED and CANCELLED;
  * claims with tokens, leases, attempts, messages, approvals, and an append-only event log enforced by triggers.
* **Workers** (`hq_worker.py`): one process each. Each runs its health checks before taking work. A heartbeat thread on
  its own connection renews the lease, so a slow but healthy task is never taken away. The runtime cap cancels the
  task, not the worker.
* **Supervisor** (`hq_daily.py`):
  * takes a process lock, so a second supervisor is refused;
  * registers the workers and submits the day's idempotent task graph (keys `hq:v1:<day>:<type>`);
  * starts the workers and waits until each has run its start-up checks;
  * assigns work respecting dependencies and soft ordering, and restarts dead workers (at most 2 each);
  * cancels tasks still open at the deadline;
  * stops the workers before writing the status, so nothing is shown online that is not running.
* **Review:** every task type has a reviewer role that is not its owner. Reviewers recheck the output file's SHA-256,
  so a result changed after the task finished is rejected.
* **Departments:**
  * *NASDAQ:* `tools/mnq_stage.py` stages validate, context, backtest (+ exact reproduction of the published run),
    review (separate process) and collect. MNQ data comes only from `PHASE_N_ROOT`, and the locked holdout is checked
    to be absent.
  * *Kraken:* `jarvis_trading/tools/adapters/kraken_adapter.py` runs integrity, collect, daily and repro through the
    department's own tools. Outcomes map to exit codes: 0 OK, 3 BLOCKED, 75 TRANSIENT (retried), otherwise FAILED.
* **Safety:**
  * The emergency stop is read from the HQ file, the department stop files and JARVIS's own `emergency_stop` table
    (read-only). It fails closed.
  * Prohibited actions raise an error.
  * Approval categories: risk_config_change, credentialed_data_provider, live_trading, paid_service,
    production_deployment, protected_database_change and strategy_promotion. Only the owner can decide, by confirming
    the request's hash, and each approval can be used once.

## 3. Real runs on the PC

Both runs worked on copies: of the production Kraken capture (337 files) and department state (9 files), which were
verified identical before the run. The production folders were hashed before and after.

### Run 1: `run_20270102` (code `48ad7b8`)

* Suites: MNQ 258/0, Kraken 139/0. Shared: 37 passed, 10 failed (Windows-only).
* Cycle `daily:2027-01-01`: 9 approved, 3 failed and escalated to the owner. HQ stopped the affected work and did not
  skip it silently.
* Production unchanged: capture True, dept_state True.
* The causes, with fixes, are in section 4.

### Run 2: `run_20270102b` (code `06105e4`, then final head `ddaf1e2` for the suite rerun and page)

* LF checkout (`core.autocrlf=false`): 0 Python files with CRLF.
* **S2 study dataset** (public Kraken endpoints, same commands and ranges as the study):
  * 20 files downloaded;
  * 10/10 candle parts byte-identical to the published study's dataset;
  * funding and instrument snapshots differ by design, because they grow over time.
* **Suites:** MNQ 259/0 (346 s), Kraken 139/0, shared 49/0. At the final head `ddaf1e2`: shared 51/0, and compileall
  OK.
* **Cycle `daily:2027-01-02`:** COMPLETED, exit 0, 88 s. Every task was approved at its first attempt:

| Task | Worker → reviewer | Checks passed |
|---|---|---|
| ops.worker_health | hq-ops → hq-auditor | every_process_worker_listed, counts_consistent |
| kraken.data_integrity | hq-kraken-gateway → hq-auditor | no_bad_parts, no_integrity_problems, has_completed_days |
| kraken.collect | hq-kraken-gateway → hq-auditor | exit_code_0, no_failed_requests |
| kraken.daily | hq-kraken-gateway → hq-auditor | status_file_present, status_contract_valid, simulation_only, last_job_exit_0, no_failed_kraken_tasks, no_worker_online_after_job |
| kraken.research_repro | hq-kraken-gateway → hq-auditor | reproduced, zero_mismatches, audit_passed, comparison_unchanged |
| mnq.collect | nasdaq-data → nasdaq-review | new_files_listed |
| mnq.validate_data | nasdaq-data → nasdaq-review | 9 checks: per sample monotonic, no duplicates, UTC, no bar in the locked holdout; two samples |
| mnq.context | nasdaq-research → nasdaq-review | advisory_only, has_regime, has_structure |
| mnq.backtest | nasdaq-backtest → nasdaq-review | independent review (separate process): registered_before_run, code_hashes_match_registration, trades_inside_windows_no_holdout, statistics_recomputed, verdicts_follow_rule, no_unearned_candidate |
| mnq.status | nasdaq-data → nasdaq-review | status_contract_valid, simulation_only, live_trading_prohibited |
| ops.store_outputs | hq-ops → hq-auditor | archive_present, sums_present, every_file_verified, count_matches |
| ops.daily_summary | hq-ops → hq-auditor | summary_matches_store, lists_every_task |

* **Research results** were unchanged from the published ones and were not tuned:
  * *MNQ:* H15 to H19 are all REJECTED under the registered pass rule, with 10/10 trade files byte-identical to the
    published run. No strategy was promoted.
  * *Kraken:* S2 was reproduced exactly. The HQ requests a strategy_promotion approval only when the reproduced report
    makes a candidate eligible, and none was.
* **After the run:** all 17 registry entries are OFFLINE. Production is unchanged (capture True, dept_state True).

## 4. Defects found by the real runs, and fixes

| # | Found in | Symptom | Cause | Fix (commit) | Regression test |
|---|---|---|---|---|---|
| D1 | Run 1, kraken.daily | `Invalid isoformat string: '1798847620.3…'` after a successful department job | The mirror parsed Kraken ledger event times as ISO text. The real ledger stores REAL epoch seconds, and the test stub used text | `_iso_to_ts` accepts epoch numbers, and the stub uses the ledger's column types (`81c9fd1`) | `test_full_daily_cycle_both_departments` fails on the old code, as on the PC |
| D2 | Run 1, kraken.research_repro | `ValueError: no candles`, FAILED twice | Config error: study data pointed at the daily capture (Dec 16 onwards). The S2 study used a separate Jan–Aug 2026 dataset | PC config points at the S2 dataset, downloaded and hash-checked on the PC. A missing study period is now BLOCKED with a reason, and not retried (`81c9fd1`) | `test_missing_study_data_blocks_repro_with_reason` |
| D3 | Run 1, mnq.backtest | 4 code-hash mismatches, 10/10 trade files identical | The Windows clone inherited `core.autocrlf=true` (system config), which converted LF to CRLF | LF checkout on the PC. The check stays strict, and the reason now names the CRLF files (`eeb85d5`) | `tests/test_mnq_stage.py::test_reproduce_names_crlf_checkout_as_the_cause` |
| D4 | Run 1, shared suite on Windows | 10 failures: ops.worker_health REJECTED and the cycle blocked | Workers start slower on Windows. The health report was made before every worker had started, and the reviewer expected all of them | The supervisor waits, within the role grace period, for the start-up checks. The reviewer only expects workers started before the report (`81c9fd1`) | Shared suite on Windows: 49/0, then 51/0 |
| D5 | Local stress run | `test_stale_and_incomplete_data_blocked` flaky under parallel load | Same cause as D4 | Same fix | 8 parallel runs: 8/8 pass |
| D6 | Page review | "exit None" for the production Kraken job | Its status was written by pre-Phase-Q code that records no `last_job` | The page says "no job record in its status file" and shows when that status was generated (`ddaf1e2`) | `test_scheduled_job_without_a_job_record_is_not_shown_as_an_exit_code` |

## 5. Test results (executed)

| Suite | Local (Linux) at `ddaf1e2` | PC (Windows) |
|---|---|---|
| MNQ (`tests`) | 259 passed, 0 failed | 259/0 at `06105e4` (run 2) |
| Kraken (`kraken_perps`) | 139/0 (Kraken code unchanged in Phase R) | 139/0 at `06105e4` (run 2) |
| Shared (`jarvis_trading/tests`) | 51/0, repeated full runs | 49/0 at `06105e4`, 50/0 at `d40bbbd`, 51/0 at `ddaf1e2` |

The PC JUnit files are `pc_mnq.xml`, `pc_kraken.xml`, `pc_shared.xml`, `pc_shared_final.xml` and
`pc_shared_head.xml`, in `run_20270102b`.

**Recovery and safety tests** (in `test_hq.py`, all passing on both systems):

* `test_network_interruption_is_retried`;
* `test_missing_usb_mirror_is_reported_not_fatal`;
* `test_corrupt_data_stops_affected_research_only`;
* `test_stale_and_incomplete_data_blocked`;
* `test_missing_study_data_blocks_repro_with_reason`;
* `test_missing_mnq_data_blocks_nasdaq_research`;
* `test_failed_department_job_is_auditable`;
* `test_independent_review_rejection`;
* `test_worker_process_crash_is_recovered` (a real process kill);
* `test_two_supervisors_cannot_run`;
* `test_emergency_stop_in_jarvis_blocks_all_work`;
* `test_tasks_survive_restart_and_duplicates_refused`;
* `test_reviewer_rejects_output_changed_after_finish`;
* `test_slow_but_healthy_worker_keeps_its_task`;
* `test_dead_worker_task_recovered_and_late_result_refused`;
* `test_supervisor_restart_during_active_task`;
* `test_runtime_cap_cancels_task_not_worker`;
* `test_unhealthy_worker_never_gets_work`;
* `test_emergency_stop_fails_closed`.

## 6. Command Centre page

`status2/research_hq.html` on the PC is a static page built from `hq.db` and the department status files. It has the
views JARVIS OPERATIONS, AI NASDAQ TRADER, KRAKEN PERPETUALS and Department overview, and `hq.py render` refreshes it.
The screenshots `research_hq_page.png` and `research_hq_page_head.png` in `run_20270102b` show:

* Mode: research and paper simulation only. The emergency stop is not engaged, with all three sources checked.
* 17 registered workers, all OFFLINE after the cycle, with last heartbeat, last success and checks for each.
* 12 approved tasks with worker, reviewer, attempts, duration and the reviewer's checks.
* The approval inbox: 2 pending at the time of these screenshots, each with the hash prefix to confirm. Both were later approved (section 7).
* ChatGPT and Claude: "not connected, manual relay".
* The production Kraken job: "no job record in its status file", generated 2027-01-01 01:47 (D6).
* Live trading: PROHIBITED.

The live JARVIS dashboard was not modified.

## 7. JARVIS registry: migration plan, rehearsal and live apply

The plan is `docs/architecture/JARVIS_PHASE_R_JARVIS_DB_MIGRATION_PLAN.md`, and the tool is
`jarvis_trading/tools/hq_jarvis_register.py` (`06105e4`).

**The change:** 15 rows in `agents`, added through JARVIS's own `AgentRegistry.create_agent`:

* role `research`, one permission `memory.read`, created by `research-hq`;
* each immediately suspended through `AgentRegistry.suspend`;
* both steps write JARVIS's hash-chained audit log.

**Finding:** in JARVIS, an empty permission set grants the whole role ceiling. The tool passes an explicit set and
suspends straight away. JARVIS was not changed.

**Rehearsal** (PC, `run_20270102b/jarvis_rehearsal`). It ran on a copy made with SQLite's backup API from a read-only
connection to the live file, using JARVIS's real classes from its own virtual environment. Results:

* **Before:** 8 agents, audit log 8216 rows, chain verifies.
* **Apply:** backup made (integrity ok, SHA-256 recorded), then 15 agents registered and suspended.
  * Result: 23 agents, all 15 HQ agents `suspended` with no effective permissions, audit log 8246 rows, chain
    verifies.
  * JARVIS's `select("research")` still picks its own `research-1`.
* **Second apply:** nothing registered twice.
* **Rollback:** fresh backup, then exactly 15 rows removed and one `agent_rollback` audit entry. Result: 8 agents, chain
  verifies.
* **Live database:** 8 agents and 0 research-hq rows before and after; audit log 8216 rows.

**Owner decisions** (filed by Claude through `hq.py request` at `06105e4`, whose CLI recorded every requester
as "owner"; `--by` now records the real requester):

| ID | Category | What | Confirm with |
|---|---|---|---|
| `appr-782caf49fe77` | protected_database_change | Register the 15 agents in the live `jarvis.db` (plan args as above) | `77b098ffe1af` |
| `appr-4b4cc92db554` | production_deployment | Schedule `hq_daily.py` as a Windows task, proposed 04:23 local, after KrakenPerpsDeptDaily | `b4518d0f1c0e` |

The owner approved both in chat on 2027-01-02. Claude recorded each decision with its confirm prefix; the note on
each says so. Each approval was used once (`consumed_at` set).

**Live apply, 2027-01-02 09:37Z** (PC, `JARVIS_RESEARCH_HQ/jarvis_registration_20270102`):

* **Before:** 8 agents, 0 research-hq rows, audit log 8216 rows, emergency stop not engaged.
* **The plan was recomputed on the live file** and its hash matched the approved `77b098ffe1af…` before anything was
  written.
* **Backup:** `jarvis_before_hq_apply_20270102T093732Z_f38bd5.db`, 3,923,968 bytes, integrity_check ok, SHA-256
  `2900428b6da31c1690cf2064aecfca4fc3fcd7eb4bf918a4553bef44a34a2087`.
  * It was copied to `E:\JARVIS_NASDAQ_PRESERVE\JARVIS_DB_BEFORE_HQ_REGISTRATION_20270102`.
  * The USB copy's hash matches, checked by Python and by `Get-FileHash`.
* **Apply:** 15 agents registered (probation), then suspended. The tool's own verify returned ok.
* **After (read-only):** 23 agents, the 15 research-hq agents all `suspended` with permissions `["memory.read"]`, audit
  log 8246 rows, emergency stop unchanged.
* **JARVIS's own view,** on a snapshot of the live file:
  * audit chain verifies;
  * the 15 HQ agents have no effective permissions;
  * `select("research")` still picks JARVIS's `research-1`;
  * the latest audit entries are `agent_created` and `agent_status_changed` by `research-hq`.

## 8. Scheduled-run evidence

The first production runs on the Phase Q code, checked on 2027-01-02 at 02:15 UTC (read-only). Both passed, so no
restore was needed. The full table is in the Phase Q report, section 6 (`1927c7e` on
`feature/kraken-perpetuals-engine`).

* **KrakenPerpsDailyCapture**, 01:17Z:
  * LastTaskResult 0, no missed runs;
  * 0 failed requests;
  * 2027-01-01 mirrored to the USB and verified, giving 17 days captured and 17 USB-verified.
* **KrakenPerpsDeptDaily**, 01:47Z:
  * LastTaskResult 0, and `last_job` exit 0 is now in the status file;
  * the `daily:v2:2027-01-02` tasks (validate_data, monitor_funding, paper_update) were APPROVED at the first attempt;
  * no orphans and no escalations;
  * all 7 workers OFFLINE with their health checks passed.
* **The production clone** is `d61283f`. Its Kraken code is identical to the Phase Q head.

After this run, the Research HQ page's "Scheduled department jobs" row shows this job's exit 0 instead of "no job
record" (D6), the next time the page is rendered.

### Scheduled HQ cycle (owner approval `appr-4b4cc92db554`)

* **Task:** `JarvisResearchHQDaily`, daily at 04:23 PC time, after KrakenPerpsDeptDaily (03:47).
  * Same principal as the Kraken tasks: interactive, limited rights.
  * One instance at a time; Windows stops it after 2 h (`hq_daily.py`'s own deadline is 90 min).
  * It runs on battery, and starts late if the PC was off at 04:23.
* **Where it runs:** its own folder, `JARVIS_RESEARCH_HQ\daily`:
  * an LF checkout of this branch;
  * its own `hq.db`, status files and page.
* **What the wrapper `run_daily.ps1` does:**
  * mirrors the production Kraken capture and department state into HQ-owned copies (production is only read);
  * runs `hq_daily.py --deadline-min 90` and exits with its code;
  * keeps the last 60 logs.
* **Test run of the wrapper by hand**, 2027-01-02 09:39–09:42Z: cycle `daily:2027-01-02` COMPLETED, 12/12 approved,
  exit 0, 161 s.
* **Evidence added to the wrapper afterwards** (2027-01-02 09:49Z; read-only):
  * before and after the cycle, `prod_manifest.py` hashes every file in the production Kraken capture, state and
    status folders (bytes only; no SQLite);
  * it then logs `production unchanged during cycle: True/False`;
  * the cycle's exit code is unchanged.
  * A hand-started rerun (same day, so the day's tasks were already approved) exited 0 and logged
    `production unchanged during cycle: True (files 372 -> 372; added 0, removed 0, changed 0)`.
* **Baseline for the final check:** `agents_baseline.py` (backup-API snapshot, live file opened read-only):
  * 23 agents: the 8 original agents unchanged against the pre-apply backup, and the 15 research-hq agents suspended
    with no effective permissions;
  * audit log 8246 rows, chain verifies;
  * emergency stop not engaged.
* **Output check:** `output_check.py` recomputed all 12 task outputs of `daily:2027-01-02` against the hashes stored in
  `hq.db`: 12/12 match.
* **First scheduled run:** 3 Jan at 04:23 PC time. The owner's final-verification checklist runs at the 02:45Z
  check-in.
* **One finding about my own reads.** My read-only ledger reads at 02:15 and 02:17Z left SQLite's side files in the
  production `dept_state` folder: `ledger.sqlite-wal` (0 bytes) and `ledger.sqlite-shm`. SQLite creates these for a
  WAL database even when it is opened `mode=ro`.
  * `ledger.sqlite` itself is unchanged since the 01:47Z job.
  * The files are SQLite's normal side files, which the next job uses.
  * Future reads of another department's database should use `immutable=1` or a copy.

## 9. USB backup

**Folder:** `E:\JARVIS_NASDAQ_PRESERVE\PHASE_R_20270102`. It is a new folder: the tool refuses to write into an
existing one, and no earlier backup was touched.

**Contents:** the whole `JARVIS_RESEARCH_HQ` folder, with the two working trees replaced by a git bundle:

* both PC runs: logs, JUnit files, console output, task snapshots and screenshots;
* both HQ stores (`state`, `state2`), including the work directories with every task's `result.json`;
* the HQ archives and `SHA256SUMS`;
* the status files and pages;
* the capture and department-state copies (with the data HQ collected), and the S2 study dataset;
* the `jarvis.db` rehearsal (the copy and its backups);
* the configs and scripts;
* `_bundle_stage/phase_r_research_hq.bundle`: all refs, with head `f9db2ea`.

**Verification:**

| Check | Tool | Result |
|---|---|---|
| Every file copied, against `SHA256SUMS` computed from the source files | Python, re-reading the USB (`VERIFY_REPORT.json`) | 991/991 verified, 0 mismatched, 0 missing, 0 extra (130,234,975 bytes) |
| Independent re-hash of every file on the USB | PowerShell `Get-FileHash` (`PHASE_R_20270102_INDEPENDENT_VERIFY.txt`, next to the folder) | 991/991 verified, 0 bad |
| Git bundle | `git bundle verify` before the copy, then a clone from the USB copy with `git fsck --full` | Verify ok. The clone is at `f9db2ea` and fsck exits 0 |

The bundle ends at `f9db2ea`, the commit before the one that adds this section. The later commits are on GitHub and
in the addendum backup `PHASE_R_20270102_ADDENDUM`.

**Addendum** `E:\JARVIS_NASDAQ_PRESERVE\PHASE_R_20270102_ADDENDUM` (new folder, made after the scheduled-run check):

* **Contents:** the same folder again, plus `sched_check_20270102`: the Task Scheduler results, both logs, the status
  file and ledger readout, and the refreshed page showing "KrakenPerpsDeptDaily (production): exit 0 · 2027-01-02
  01:47".
* **Files:** 1001/1001 verified against `SHA256SUMS` by Python, and 1001/1001 by PowerShell `Get-FileHash`
  (`PHASE_R_20270102_ADDENDUM_INDEPENDENT_VERIFY.txt`).
* **Bundle:** head `120f9f7`, verified before the copy. A clone from the USB copy is at `120f9f7` and
  `git fsck --full` exits 0. Its one "dangling commit", `1927c7e`, is the Phase Q report commit. It is in the bundle
  as a remote-tracking ref, which a bundle clone does not map to a branch.

This commit, which adds the addendum paragraph, is on GitHub only.

**Approval evidence** `E:\JARVIS_NASDAQ_PRESERVE\PHASE_R_20270102_APPROVALS` (new folder, made after both approvals
were applied):

* **Contents:**
  * the registration folder: the log, the pre-apply backup and a post-apply snapshot;
  * the scheduled cycle's config, wrapper and scripts, its test-run log, status and `hq.db`;
  * the HQ store holding both approval records.
* **Files:** 174 files (9,372,435 bytes), 174/174 verified against `SHA256SUMS` by Python and by PowerShell
  `Get-FileHash`.
* The pre-apply `jarvis.db` backup is also in `JARVIS_DB_BEFORE_HQ_REGISTRATION_20270102` on the USB (hash matches).

## 10. Rollback

* **Code:** `main` was never changed. To undo Phase R, do not merge `feature/phase-r-research-hq`. Each commit is also
  self-contained and can be reverted on its own.
* **PC:**
  * `JARVIS_RESEARCH_HQ` is a separate folder. Deleting it removes every Phase R artefact.
  * The production `KRAKEN_PERPS` code and data, the Kraken scheduled tasks and the USB capture mirror were not
    modified. The exception is the SQLite side files in section 8.
  * **Scheduled task:** `Unregister-ScheduledTask JarvisResearchHQDaily`.
* **JARVIS registry (applied 2027-01-02):**
  * use `hq_jarvis_register.py rollback`; it needs a new approval, and makes a backup first;
  * the last resort is restoring `jarvis_before_hq_apply_20270102T093732Z_f38bd5.db` (section 7 and the plan).

## 11. Limitations and remaining blockers

1. **JARVIS agents are suspended.** They are registered, but activating any of them is a separate owner decision.
2. **Scheduled cycle:** the first scheduled run (3 Jan, 04:23 PC time) is still to be verified.
3. **Non-resident workers:** they run only during a cycle (by design, and shown on the page).
4. **AI collaboration:** manual relay. No ChatGPT or Claude API integration is configured, and none is claimed.
5. **Rejected research:** MNQ hypotheses H15 to H19 remain REJECTED. No strategy is eligible for promotion, and no
   profitability is claimed.
6. **Kraken data gaps:** the 4 known real gaps per symbol in Kraken's public funding history (Phase Q, R3) are still
   reported and never filled.

## 12. Commits (`feature/phase-r-research-hq`, pushed, no history rewrite)

| Commit | Area | Change |
|---|---|---|
| `6243ec8` | NASDAQ | Per-stage MNQ entry point for the Research HQ workers |
| `514274a` | JARVIS | Unified Research HQ: registry, tasks, review, recovery, dashboard |
| `48ad7b8` | JARVIS | Portable worker kill in the tests (TerminateProcess on Windows) |
| `eeb85d5` | NASDAQ | A CRLF checkout is named as the cause of code-hash mismatches (D3) |
| `81c9fd1` | JARVIS | Fixes from the first real PC cycle (D1, D2, D4, D5) |
| `06105e4` | JARVIS | Gated registration of the research agents in `jarvis.db` (plan + tool) |
| `d40bbbd` | JARVIS | `hq.py render`; the real requester of an approval is recorded |
| `ddaf1e2` | JARVIS | A scheduled job without a job record says so (D6) |

Phase R changed 21 files (+4156 / −96), none under `kraken_perps/`.
