# JARVIS Trading Communication Protocol

Three layers, each a JSON contract with provenance hashes:

1. inside a department (the Kraken ledger);
2. department → shared layer (`trading_status/v1`);
3. shared layer → JARVIS (TaskStore mirror).

Details of the Kraken ledger are in `docs/kraken/KRAKEN_COMMUNICATION_PROTOCOL.md`.

## 1. Inside a department (Kraken: `kraken_perps/dept/ledger.py`)

| Element | Rule |
|---|---|
| Task ID | UUID4. It also has an `idempotency_key` that is **UNIQUE**. Resubmitting the same key with the same payload returns the existing task. A different payload raises an error (duplicate prevention). |
| Ownership | `owner_role` and `reviewer_role` are fixed at submit time and must differ. A worker may only take task types its role allows. |
| Lifecycle | `QUEUED → ASSIGNED → RUNNING → COMPLETED → UNDER_REVIEW → APPROVED`. Failure states are `FAILED`, `BLOCKED` and `REJECTED`. Every transition is checked against an allow-list. |
| Dependencies | `assign` refuses a task whose dependencies are not all APPROVED. A stage cannot be skipped. |
| Leases | `start` sets a lease. `complete` after lease expiry is refused. `recover_expired` re-queues or fails expired tasks (safe retry, recovery). |
| Retries | retryable errors go back to QUEUED until `max_attempts`, then FAILED. A missing precondition gives BLOCKED. Owner-only `requeue_blocked`. |
| Review | the reviewer's role must equal `reviewer_role`. It may not be the assigned worker or the owner role. |
| Messages | envelope `{id (uuid), at, sender (must be registered), recipient, task_id, kind, body, body_sha256, department}`; 200 kB cap. |
| Audit | `events` and `messages` are **append-only**; SQLite triggers abort UPDATE and DELETE. Payload and result SHA-256 are stored with each task. |

NASDAQ does not use a ledger. Its audit trail is git commits (registration before run), code hashes in the results
files, and write-once result and review files.

## 2. Department → shared: `trading_status/v1`

Producers are `kraken_perps/dept/status.py` (through `tools/dept_daily.py`) and `tools/mnq_status.py`. Each
writes its file atomically (tmp file + rename). Required fields:

```
schema "trading_status/v1", department ("kraken" | "nasdaq"), name, generated_utc (ISO 8601 with zone),
mode (must say SIMULATION or RESEARCH), engine {simulation_only: true}, emergency_stop {engaged: bool|null, ...},
workers [ {name, role, health, last_heartbeat_utc, note} ], data {kind: label of real vs research data, ...},
research [ {study_id, verdicts, ...} ]
optional: risk, tasks, capture, funding, paper [ {..., label, equity_daily} ], audits, readiness, *_note fields
```

The consumer (`jarvis_trading/contract.py`) rejects a document that:
* claims `simulation_only: false`;
* has a mode without SIMULATION or RESEARCH;
* has no data label;
* comes from an unknown department;
* has a timestamp without a zone.

A rejected or missing document is shown as missing or invalid, with its reason. It is never filled in. Unknown
values are `null` together with a reason; they are never estimated.

## 3. Shared → JARVIS (`jarvis_trading/bridge.py`)

| Field | Value |
|---|---|
| `task_type` | `trading.status_report` |
| `objective_id` | `trading:<department>` |
| `assigned_agent` | `trading-bridge` |
| `title` (idempotency key) | `trading-report:<department>:<generated_utc>:<sha256(doc)[:16]>` |
| `payload` | summary: estop, worker health counts, task counts, data label, research verdicts, paper equity marked SIMULATED, `advisory_only: true` |
| `result` | `{mirrored: true, status_sha256, orders_placed: 0}` |
| Transitions | `pending → ready → running → succeeded`, driven by the bridge itself. If anything else has claimed the task, the bridge raises and leaves it alone. |

JARVIS's own `task_events` table keeps the audit trail (created, then three state changes). This was verified
against the real class on the PC.

## 4. Advisory notes (`jarvis_trading/advisors.py`)

`AdvisoryNote {provider, model, status OK|UNAVAILABLE|REFUSED, text, prompt_sha256, created_utc, is_approval:false,
authority}`.
* Prompts are redacted (e-mail addresses, home paths).
* Only loopback hosts are allowed.
* `as_approval()` always raises.
* `compare(a, b)` never approves; it only flags an item for a human.
