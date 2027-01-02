# Phase R: registering the research departments in the live JARVIS registry

**Status:** **applied to the live database on 2027-01-02 at 09:37Z**, with the owner's approval `appr-782caf49fe77`
(category `protected_database_change`, used once).
* Pre-apply backup: `jarvis_before_hq_apply_20270102T093732Z_f38bd5.db`, SHA-256 `2900428b…2087`, also on the USB.
* Result: 23 agents, the 15 research-hq agents suspended, audit chain verifies.
* Details are in the Phase R report, section 7.

## Why this is separate

The Phase R assignment requires both departments to appear in the real JARVIS worker registry. It also says
"Never write to the live JARVIS database until an explicitly approved migration and rollback plan exists." The
Research HQ therefore keeps its live state in its own database (`hq.db`) and only *reads* `jarvis.db` for the
emergency stop (read-only connection, fails closed). This document is the migration and rollback plan. The tool
`jarvis_trading/tools/hq_jarvis_register.py` implements it.

## What would change in `jarvis.db`

One table only: `agents`. 15 rows are added, one per research worker:

| Group | Agents |
|---|---|
| Research HQ processes | hq-ops, hq-auditor, hq-supervisor, hq-kraken-gateway |
| NASDAQ department (HQ processes) | nasdaq-data, nasdaq-research, nasdaq-backtest, nasdaq-review |
| Kraken department (its own workers) | kraken-supervisor, kraken-market-data, kraken-funding, kraken-strategy, kraken-risk, kraken-backtest, kraken-audit |

Each row is created through JARVIS's own `AgentRegistry.create_agent` (validated name, role template `research`,
one permission `memory.read`, status `probation`, `created_by = research-hq`). Each is then immediately
`suspend`ed through `AgentRegistry.suspend`. Both steps write JARVIS's own hash-chained `audit_log`
(`agent_created`, `agent_status_changed`).

**Effect on JARVIS:** none beyond listing. JARVIS gives a suspended agent no effective permissions.
`AgentRegistry.select(role)` only picks `active` agents, so JARVIS's planner never dispatches to these entries.
Activating one would need a verified owner session (`AgentRegistry.activate`), and this plan never does that.

**Finding during the review of JARVIS's code:** `create_agent(..., permissions=set())` grants the **whole role
ceiling**, because an empty set is falsy (`permissions or ROLE_CEILINGS[role]`). The tool therefore passes an
explicit `{"memory.read"}` and suspends straight away. This JARVIS behaviour is reported here and was not changed.

Live worker status (ONLINE/BUSY/…, heartbeats, tasks) stays in `hq.db` and on the Research HQ page. JARVIS's
`agents.status` only allows probation/active/suspended/retired, so nothing live is written there.

## Preconditions

1. Rehearsal on a **copy** of the live database passes: `apply` then `verify` then `rollback` (see Evidence).
2. The owner approves in the HQ inbox. The request's arguments are the tool's `approval_args(db)` output:
   live path, role, permissions, the 15 names and "then suspend". The owner confirms at least the first 12
   characters of its SHA-256, so the approval covers exactly these arguments.
3. JARVIS services may keep running. The backup uses SQLite's online backup API, and every write goes through
   JARVIS's own transactions.

## Procedure

```
python hq_jarvis_register.py plan   --jarvis-src <JARVIS_V2/src> --db <live jarvis.db> --live-db <live jarvis.db>
python hq.py --config <hq_config.json> request protected_database_change "register research agents" --args "<plan's would_write JSON>"
# owner: python hq.py --config <hq_config.json> decide <id> APPROVED --confirm <first 12 of args_sha>
python hq_jarvis_register.py apply  --jarvis-src ... --db <live> --live-db <live> --backup-dir <dir> --hq-db <hq.db> --approval <id>
python hq_jarvis_register.py verify --jarvis-src ... --db <live> --live-db <live>
```

The tool enforces these safeguards:

* **Live database without a valid approval:** refused before the file is opened for writing.
* **One-use approval:** consumed on use, so a second run needs a new approval.
* **Backup first:** a backup is made before any write (`integrity_check` = ok, SHA-256 recorded in a `.json` next
  to it). Backups are never overwritten.
* **Read-only `verify`:** opened with `mode=ro`.

## Rollback

* **Preferred (JARVIS running):** `hq_jarvis_register.py rollback ...`. It needs a new owner approval on the live
  database and makes a fresh backup first. It deletes only rows with `created_by = research-hq` and one of the 15
  names, and appends `agent_rollback` to JARVIS's audit log. Nothing else in JARVIS refers to these agents, because
  they never acted (suspended from creation).
* **Last resort (integrity problem, JARVIS stopped):** restore the pre-apply backup file. This discards any JARVIS
  writes made after the backup, so it needs the owner's decision.

## Tests and evidence

* `jarvis_trading/tests/test_hq.py::test_jarvis_registration_needs_owner_approval_on_live_db` (stand-in JARVIS
  API) covers:
  * refusal on the live path without an approval, with the file byte-identical afterwards;
  * rehearsal on a copy;
  * refusal while the approval is still pending;
  * apply after approval: 15 rows, all suspended, created by research-hq;
  * backup integrity;
  * the consumed approval refusing a second use.
* The PC rehearsal against a copy of the real `jarvis.db`, using JARVIS's real classes, is recorded in the Phase R
  report.
