"""Kraken department task ledger: durable tasks, JSON messages, worker registry and an append-only audit trail.

Lifecycle (the only transitions the ledger accepts):

    QUEUED -> ASSIGNED -> RUNNING -> COMPLETED -> UNDER_REVIEW -> APPROVED
    failures: FAILED (attempts exhausted or permanent), BLOCKED (needs a decision), REJECTED (review said no)

Guarantees, all enforced here rather than by worker goodwill:
* Duplicate prevention: every task has an idempotency key; submitting the same key returns the existing task, and
  submitting it with a different payload raises.
* Ownership: a task names the role that may run it. Only a registered worker of that role can be assigned, and only
  the assigned worker can start, complete or fail it.
* Stage order: a task cannot be assigned while any dependency is not APPROVED.
* Independent review: the reviewer must be a registered worker of the task's designated reviewer role and must not be
  the worker that produced the result. No worker can approve its own output.
* Bounded execution: RUNNING tasks hold a lease that expires after the task's timeout; ``recover_expired`` returns
  them to QUEUED (safe retry) until ``max_attempts`` is used up, then marks them FAILED.
* Audit: every change is an event in ``events``. SQLite triggers make that table append-only.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

QUEUED, ASSIGNED, RUNNING, COMPLETED = "QUEUED", "ASSIGNED", "RUNNING", "COMPLETED"
UNDER_REVIEW, APPROVED = "UNDER_REVIEW", "APPROVED"
FAILED, BLOCKED, REJECTED = "FAILED", "BLOCKED", "REJECTED"
STATES = (QUEUED, ASSIGNED, RUNNING, COMPLETED, UNDER_REVIEW, APPROVED, FAILED, BLOCKED, REJECTED)
TERMINAL = {APPROVED, FAILED, REJECTED}
ALLOWED = {
    QUEUED: {ASSIGNED, BLOCKED},
    ASSIGNED: {RUNNING, QUEUED, BLOCKED},
    RUNNING: {COMPLETED, QUEUED, FAILED, BLOCKED},
    COMPLETED: {UNDER_REVIEW},
    UNDER_REVIEW: {APPROVED, REJECTED},
    BLOCKED: {QUEUED},
    APPROVED: set(), FAILED: set(), REJECTED: set(),
}
MAX_JSON = 2_000_000


class LedgerError(RuntimeError):
    """A request the ledger refuses (wrong state, wrong worker, duplicate key with new payload, ...)."""


def canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False, default=str)


def sha256_of(obj: Any) -> str:
    return hashlib.sha256(canonical(obj).encode()).hexdigest()


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="milliseconds")


_DDL = """
CREATE TABLE IF NOT EXISTS tasks (
  id TEXT PRIMARY KEY, idempotency_key TEXT NOT NULL UNIQUE, department TEXT NOT NULL,
  task_type TEXT NOT NULL, owner_role TEXT NOT NULL, reviewer_role TEXT NOT NULL,
  payload_json TEXT NOT NULL, payload_sha256 TEXT NOT NULL,
  state TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL,
  timeout_s REAL NOT NULL, assigned_to TEXT, lease_expires REAL,
  result_json TEXT, result_sha256 TEXT, reviewer TEXT, review_json TEXT, last_error TEXT,
  created_by TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL);
CREATE TABLE IF NOT EXISTS dependencies (task_id TEXT NOT NULL, depends_on TEXT NOT NULL,
  PRIMARY KEY (task_id, depends_on));
CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, task_id TEXT,
  actor TEXT NOT NULL, kind TEXT NOT NULL, detail_json TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS messages (id TEXT PRIMARY KEY, at REAL NOT NULL, sender TEXT NOT NULL,
  recipient TEXT NOT NULL, task_id TEXT, kind TEXT NOT NULL, body_json TEXT NOT NULL, body_sha256 TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS workers (name TEXT PRIMARY KEY, role TEXT NOT NULL, department TEXT NOT NULL,
  task_types_json TEXT NOT NULL, registered_at REAL NOT NULL, heartbeat_at REAL, state TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events
  BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events
  BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
CREATE TRIGGER IF NOT EXISTS messages_no_update BEFORE UPDATE ON messages
  BEGIN SELECT RAISE(ABORT, 'messages are append-only'); END;
CREATE TRIGGER IF NOT EXISTS messages_no_delete BEFORE DELETE ON messages
  BEGIN SELECT RAISE(ABORT, 'messages are append-only'); END;
"""


class Ledger:
    def __init__(self, path: str | Path, department: str, clock: Callable[[], float] = time.time):
        self.path, self.department, self.clock = str(path), department, clock
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._mem = sqlite3.connect(self.path, isolation_level=None) if self.path == ":memory:" else None
        conn = self._mem or sqlite3.connect(self.path, timeout=15, isolation_level=None)
        try:
            if self._mem is None:
                conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(_DDL)
        finally:
            if self._mem is None:
                conn.close()

    @contextmanager
    def _db(self):
        conn = self._mem or sqlite3.connect(self.path, timeout=15, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.execute("COMMIT")
        except BaseException:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            raise
        finally:
            if self._mem is None:
                conn.close()

    def _event(self, db, task_id: str | None, actor: str, kind: str, **detail) -> None:
        db.execute("INSERT INTO events(at,task_id,actor,kind,detail_json) VALUES(?,?,?,?,?)",
                   (self.clock(), task_id, actor, kind, canonical(detail)))

    # ---------------------------------------------------------------------------------------------- workers
    def register_worker(self, name: str, role: str, task_types: list[str]) -> None:
        with self._db() as db:
            row = db.execute("SELECT role FROM workers WHERE name=?", (name,)).fetchone()
            if row and row["role"] != role:
                raise LedgerError(f"worker {name} is already registered with role {row['role']}")
            db.execute("INSERT INTO workers(name,role,department,task_types_json,registered_at,state) "
                       "VALUES(?,?,?,?,?,?) ON CONFLICT(name) DO UPDATE SET task_types_json=excluded.task_types_json",
                       (name, role, self.department, canonical(sorted(task_types)), self.clock(), "IDLE"))
            if not row:
                self._event(db, None, name, "worker_registered", role=role, task_types=sorted(task_types))

    def heartbeat(self, name: str, state: str) -> None:
        if state not in ("STARTING", "IDLE", "BUSY", "STOPPED"):
            raise ValueError(f"bad worker state {state}")
        with self._db() as db:
            if db.execute("UPDATE workers SET heartbeat_at=?,state=? WHERE name=?",
                          (self.clock(), state, name)).rowcount != 1:
                raise LedgerError(f"unknown worker {name}")

    def workers(self) -> list[dict]:
        with self._db() as db:
            return [dict(r) for r in db.execute("SELECT * FROM workers ORDER BY name")]

    def _worker(self, db, name: str) -> sqlite3.Row:
        row = db.execute("SELECT * FROM workers WHERE name=?", (name,)).fetchone()
        if row is None:
            raise LedgerError(f"unknown worker {name}")
        return row

    # ------------------------------------------------------------------------------------------------ tasks
    def submit(self, task_type: str, payload: dict, *, idempotency_key: str, owner_role: str, reviewer_role: str,
               created_by: str, depends_on: tuple[str, ...] = (), max_attempts: int = 3,
               timeout_s: float = 3600.0) -> str:
        if owner_role == reviewer_role:
            raise LedgerError("the reviewer role must differ from the owner role")
        if not 1 <= max_attempts <= 10 or not 0 < timeout_s <= 86_400:
            raise ValueError("max_attempts must be 1..10 and timeout_s in (0, 86400]")
        body = canonical(payload)
        if len(body) > MAX_JSON:
            raise ValueError("payload too large")
        digest = sha256_of(payload)
        with self._db() as db:
            row = db.execute("SELECT id,payload_sha256 FROM tasks WHERE idempotency_key=?",
                             (idempotency_key,)).fetchone()
            if row:
                if row["payload_sha256"] != digest:
                    raise LedgerError(f"idempotency key {idempotency_key!r} reused with a different payload")
                self._event(db, row["id"], created_by, "duplicate_submission_ignored")
                return row["id"]
            for dep in depends_on:
                if db.execute("SELECT 1 FROM tasks WHERE id=?", (dep,)).fetchone() is None:
                    raise LedgerError(f"unknown dependency {dep}")
            tid, now = str(uuid.uuid4()), self.clock()
            db.execute("INSERT INTO tasks(id,idempotency_key,department,task_type,owner_role,reviewer_role,"
                       "payload_json,payload_sha256,state,max_attempts,timeout_s,created_by,created_at,updated_at) "
                       "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (tid, idempotency_key, self.department, task_type, owner_role, reviewer_role, body, digest,
                        QUEUED, max_attempts, timeout_s, created_by, now, now))
            for dep in depends_on:
                db.execute("INSERT INTO dependencies VALUES(?,?)", (tid, dep))
            self._event(db, tid, created_by, "submitted", task_type=task_type, owner_role=owner_role,
                        reviewer_role=reviewer_role, payload_sha256=digest, depends_on=list(depends_on))
            return tid

    def _move(self, db, tid: str, target: str, actor: str, **cols) -> sqlite3.Row:
        row = db.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
        if row is None:
            raise LedgerError(f"unknown task {tid}")
        if target not in ALLOWED[row["state"]]:
            raise LedgerError(f"invalid transition {row['state']} -> {target} for task {tid}")
        sets = ", ".join(f"{k}=?" for k in cols)
        db.execute(f"UPDATE tasks SET state=?, updated_at=?{', ' + sets if sets else ''} WHERE id=?",
                   (target, self.clock(), *cols.values(), tid))
        detail = {k: v for k, v in cols.items() if not k.endswith("_json")}
        self._event(db, tid, actor, "state", frm=row["state"], to=target, **detail)
        return row

    def assign(self, tid: str, worker: str, actor: str) -> None:
        with self._db() as db:
            w, t = self._worker(db, worker), self._task(db, tid)
            if w["role"] != t["owner_role"]:
                raise LedgerError(f"{worker} has role {w['role']}; task {t['task_type']} needs {t['owner_role']}")
            if t["task_type"] not in json.loads(w["task_types_json"]):
                raise LedgerError(f"{worker} is not permitted to run {t['task_type']}")
            unmet = [r["depends_on"] for r in db.execute(
                "SELECT d.depends_on FROM dependencies d JOIN tasks t ON t.id=d.depends_on "
                "WHERE d.task_id=? AND t.state<>?", (tid, APPROVED))]
            if unmet:
                raise LedgerError(f"task {tid} has dependencies that are not APPROVED: {unmet}")
            self._move(db, tid, ASSIGNED, actor, assigned_to=worker)

    def start(self, tid: str, worker: str) -> dict:
        with self._db() as db:
            t = self._task(db, tid)
            if t["assigned_to"] != worker:
                raise LedgerError(f"task {tid} is assigned to {t['assigned_to']}, not {worker}")
            self._move(db, tid, RUNNING, worker, attempts=t["attempts"] + 1,
                       lease_expires=self.clock() + t["timeout_s"])
            return self._decode(self._task(db, tid))

    def complete(self, tid: str, worker: str, result: dict) -> str:
        body = canonical(result)
        if len(body) > MAX_JSON:
            raise ValueError("result too large")
        with self._db() as db:
            t = self._task(db, tid)
            if t["state"] != RUNNING or t["assigned_to"] != worker:
                raise LedgerError(f"{worker} cannot complete task {tid} in state {t['state']}")
            if t["lease_expires"] is not None and self.clock() > t["lease_expires"]:
                raise LedgerError(f"lease for task {tid} expired; the result is not accepted")
            digest = sha256_of(result)
            self._move(db, tid, COMPLETED, worker, result_json=body, result_sha256=digest, lease_expires=None)
            return digest

    def fail(self, tid: str, worker: str, error: str, *, retryable: bool = True, block: bool = False) -> str:
        with self._db() as db:
            t = self._task(db, tid)
            if t["state"] != RUNNING or t["assigned_to"] != worker:
                raise LedgerError(f"{worker} cannot fail task {tid} in state {t['state']}")
            if block:
                target = BLOCKED
            elif retryable and t["attempts"] < t["max_attempts"]:
                target = QUEUED
            else:
                target = FAILED
            self._move(db, tid, target, worker, last_error=error[:2000], assigned_to=None, lease_expires=None)
            return target

    def request_review(self, tid: str, actor: str) -> None:
        with self._db() as db:
            self._move(db, tid, UNDER_REVIEW, actor)

    def review(self, tid: str, reviewer: str, approve: bool, review: dict) -> str:
        with self._db() as db:
            t, w = self._task(db, tid), self._worker(db, reviewer)
            if t["state"] != UNDER_REVIEW:
                raise LedgerError(f"task {tid} is {t['state']}, not UNDER_REVIEW")
            if w["role"] != t["reviewer_role"]:
                raise LedgerError(f"{reviewer} ({w['role']}) is not the designated reviewer role {t['reviewer_role']}")
            if reviewer == t["assigned_to"] or w["role"] == t["owner_role"]:
                raise LedgerError("a worker cannot review its own output")
            target = APPROVED if approve else REJECTED
            self._move(db, tid, target, reviewer, reviewer=reviewer, review_json=canonical(review))
            return target

    def block(self, tid: str, actor: str, reason: str) -> None:
        with self._db() as db:
            self._move(db, tid, BLOCKED, actor, last_error=reason[:2000], assigned_to=None, lease_expires=None)

    def requeue_blocked(self, tid: str, actor: str) -> None:
        with self._db() as db:
            self._move(db, tid, QUEUED, actor)

    def recover_expired(self, actor: str = "supervisor") -> list[tuple[str, str]]:
        """Return RUNNING tasks whose lease expired to QUEUED (or FAILED when attempts are used up)."""
        out = []
        with self._db() as db:
            now = self.clock()
            rows = db.execute("SELECT * FROM tasks WHERE state=? AND lease_expires IS NOT NULL AND lease_expires<?",
                              (RUNNING, now)).fetchall()
            for t in rows:
                target = QUEUED if t["attempts"] < t["max_attempts"] else FAILED
                self._move(db, t["id"], target, actor, last_error="lease expired (timeout or crash)",
                           assigned_to=None, lease_expires=None)
                out.append((t["id"], target))
        return out

    # ---------------------------------------------------------------------------------------------- queries
    def _task(self, db, tid: str) -> sqlite3.Row:
        row = db.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
        if row is None:
            raise LedgerError(f"unknown task {tid}")
        return row

    @staticmethod
    def _decode(row) -> dict:
        d = dict(row)
        d["payload"] = json.loads(d.pop("payload_json"))
        r = d.pop("result_json")
        d["result"] = json.loads(r) if r else None
        v = d.pop("review_json")
        d["review"] = json.loads(v) if v else None
        return d

    def task(self, tid: str) -> dict:
        with self._db() as db:
            return self._decode(self._task(db, tid))

    def tasks(self, state: str | None = None) -> list[dict]:
        with self._db() as db:
            sql, args = "SELECT * FROM tasks", ()
            if state:
                sql, args = sql + " WHERE state=?", (state,)
            return [self._decode(r) for r in db.execute(sql + " ORDER BY created_at, id", args)]

    def counts(self) -> dict[str, int]:
        with self._db() as db:
            got = dict(db.execute("SELECT state, COUNT(*) FROM tasks GROUP BY state").fetchall())
        return {s: got.get(s, 0) for s in STATES}

    def events(self, task_id: str | None = None) -> list[dict]:
        with self._db() as db:
            sql, args = "SELECT * FROM events", ()
            if task_id:
                sql, args = sql + " WHERE task_id=?", (task_id,)
            return [{**dict(r), "detail": json.loads(r["detail_json"]), "at_utc": _iso(r["at"])}
                    for r in db.execute(sql + " ORDER BY seq", args)]

    # --------------------------------------------------------------------------------------------- messages
    def send(self, sender: str, recipient: str, kind: str, body: dict, task_id: str | None = None) -> dict:
        """Store a JSON message; returns the message envelope (id, timestamps, provenance hash)."""
        enc = canonical(body)
        if len(enc) > 200_000:
            raise ValueError("message too large")
        msg = {"id": str(uuid.uuid4()), "at": self.clock(), "sender": sender, "recipient": recipient,
               "task_id": task_id, "kind": kind, "body": body, "body_sha256": sha256_of(body),
               "department": self.department}
        with self._db() as db:
            self._worker(db, sender)
            db.execute("INSERT INTO messages VALUES(?,?,?,?,?,?,?,?)",
                       (msg["id"], msg["at"], sender, recipient, task_id, kind, enc, msg["body_sha256"]))
        return msg

    def messages(self, recipient: str | None = None, task_id: str | None = None) -> list[dict]:
        with self._db() as db:
            sql, args = "SELECT * FROM messages WHERE 1=1", []
            if recipient:
                sql += " AND recipient IN (?, '*')"
                args.append(recipient)
            if task_id:
                sql += " AND task_id=?"
                args.append(task_id)
            rows = db.execute(sql + " ORDER BY at, id", args).fetchall()
        return [{**{k: r[k] for k in ("id", "at", "sender", "recipient", "task_id", "kind", "body_sha256")},
                 "body": json.loads(r["body_json"])} for r in rows]
