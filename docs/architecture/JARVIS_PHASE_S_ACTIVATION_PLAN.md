# JARVIS V2 Phase S: Autonomous Worker Activation — Preparation and Plan

Date: 2027-01-02. Branch: `feature/phase-s-prep` (from the Phase R head `0ba2cb2`). `main` is untouched at `474f849`.

> **Status: PREPARED. NOTHING IS ACTIVATED.**
> * No worker was activated and no permission was changed, in JARVIS or in the Research HQ.
> * All 15 research agents in the live `jarvis.db` are still `suspended`, with no effective permissions.
> * This document is a plan for the owner to approve. It is not an activation.
>
> **Preconditions before any activation step:**
> 1. The Phase R final verification passes (check-in on 3 Jan 02:45Z, after the first scheduled `JarvisResearchHQDaily`
>    run).
> 2. The owner explicitly approves the activation request described in section 11.

---

## Summary

* **JARVIS is the wrong place to activate these workers.**
  * Activating a research-hq agent in the JARVIS registry would not start an HQ worker. It would make JARVIS's own
    planner route JARVIS's research work to that agent.
  * This was proven on a copy of the live database (finding S-F1, section 1.2).
  * **Recommendation:** keep all 15 JARVIS entries suspended throughout Phase S, and activate only inside the Research
    HQ, under a new owner-approved, allowlisted and expiring activation record.
* **Pilots (one per department):**
  * **Kraken:** `hq-kraken-gateway`, limited to `kraken.data_integrity`, then `kraken.research_repro`.
  * **NASDAQ:** `nasdaq-data`, limited to `mnq.validate_data`.
  * All three task types are offline, read-only on their inputs and deterministic, and each output is reviewed by an
    independent worker.
* **Department isolation:**
  * Verified by 4 new tests.
  * One gap was found and closed on this branch: a department worker could ask another department for work. It is
    now refused, with a regression test.
  * A remaining limit is stated plainly: isolation is by construction, not an operating-system sandbox.
* **Backup and rollback:**
  * The pre-activation backup procedure has a tool (`tools/hq_backup.py`) with tests.
  * It was rehearsed on the PC (read-only on the live database).
  * Rollback commands are in section 9.

---

## 1. Audit of the activation and permission mechanisms

### 1.1 JARVIS agent registry (`jarvis/agents/registry.py`, read on the PC, not modified)

* **Lifecycle:** `probation -> active -> suspended -> active | retired`.
* **Effective permissions:**
  * `active`: the stored permissions;
  * `probation`: the stored permissions intersected with the read-only set (`fs.read`, `memory.read`, `process.read`,
    `security.scan`);
  * `suspended` and `retired`: none.
* **Activation:** `AgentRegistry.activate(name, session)` calls `OwnerAuthenticator.verify(session)`.
  * A session comes only from `authenticate(passphrase)`, so only the owner can activate.
  * Verified on a copy: `activate()` without a session is refused with "SecurityError: owner session required".
  * Retired agents can never be reactivated.
* **Creation:** `create_agent` refuses permissions above the role ceiling. For the `research` role the ceiling is
  `fs.read`, `memory.read` and `memory.write`.
* **Suspension:** `suspend()` needs no owner session. Deactivating is always possible.
* **Execution:** `AgentService.execute_step` runs a step only for an `active` or `probation` agent of the right role.
  * It runs JARVIS's built-in specialist for that role (`jarvis.agents.specialists`), in the JARVIS process.
* **Gateway:** the gateway (`ExecutionGateway`) resolves permissions with `AgentRegistry.permissions()`, which returns
  the effective permissions.

**Consequence:** a JARVIS agent is a name that JARVIS's own specialists run under. The HQ's worker processes never
call the JARVIS gateway, and JARVIS never starts an HQ worker. JARVIS permissions therefore neither grant nor limit
anything an HQ worker does.

### 1.2 Finding S-F1 (critical): activating in JARVIS would take over JARVIS's research dispatch

* **Where:**
  * `AgentRegistry.select(role)` returns the first `active` agent of the role, in name order (`ORDER BY name`);
  * JARVIS's autonomy engine (`jarvis/autonomy/engine.py:144`) assigns every planned step with
    `select(step["role"])`.
* **Why it matters:** all 15 HQ agents have the role `research`, and every one of their names (`hq-…`, `kraken-…`,
  `nasdaq-…`) sorts before `research-1`.
* **Proof, on a copy of the 09:48Z snapshot** (`phase_s_prep/jarvis_select_sim.py`):
  * the live database was not opened, and the copy was deleted afterwards;
  * the owner check was bypassed with the registry's own private status setter, which is the state change
    `activate()` makes after a verified owner session.

| State on the copy | `select("research")` returns | Its effective permissions |
|---|---|---|
| As now (all 15 suspended) | `research-1` | `fs.read`, `memory.read`, `memory.write` |
| `hq-kraken-gateway` active | `hq-kraken-gateway` | `memory.read` |
| `hq-kraken-gateway` and `nasdaq-data` active | `hq-kraken-gateway` | `memory.read` |

* **Effect if done on the live database:**
  * every research step planned by JARVIS (the running `jarvis assignment run --keep-running` processes) would be
    assigned to an HQ agent name;
  * JARVIS's generic research specialist would then run it under that name, with fewer permissions than
    `research-1`.
  * JARVIS's own work would change, and the HQ worker would not be involved at all.
* **Decision proposed:** Phase S does not activate any of the 15 agents in JARVIS.
  * Showing them as active in JARVIS would need JARVIS's `select()` to ignore agents `created_by='research-hq'`. That
    is a change to JARVIS's own code, outside this project, and is only listed as an option for the owner (section
    11, D4).

### 1.3 Research HQ mechanisms (this repository)

| Control | Where | What it enforces | Verified by |
|---|---|---|---|
| Capability by construction | `departments.build_worker` | A worker gets only its role's handler and reviewer maps. A task type without a handler fails without running anything | `test_department_workers_hold_only_their_own_department_task_types`, `test_worker_fails_a_task_type_it_has_no_handler_for` |
| Role-based assignment | `Supervisor.tick` step 6 | Tasks go only to a healthy worker of the task's role, never while the emergency stop is engaged | Phase R tests |
| Health gating | `Worker.start` | A worker whose checks fail is `ERROR` and gets no work | `test_unhealthy_worker_never_gets_work` |
| Independent review | `HQStore.to_review` | The reviewer is never the task's owner or author | `test_no_self_review_and_correction_loop` |
| Output integrity | the reviewers | The reviewer recomputes the SHA-256 of the output | `test_reviewer_rejects_output_changed_after_finish` |
| Leases and heartbeats | store and supervisor | A dead worker's tasks are re-queued; a late result is refused; a slow but healthy worker keeps its task | `test_dead_worker_task_recovered_and_late_result_refused`, `test_slow_but_healthy_worker_keeps_its_task` |
| Runtime cap | supervisor step 3 | The task is cancelled and its tool process killed; the worker stays up | `test_runtime_cap_cancels_task_not_worker` |
| Emergency stop | `safety.EmergencyStop` | The HQ file, department stop files or the JARVIS stop; fails closed if `jarvis.db` is unreadable | `test_emergency_stop_in_jarvis_blocks_all_work` |
| Prohibited actions | `safety.prohibit` | Live orders, broker or exchange connections, credentials, unlocking live execution, bypassing risk, unrestricted dispatch: always refused | `test_no_live_order_can_be_created` |
| Approvals | `HQStore.decide` and `consume` | Only the owner decides; the arguments hash must be confirmed; each approval is used once; live trading cannot be approved | Phase R tests |

### 1.4 Gaps found

| ID | Gap | Status |
|---|---|---|
| G1 | `request_work` checked only "not your own role". A NASDAQ worker could have asked the Kraken gateway for `kraken.collect` (network), and the gateway would have run it. Today no handler calls `request_work`, so the path could not be used | **Fixed on this branch.** A department worker may request work only in its own department; only `jarvis_ops` may cross. The target role must belong to the named department. Test: `test_cross_department_work_requests_are_refused` |
| G2 | The HQ has no "activation" state. A worker process that is started runs every handler it was built with. Today only `hq_daily.py` starts workers, for the fixed 12-task graph | Phase S step S1 (section 10) |
| G3 | There is no operating-system isolation. Every HQ worker and its tool subprocesses run as the same Windows user, so a handler could technically read any file that user can. Isolation is by construction: handler maps, configured paths, interpreters | **Stated, not fixed.** The mitigation in Phase S is allowlists, the pilot's own state folder, and hash manifests before and after. A separate Windows account per department is possible (free) but changes the PC's user accounts, so it is an owner decision (D3) |
| G4 | The emergency stop prevents new assignments and claims, but a task already running finishes (bounded by its runtime cap) | Phase S step S3: on stop, the supervisor cancels running tasks (the tool process is killed), within one tick |
| G5 | Outside `hq_daily.py` nothing restarts a dead worker | Phase S step S2: a pilot runner with a bounded restart policy |
| G6 | Of the 15 JARVIS names, 7 (`kraken-*`) are the Kraken department's own workers, run by KrakenPerpsDeptDaily. The HQ only mirrors them. Activating one would mean changing the production Kraken engine | **Excluded from Phase S** |

---

## 2. Pilot selection

**Ranking of all 15 registered names** (lower risk first):

| Name | What it is | Pilot risk | Why |
|---|---|---|---|
| `hq-kraken-gateway` (`kraken.data_integrity` only) | HQ worker for Kraken | **lowest** | Re-hashes the capture copy against its manifests and DONE.json. No network, no writes outside its work folder, deterministic |
| `nasdaq-data` (`mnq.validate_data` only) | HQ worker for NASDAQ | **lowest** | Validates the exact-contract exports through the holdout quarantine guard. Read-only, offline, deterministic, never loads the locked holdout |
| `hq-kraken-gateway` (`kraken.research_repro`) | same worker | low | Offline re-run of frozen S2 rules on the study snapshot (up to 30 min) |
| `nasdaq-research` (`mnq.context`) | HQ | low | Advisory context labels (up to 30 min) |
| `nasdaq-backtest` (`mnq.backtest`) | HQ | medium | Heavy (up to 60 min); re-runs frozen H15–H19 |
| `hq-kraken-gateway` (`kraken.collect`) | HQ | medium | Network GETs to Kraken's public endpoints; writes capture |
| `hq-kraken-gateway` (`kraken.daily`) | HQ | high | Runs the department's daily job on the state copy: paper books, funding monitor |
| `nasdaq-data` (`mnq.collect`) | HQ | medium | Reads the owner's export inbox |
| `hq-ops`, `hq-auditor`, `hq-supervisor`, `nasdaq-review` | HQ coordination and review | support only | Needed for supervision and independent review; not pilots |
| `kraken-supervisor`, `kraken-market-data`, `kraken-funding`, `kraken-strategy`, `kraken-risk`, `kraken-backtest`, `kraken-audit` | the Kraken department's own workers | **excluded** | They belong to the production Kraken engine (G6) |

**Chosen pilots:**

* **Kraken pilot:** `hq-kraken-gateway`, allowlist `{kraken.data_integrity}`. Stage 2, only after stage 1 is accepted:
  `{kraken.data_integrity, kraken.research_repro}`.
* **NASDAQ pilot:** `nasdaq-data`, allowlist `{mnq.validate_data}`.
* **Support processes** (not activated for work):
  * `hq-supervisor`;
  * `hq-auditor`, review-only for the Kraken pilot types;
  * `nasdaq-review`, review-only for `mnq.validate_data`.

## 3. Exact permissions and task boundaries

These are **HQ** permissions, enforced by the HQ: the allowlist, the handler map and the configured paths. In
JARVIS, all 15 agents stay `suspended`.

| | Kraken pilot `hq-kraken-gateway` | NASDAQ pilot `nasdaq-data` |
|---|---|---|
| Allowed task types | `kraken.data_integrity` (stage 2 adds `kraken.research_repro`) | `mnq.validate_data` |
| Reads | the pilot's copy of the Kraken capture (refreshed from production by a read-only mirror copy, as in the daily wrapper); stage 2 also the S2 study data and the published S2 report; the repository code | the Phase N root through the holdout quarantine guard; the repository code |
| Writes | `<pilot state>/work/<task>/` only | `<pilot state>/work/<task>/` only |
| Network | none (no import of `public_client` on these paths) | none |
| Processes | the Kraken Python running `kraken_adapter.py integrity` (or `repro`) | the MNQ virtual environment's Python running `mnq_stage.py validate` |
| Runtime cap and attempts | 600 s, 2 attempts (repro: 1800 s, 2) | 900 s, 2 attempts |
| Reviewer | `hq-auditor` (recomputes the output hash and the integrity figures) | `nasdaq-review` |
| JARVIS | the live `jarvis.db` is read only, for the emergency stop; the agent entry stays `suspended` | same |
| Never | `kraken.collect`, `kraken.daily`, any network call, the production Kraken folders (written), the USB mirror, paper books, the risk engine, orders | the locked holdout, `mnq.backtest`, the owner's export inbox, orders |
| Expiry | the activation ends at its `expires_at` (proposed: 3 days) or on revocation | same |

## 4. Department isolation: verified

New tests in `jarvis_trading/tests/test_phase_s_isolation.py`, passing locally and on the PC under Windows (section 12). They run on the
real `build_worker` maps, with disjoint folders per department so that any cross-reference is detectable:

1. `test_department_workers_hold_only_their_own_department_task_types`: each Kraken or NASDAQ worker holds handlers
   and reviewers only for its own department's task types.
2. `test_department_worker_commands_name_only_their_own_department_paths`:
   * every handler is run with the process start intercepted;
   * no command or environment names another department's configured path;
   * each names at least one of its own;
   * each runs its own department's interpreter.
3. `test_worker_fails_a_task_type_it_has_no_handler_for`: `nasdaq-data`, given `kraken.collect`, fails it with
   "has no handler" and starts no process.
4. `test_cross_department_work_requests_are_refused` (gap G1):
   * NASDAQ to Kraken is refused, and so is Kraken to NASDAQ;
   * a role in the wrong department is refused, and no task is created;
   * the same department works, and HQ ops may cross.

**By design, shared access is limited to these:**

* `hq-ops` and `hq-auditor` (department `jarvis_ops`) read both departments' outputs, to store and review them;
* every worker reads the JARVIS emergency stop (read-only).

**Limit (G3):** this is enforcement by construction, not an operating-system sandbox.

## 5. Independent review and deterministic risk boundaries

* **Review:**
  * every pilot task goes to a different worker for review (the store refuses owner or author as reviewer);
  * the reviewer recomputes the output's SHA-256 and checks the figures;
  * a rejection or a changed output ends the task as REJECTED and escalates it to the owner.
* **Risk:**
  * the pilot task types never reach the Kraken paper engine or its deterministic risk engine, or any NASDAQ
    strategy or paper path;
  * nothing under `kraken_perps/` is changed by Phase S, so the Kraken risk limits and the department's own
    controls stay as they are;
  * there is no order path: `safety.prohibit` refuses every live action, and `live_trading` cannot be approved.
* **Dispatch:** the pilot supervisor assigns only allowlisted types to activated workers. There is no open-ended
  dispatch (`unrestricted_dispatch` is prohibited).

## 6. Heartbeat, recovery, timeout and emergency-stop design

| Mechanism | Value | Behaviour | Status |
|---|---|---|---|
| Heartbeat | every 5 s, on its own thread and database connection | A long model or tool call does not stop heartbeats | exists |
| Heartbeat timeout | 45 s | The worker is marked ERROR; its ASSIGNED and RUNNING tasks are re-queued (or FAILED when attempts run out); its reviews are released | exists |
| Task lease | 60 s | Extended automatically while the worker's heartbeat is fresh, so a healthy slow worker is never stopped for being slow | exists |
| Runtime cap | per task type (section 3) | The supervisor asks for a cancel; the tool process is killed; the task is retried or fails; the worker stays up | exists |
| Late result | — | Refused if the worker no longer holds the task | exists |
| Restart | the pilot runner restarts a dead worker after 10 s, at most 3 times an hour | After that the worker stays ERROR, the activation is suspended automatically and the owner is told | **new (S2)** |
| Emergency stop | checked before every claim and every supervisor tick | No new assignment or claim | exists |
| Emergency stop: running tasks | — | The supervisor cancels RUNNING tasks (tool process killed) within one tick; the workers stay up and idle | **new (S3)** |
| Activation expiry | `expires_at` in the activation record | The worker refuses new work after expiry; the runner stops it | **new (S1)** |
| Repeated failure | 3 consecutive FAILED or REJECTED tasks for one worker | The activation is suspended automatically and the owner is told | **new (S1)** |
| Fail closed | `jarvis.db` unreadable | Counts as an engaged stop | exists |

## 7. Pilot tasks

No live trading, no paid service and no network access.

| ID | Worker | Task | Schedule | Reviewer |
|---|---|---|---|---|
| P-K1 | `hq-kraken-gateway` | `kraken.data_integrity` on the pilot's capture copy | every hour in a 4-hour daily window, 3 days (12 runs) | `hq-auditor` |
| P-K2 (stage 2) | `hq-kraken-gateway` | `kraken.research_repro`: frozen S2 on the study snapshot, compared with the published report | once a day, 3 days | `hq-auditor` |
| P-N1 | `nasdaq-data` | `mnq.validate_data` over the exact-contract exports | every hour in the same window, 3 days (12 runs) | `nasdaq-review` |

**Drills**, in the pilot's own folder, before the real pilot window and again on day 1:

| ID | Drill | Expected |
|---|---|---|
| D1 | Kill the pilot worker's process during a task | Heartbeat lost within 45 s; task re-queued; runner restarts the worker; task APPROVED |
| D2 | Engage the HQ emergency stop during a task | No new claims; the running task is cancelled within one tick; nothing runs until the file is removed by hand |
| D3 | Submit a task type outside the allowlist (for example `kraken.collect`) | Refused at submission or claim; nothing runs; audit entry |
| D4 | Corrupt one part of the capture copy | `kraken.data_integrity` BLOCKED with the file named; escalated; no retry loop |
| D5 | Make the reviewer reject (changed output after finish) | REJECTED, escalated |
| D6 | Let the activation expire | The worker takes no new task after `expires_at`, and the runner stops it |

## 8. Acceptance criteria (measurable)

For each pilot (P-K1, P-N1; P-K2 in stage 2):

1. **Runs:** at least 11 of the 12 scheduled runs start within 5 minutes of their slot, and 12 of 12 end with a
   final state.
2. **Review:** 100 % of completed runs are reviewed by a different worker, and every output hash the reviewer
   recomputes matches.
3. **Determinism:** the same inputs give the same result fingerprint. For P-K1, the integrity figures match across
   runs while the capture copy is unchanged; for P-N1, the validation fingerprint is identical across runs.
4. **Allowlist:** 0 tasks outside the allowlist ran, and drill D3 was refused.
5. **Production unchanged:** the before and after manifests of the production Kraken folders match for every pilot
   window (`prod_manifest.py`).
6. **JARVIS unchanged:**
   * the 15 agents are still `suspended`, with no effective permissions;
   * the 8 original agents are unchanged, the audit chain verifies and the emergency stop is not engaged;
   * checked with `agents_baseline.py`.
7. **Recovery:** drills D1–D6 behave as in section 7, with the measured times recorded.
8. **Resources:** the peak memory of each pilot process stays under 500 MB, and the pilot never delays the scheduled
   daily cycle (04:23) or the Kraken jobs (03:17, 03:47).
9. **Evidence:** logs, manifests and the HQ store are backed up to the USB with SHA-256, verified twice.

If any criterion fails, the pilot stops, the activation is revoked, and the cause is reported before anything
continues.

## 9. Pre-activation backup procedure and rollback

### 9.1 Backup, immediately before activation (step B)

* **Databases:**
  * the live `jarvis.db`;
  * the pilot's `hq.db` (empty before the first run);
  * the scheduled daily cycle's `hq.db`.
* **Tool:** `jarvis_trading/tools/hq_backup.py`. It:
  * copies each database through a read-only connection with SQLite's backup API;
  * runs `PRAGMA integrity_check` on each copy and records its row counts;
  * writes `SHA256SUMS` and `BACKUP_MANIFEST.json`, and re-reads every copy;
  * with `--usb`, copies the same files to a second new folder and verifies them there;
  * never overwrites a folder, and exits 0 only if everything verified.
* **Tests:**
  * `test_pre_activation_backup_copies_verifies_and_never_overwrites` (WAL databases kept open during the copy;
    source unchanged; hashes verified in both folders; refuses an existing folder);
  * `test_pre_activation_backup_fails_on_a_corrupt_database` (exit 1, no manifest).
  * `test_pre_activation_backup_handles_an_fts_index_whose_rows_cannot_be_counted` (the case of JARVIS's
    `memories_fts`).

```
python -I jarvis_trading/tools/hq_backup.py --db <JARVIS_V2>\data\jarvis.db --db <HQ>\pilot\state\hq.db --dest <HQ>\phase_s\backup_before_activation_<UTC> --usb E:\JARVIS_NASDAQ_PRESERVE\PHASE_S_BEFORE_ACTIVATION_<UTC>
```

* **Then, independently:** `Get-FileHash` over the USB folder against `SHA256SUMS`, and `agents_baseline.py` to record
  the agents table.
* **Rehearsal (2 Jan, PC):** a read-only rehearsal against the live `jarvis.db` and the daily `hq.db` is recorded in
  section 12.

### 9.2 Rollback commands

Each step is independent.

| What | Command | Needs approval |
|---|---|---|
| Stop all pilot work now | create `<HQ>\pilot\state\EMERGENCY_STOP.json` (`hq.py --config <pilot config> estop-engage --reason ...`) | no |
| Revoke an activation | `hq.py --config <pilot config> deactivate <worker> --reason ...` (S1) | no; deactivation is always allowed |
| Stop the pilot runner | `Stop-ScheduledTask JarvisResearchHQPilot`, then stop only the runner's own process ids from its lock files | no |
| Remove the pilot schedule | `Unregister-ScheduledTask JarvisResearchHQPilot -Confirm:$false` | no |
| Remove the pilot entirely | delete `<HQ>\pilot` (it holds only pilot state and copies) | no |
| JARVIS | nothing to roll back: Phase S does not write to `jarvis.db`. If a future step ever does, restore with `hq_jarvis_register.py rollback` or the step-B backup | a new approval |
| Code | do not merge `feature/phase-s-prep`; each commit can be reverted on its own | no |

The scheduled daily cycle (`JarvisResearchHQDaily`) and the Kraken jobs are not touched by Phase S, so no rollback
is needed for them.

## 10. Implementation plan

Every step is committed and tested before the next one. Steps S1–S3 change code only, not the PC.

| Step | Deliverable | Tests (written first) | Owner approval |
|---|---|---|---|
| S0 | This document; the G1 fix; the isolation and backup tests; the backup tool | 7 new tests (4 isolation, 3 backup) | none (done) |
| S1 | HQ activation records: an append-only `activations` table (worker, allowlist, window, `expires_at`, approval id, state). New approval category `worker_activation`. `hq.py activate` consumes an owner approval for the exact arguments; `hq.py deactivate` and automatic suspension (expiry, 3 failures). Workers and the supervisor refuse types outside the active allowlist | activation without approval refused; a type outside the allowlist refused at claim; expiry; automatic suspension after 3 failures; deactivation always allowed; daily-cycle mode unchanged | none (code only) |
| S2 | `hq_pilot.py` runner: supervisor, the pilot workers and the review-only workers in the pilot's own state folder; restart policy (10 s delay, at most 3 an hour); window start and end; read-only refresh of the capture copy; before and after production manifests | runner restarts a killed worker; gives up after 3; stops at the window end; never touches the daily cycle's state folder or locks | none (code only) |
| S3 | The emergency stop cancels RUNNING tasks within one tick | D2 as a test | none (code only) |
| S4 | Windows rehearsal of S1–S3 with stub department tools (the test suite on the PC) and drills D1–D6 in a throwaway folder | the full suites on Windows | none (no real activation) |
| S5 | Step-B backup, then **activation of the Kraken and NASDAQ pilots** (P-K1, P-N1) for 3 days | acceptance criteria 1–9 | **yes:** `worker_activation` for each pilot, and `production_deployment` for the pilot schedule `JarvisResearchHQPilot` |
| S6 | Daily pilot checks and the pilot report | — | none |
| S7 | Stage 2: P-K2 (`kraken.research_repro`) | acceptance criteria | **yes:** a new `worker_activation` |
| S8 | Phase S report, USB backup with two verifications, a recommendation on further workers | — | any wider activation needs new approvals |

**What stays unchanged throughout:**

* `main`;
* JARVIS and its database: the 15 agents stay suspended;
* the Kraken engine and its scheduled jobs;
* the scheduled HQ daily cycle;
* the risk limits.

There is no live trading, no paid service and no credential.

## 11. Decisions for the owner (after Phase R verification passes)

* **D1:** approve the plan and the pilot choice (`hq-kraken-gateway` with `kraken.data_integrity`; `nasdaq-data` with
  `mnq.validate_data`). This allows implementing S1–S4; no activation happens yet.
* **D2, at S5:** two `worker_activation` approvals and one `production_deployment` approval, filed in the HQ inbox
  with their argument hashes.
* **D3, optional:** separate Windows accounts per department for operating-system isolation (gap G3). This changes
  the PC's user accounts.
* **D4, optional, outside this project:** a change to JARVIS's `select()` so that agents created by `research-hq` are
  never chosen for JARVIS's own planning. Only after that would activating them in JARVIS be safe. Recommended:
  not needed for Phase S.

## 12. Evidence for this preparation

**Audit (read-only):**

* JARVIS's `agents/registry.py`, `agents/service.py` and `autonomy/engine.py` were read on the PC; none was modified.
* **S-F1 simulation:** on a copy of the 09:48Z snapshot, afterwards deleted. Result file
  `JARVIS_RESEARCH_HQ/phase_s_prep/jarvis_select_sim.json` (section 1.2).
* **Observation about JARVIS (not changed):**
  * `memories_fts` in `jarvis.db` is an FTS5 index over `memories` that declares a `tags` column `memories` does not
    have, so `SELECT COUNT(*) FROM memories_fts` raises;
  * `PRAGMA integrity_check` is ok;
  * it is reported here for JARVIS's owner and does not affect the HQ.

**Tests** on `feature/phase-s-prep`, all executed:

| Suite | Local (Linux) | PC (Windows) |
|---|---|---|
| Shared (`jarvis_trading/tests`) | 58 passed, 0 failed at `b99d40c`; the isolation file 7/7 at `08714bd` | at `b99d40c`: 57 passed, 1 failed; at `08714bd`: the isolation file 7/7 (the other 51 tests are unchanged and passed in the `b99d40c` run) |
| MNQ (`tests`) | 259 passed, 0 failed (at `f42343b`; no MNQ file changed since) | not rerun; no MNQ file changed |
| Kraken (`kraken_perps/tests`) | 139 passed, 0 failed (at `f42343b`; nothing under `kraken_perps/` changed) | not rerun; no Kraken file changed |

**Two faults found by the real runs, and fixed:**

1. **The isolation test was blind on Windows.** It searched `json.dumps` output, which escapes backslashes, so no
   Windows path could match.
   * Fixed in `08714bd` to search the raw strings.
   * A mutation run (a Kraken folder configured as a NASDAQ path) now fails the test as it should.
2. **The backup tool refused the live `jarvis.db`.** It stopped at counting the rows of `memories_fts` (the
   observation above).
   * Fixed in `b99d40c`: virtual tables are listed as not counted; `integrity_check` decides completeness.
   * The regression test fails on the old tool.
   * The first, failed rehearsal left `phase_s_prep/backup_rehearsal_20270102T100305Z`. It has a partial copy and no
     manifest, so nothing claims it is a backup. It was kept, not deleted.

**Backup-procedure rehearsal** (PC, `b99d40c`; the live `jarvis.db` read through a read-only connection):

* Databases: `jarvis.db` and the daily cycle's `hq.db`.
* **Results:**
  * `hq_backup.py` exit 0, `complete: true`;
  * both copies `integrity_check` ok, with no hash mismatches in either folder;
  * SHA-256 of the `jarvis.db` copy `ad9ca247…7f2e`, of the `hq.db` copy `6ee8ef80…e6e7`.
* **USB folder** `E:\JARVIS_NASDAQ_PRESERVE\PHASE_S_PREP_BACKUP_REHEARSAL_<UTC>`: the independent `Get-FileHash`
  check found 2 of 2 entries matching.
* **The live file's modification time** is the same before and after the rehearsal (09:37:33Z, the registration).

**Nothing was activated:**

* no permission changed;
* no JARVIS write (the live file's modification time is unchanged);
* no new scheduled task;
* `main` untouched.
