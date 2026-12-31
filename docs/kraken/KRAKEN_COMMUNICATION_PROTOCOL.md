# Kraken Perpetuals: Communication Protocol

Implementation: `kraken_perps/src/kraken_perps/dept/ledger.py` (SQLite, WAL; one `BEGIN IMMEDIATE` transaction
per operation). Shared protocol: `docs/architecture/JARVIS_TRADING_COMMUNICATION_PROTOCOL.md`.

## Tasks

`tasks(id uuid, idempotency_key UNIQUE, department, task_type, owner_role, reviewer_role, payload_json,
payload_sha256, state, attempts, max_attempts, timeout_s, assigned_to, lease_expires, result_json, result_sha256,
reviewer, review_json, last_error, created_by, created_at, updated_at)`

| From | Allowed next states |
|---|---|
| QUEUED | ASSIGNED, BLOCKED |
| ASSIGNED | RUNNING, QUEUED, BLOCKED |
| RUNNING | COMPLETED, QUEUED (retry), FAILED, BLOCKED |
| COMPLETED | UNDER_REVIEW |
| UNDER_REVIEW | APPROVED, REJECTED |
| BLOCKED | QUEUED (owner requeue) |

## Guarantees and the tests that show them (`kraken_perps/tests/test_dept.py`)

* **Duplicate prevention:** the same key and payload return the same task. The same key with a different payload
  raises an error.
* **Role checks:** `owner_role` ≠ `reviewer_role`. Assignment is checked against the worker's role and task
  types. A reviewer may not be the assigned worker or the owner role.
* **Dependencies:** a task is assignable only when all its dependencies are APPROVED. Skipping a stage is refused
  (a test covers this).
* **Leases:** `complete` after the lease expires is refused. `recover_expired` re-queues the task, or fails it
  once attempts are exhausted.
* **Append-only audit:** UPDATE and DELETE on `events` and `messages` are aborted by triggers. Each event carries
  `seq`, `at`, `task_id`, `actor`, `kind` and `detail_json`.
* **Messages:** the sender must be a registered worker. The envelope is `{id, at, sender, recipient, task_id,
  kind, body, body_sha256, department}`, capped at 200 kB.
* **Tamper detection:** the audit worker recomputes file and module hashes. Any change makes the audit fail.
