"""HQ store (SQLite, one file, WAL): worker registry, task lifecycle, messages, approvals and audit trail.

Lifecycle::

    QUEUED -> ASSIGNED -> RUNNING -> COMPLETED -> UNDER_REVIEW -> APPROVED | REJECTED
    and FAILED, BLOCKED, CANCELLED.

Rules enforced here, not by callers:

* Every state change is one transaction checked against ``TRANSITIONS`` and appended to ``task_events``.
  ``task_events``, ``audit`` and ``approval_events`` are append-only (UPDATE and DELETE raise in SQLite).
* Duplicate prevention: an idempotency key maps to one task; the same key with a different payload is refused.
* Ownership: only the worker the task is assigned to can start it, and only with the claim token it was given can
  it renew the lease or report a result. A result from a worker that lost the task (crashed and was replaced) is
  refused.
* Review: the reviewer must be a different worker, and for external agents a different agent, from the author.
* Approvals can only be decided by the actor ``owner``. No registered worker or agent name is accepted, and a
  decision must repeat the first 12 characters of the arguments' SHA-256.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import sqlite3
import threading
import time
import uuid
from pathlib import Path

STATES = ("QUEUED", "ASSIGNED", "RUNNING", "COMPLETED", "UNDER_REVIEW", "APPROVED", "REJECTED", "FAILED", "BLOCKED",
          "CANCELLED")
TERMINAL = {"APPROVED", "REJECTED", "FAILED", "CANCELLED"}
DEAD_END = {"REJECTED", "FAILED", "BLOCKED", "CANCELLED"}          # a dependency in one of these stops dependants
TRANSITIONS = {
    "QUEUED": {"ASSIGNED", "BLOCKED", "CANCELLED"},
    "ASSIGNED": {"RUNNING", "QUEUED", "BLOCKED", "CANCELLED", "FAILED"},
    "RUNNING": {"COMPLETED", "FAILED", "BLOCKED", "QUEUED", "CANCELLED"},
    "COMPLETED": {"UNDER_REVIEW", "CANCELLED"},
    "UNDER_REVIEW": {"APPROVED", "REJECTED", "ASSIGNED", "CANCELLED"},
    "BLOCKED": {"QUEUED"},                  # only to release a task that waited for an owner approval
    "APPROVED": set(), "REJECTED": set(), "FAILED": set(), "CANCELLED": set(),
}
WORKER_STATUSES = ("ONLINE", "IDLE", "BUSY", "OFFLINE", "ERROR", "RECOVERING")
LIVE = ("ONLINE", "IDLE", "BUSY")
SENSITIVE_ACTIONS = {
    "risk_config_change": "change to a risk configuration",
    "credentialed_data_provider": "new data provider that requires credentials",
    "live_trading": "live trading capability",
    "paid_service": "paid service or subscription",
    "production_deployment": "production deployment (including a new scheduled task)",
    "protected_database_change": "change to a protected database (for example the live jarvis.db)",
    "strategy_promotion": "promotion of a strategy (for example to paper trading)",
}
MESSAGE_KINDS = {
    # kind: required body keys
    "task_assigned": ("task_id",), "review_requested": ("task_id",), "review_result": ("task_id", "verdict"),
    "work_request": ("task_type", "reason"), "work_result": ("task_id", "state"), "error_report": ("error",),
    "escalation": ("task_id", "reason"), "note": ("text",),
    "ai_assignment": ("task_id", "packet_sha256"), "ai_submission": ("task_id", "response_sha256"),
}
MAX_CHAIN_DEPTH = 3
OWNER = "owner"
SYSTEM = ("hq-supervisor", OWNER)

SCHEMA = """
CREATE TABLE IF NOT EXISTS workers(
  name TEXT PRIMARY KEY, department TEXT NOT NULL, role TEXT NOT NULL, kind TEXT NOT NULL, source TEXT,
  status TEXT NOT NULL, pid INTEGER, run_id TEXT, started REAL, stopped REAL, last_heartbeat REAL,
  current_task TEXT, task_started REAL, last_success_task TEXT, last_success_at REAL, last_error TEXT,
  health_json TEXT, restarts INTEGER NOT NULL DEFAULT 0, recovery_status TEXT, note TEXT, updated REAL);
CREATE TABLE IF NOT EXISTS tasks(
  id TEXT PRIMARY KEY, idem_key TEXT UNIQUE NOT NULL, type TEXT NOT NULL, department TEXT NOT NULL,
  role TEXT NOT NULL, reviewer_role TEXT, owner TEXT, reviewer TEXT, priority INTEGER NOT NULL DEFAULT 50,
  payload_json TEXT NOT NULL, payload_sha TEXT NOT NULL, inputs_json TEXT NOT NULL, depends_json TEXT NOT NULL,
  state TEXT NOT NULL, created REAL NOT NULL, assigned_at REAL, started_at REAL, finished_at REAL, updated REAL,
  lease_expires REAL, claim_token TEXT, attempts INTEGER NOT NULL DEFAULT 0, max_attempts INTEGER NOT NULL,
  max_runtime_s REAL NOT NULL, lease_extensions INTEGER NOT NULL DEFAULT 0, result_json TEXT, output_ref TEXT,
  output_sha TEXT, error TEXT, review_json TEXT, revision INTEGER NOT NULL DEFAULT 0, max_revisions INTEGER
  NOT NULL DEFAULT 0, author TEXT, requested_by TEXT, parent_task TEXT, approval_id TEXT, cycle_id TEXT,
  cancel_requested INTEGER NOT NULL DEFAULT 0, escalated INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS task_events(
  task_id TEXT NOT NULL, at REAL NOT NULL, actor TEXT NOT NULL, from_state TEXT, to_state TEXT NOT NULL, note TEXT);
CREATE TABLE IF NOT EXISTS messages(
  id TEXT PRIMARY KEY, at REAL NOT NULL, sender TEXT NOT NULL, recipient TEXT NOT NULL, kind TEXT NOT NULL,
  task_id TEXT, body_json TEXT NOT NULL, chain_id TEXT NOT NULL, parent_id TEXT, depth INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS receipts(message_id TEXT NOT NULL, worker TEXT NOT NULL, at REAL NOT NULL,
  PRIMARY KEY(message_id, worker));
CREATE TABLE IF NOT EXISTS approvals(
  id TEXT PRIMARY KEY, created REAL NOT NULL, action TEXT NOT NULL, summary TEXT NOT NULL, args_json TEXT NOT NULL,
  args_sha TEXT NOT NULL, requested_by TEXT NOT NULL, state TEXT NOT NULL, decided_by TEXT, decided_at REAL,
  note TEXT, consumed_at REAL);
CREATE TABLE IF NOT EXISTS approval_events(approval_id TEXT NOT NULL, at REAL NOT NULL, actor TEXT NOT NULL,
  event TEXT NOT NULL, note TEXT);
CREATE TABLE IF NOT EXISTS audit(at REAL NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, detail TEXT);
CREATE TABLE IF NOT EXISTS cycles(id TEXT PRIMARY KEY, started REAL, finished REAL, status TEXT,
  summary_json TEXT);
CREATE INDEX IF NOT EXISTS ix_tasks_state ON tasks(state);
CREATE INDEX IF NOT EXISTS ix_events_task ON task_events(task_id);
"""
APPEND_ONLY = ("task_events", "audit", "approval_events", "messages", "receipts")
CROSS_DEPARTMENT = "jarvis_ops"     # the only department whose workers may request work in another department


class StoreError(RuntimeError):
    pass


class DuplicateConflict(StoreError):
    pass


class NotOwner(StoreError):
    pass


class MessageRejected(StoreError):
    pass


class ApprovalError(StoreError):
    pass


def sha_json(o) -> str:
    return hashlib.sha256(json.dumps(o, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _j(o) -> str:
    return json.dumps(o, sort_keys=True)


class HQStore:
    def __init__(self, path: Path, clock=time.time):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.clock = clock
        self._lock = threading.RLock()            # one transaction at a time on this connection
        self.con = sqlite3.connect(str(self.path), timeout=30, isolation_level=None, check_same_thread=False)
        self.con.row_factory = sqlite3.Row
        self.con.execute("PRAGMA journal_mode=WAL")
        self.con.execute("PRAGMA busy_timeout=30000")
        self.con.executescript(SCHEMA)
        for t in APPEND_ONLY:
            for op in ("UPDATE", "DELETE"):
                self.con.execute(f"CREATE TRIGGER IF NOT EXISTS {t}_no_{op.lower()} BEFORE {op} ON {t} "
                                 f"BEGIN SELECT RAISE(ABORT, '{t} is append-only'); END")

    def close(self):
        self.con.close()

    # ------------------------------------------------------------------------------------------- transactions
    def _tx(self):
        store = self

        class Tx:
            def __enter__(self):
                store._lock.acquire()
                try:
                    store.con.execute("BEGIN IMMEDIATE")
                except BaseException:
                    store._lock.release()
                    raise
                return store.con

            def __exit__(self, et, ev, tb):
                try:
                    store.con.execute("ROLLBACK" if et else "COMMIT")
                finally:
                    store._lock.release()
        return Tx()

    def audit(self, actor: str, action: str, detail=None, con=None):
        (con or self.con).execute("INSERT INTO audit VALUES(?,?,?,?)", (self.clock(), actor, action,
                                                                         None if detail is None else _j(detail)))

    def integrity(self) -> dict:
        names = {r[0] for r in self.con.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
        need = {f"{t}_no_{op}" for t in APPEND_ONLY for op in ("update", "delete")}
        return {"append_only_triggers": len(need & names), "expected": len(need), "ok": need <= names}

    # -------------------------------------------------------------------------------------------- registry
    def register(self, name: str, department: str, role: str, kind: str = "process", source: str = "hq",
                 status: str = "OFFLINE", note: str | None = None, **fields) -> None:
        if status not in WORKER_STATUSES:
            raise StoreError(f"unknown worker status {status}")
        now = self.clock()
        with self._tx() as con:
            row = con.execute("SELECT name, department, role FROM workers WHERE name=?", (name,)).fetchone()
            if row and (row["department"], row["role"]) != (department, role):
                raise StoreError(f"worker {name} is already registered as {row['department']}/{row['role']}")
            if row is None:
                con.execute("INSERT INTO workers(name,department,role,kind,source,status,note,updated) "
                            "VALUES(?,?,?,?,?,?,?,?)", (name, department, role, kind, source, status, note, now))
                self.audit("hq", "register", {"worker": name, "department": department, "role": role, "kind": kind},
                           con)
            else:
                con.execute("UPDATE workers SET kind=?, source=?, status=?, note=?, updated=? WHERE name=?",
                            (kind, source, status, note, now, name))
            if fields:
                self._set_worker(con, name, **fields)

    def _set_worker(self, con, name, **f):
        r = con.execute("SELECT kind FROM workers WHERE name=?", (name,)).fetchone()
        if r is None:
            return
        if r["kind"] == "external":         # external agents are never shown as running; they are relayed manually
            f.pop("status", None)
        f["updated"] = self.clock()
        cols = ", ".join(f"{k}=?" for k in f)
        con.execute(f"UPDATE workers SET {cols} WHERE name=?", (*f.values(), name))

    def set_worker(self, name: str, **f) -> None:
        if "status" in f and f["status"] not in WORKER_STATUSES:
            raise StoreError(f"unknown worker status {f['status']}")
        with self._tx() as con:
            self._set_worker(con, name, **f)

    def worker(self, name: str) -> dict | None:
        r = self.con.execute("SELECT * FROM workers WHERE name=?", (name,)).fetchone()
        return dict(r) if r else None

    def workers(self) -> list[dict]:
        return [dict(r) for r in self.con.execute("SELECT * FROM workers ORDER BY department, name")]

    def heartbeat(self, name: str, lease_s: float, token: str | None = None) -> dict:
        """Worker heartbeat. Renews the lease of the worker's running task if the claim token still matches, and
        returns whether that task has been asked to stop."""
        now = self.clock()
        with self._tx() as con:
            self._set_worker(con, name, last_heartbeat=now)
            if not token:
                return {"cancel": False}
            t = con.execute("SELECT id, state, cancel_requested FROM tasks WHERE claim_token=?", (token,)).fetchone()
            if t is None or t["state"] not in ("RUNNING", "UNDER_REVIEW"):
                return {"cancel": True, "lost": True}
            con.execute("UPDATE tasks SET lease_expires=? WHERE id=?", (now + lease_s, t["id"]))
            return {"cancel": bool(t["cancel_requested"])}

    # ------------------------------------------------------------------------------------------------ tasks
    def submit(self, type: str, department: str, role: str, payload: dict, idem_key: str, *,
               reviewer_role: str | None, priority: int = 50, inputs: dict | None = None,
               depends: list[str] = (), max_attempts: int = 3, max_runtime_s: float = 1800, requested_by: str = "hq",
               parent_task: str | None = None, cycle_id: str | None = None, max_revisions: int = 0,
               approval_action: str | None = None, state: str = "QUEUED", owner: str | None = None) -> str:
        """Create a task, or return the existing one for the same idempotency key and payload."""
        psha = sha_json(payload)
        now = self.clock()
        with self._tx() as con:
            r = con.execute("SELECT id, payload_sha FROM tasks WHERE idem_key=?", (idem_key,)).fetchone()
            if r:
                if r["payload_sha"] != psha:
                    raise DuplicateConflict(f"idempotency key {idem_key!r} reused with a different payload")
                return r["id"]
            for d in depends:
                if not con.execute("SELECT 1 FROM tasks WHERE id=?", (d,)).fetchone():
                    raise StoreError(f"unknown dependency {d}")
            tid = str(uuid.uuid4())
            appr = None
            if approval_action:
                appr = self._request_approval(con, approval_action, f"task {type}", {"task": tid, "type": type,
                                                                                    "payload": payload}, requested_by)
                state = "BLOCKED"
            con.execute(
                "INSERT INTO tasks(id,idem_key,type,department,role,reviewer_role,owner,priority,payload_json,"
                "payload_sha,inputs_json,depends_json,state,created,updated,max_attempts,max_runtime_s,requested_by,"
                "parent_task,cycle_id,max_revisions,approval_id,error) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,"
                "?,?,?)",
                (tid, idem_key, type, department, role, reviewer_role, owner, priority, _j(payload), psha,
                 _j(inputs or {}), _j(list(depends)), state, now, now, max_attempts, max_runtime_s, requested_by,
                 parent_task, cycle_id, max_revisions, appr, "awaiting owner approval " + appr if appr else None))
            con.execute("INSERT INTO task_events VALUES(?,?,?,?,?,?)",
                        (tid, now, requested_by, None, state, f"submitted (key {idem_key})"))
            return tid

    def task(self, tid: str) -> dict | None:
        r = self.con.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
        if not r:
            return None
        d = dict(r)
        for k in ("payload_json", "inputs_json", "depends_json", "result_json", "review_json"):
            d[k[:-5]] = json.loads(d[k]) if d[k] else None
        return d

    def tasks(self, where: str = "1=1", args=(), order: str = "created") -> list[dict]:
        return [self.task(r[0]) for r in self.con.execute(f"SELECT id FROM tasks WHERE {where} ORDER BY {order}",
                                                            args)]

    def events(self, tid: str) -> list[dict]:
        return [dict(r) for r in self.con.execute("SELECT * FROM task_events WHERE task_id=? ORDER BY rowid", (tid,))]

    def counts(self) -> dict:
        c = {s: 0 for s in STATES}
        for s, n in self.con.execute("SELECT state, COUNT(*) FROM tasks GROUP BY state"):
            c[s] = n
        return c

    def _move(self, con, tid, to, actor, note=None, expect=None, **fields):
        r = con.execute("SELECT state FROM tasks WHERE id=?", (tid,)).fetchone()
        if r is None:
            raise StoreError(f"unknown task {tid}")
        cur = r["state"]
        if expect and cur not in (expect if isinstance(expect, (set, tuple, list)) else {expect}):
            raise StoreError(f"task {tid} is {cur}, expected {expect}")
        if to not in TRANSITIONS[cur]:
            raise StoreError(f"illegal transition {cur} -> {to} for task {tid}")
        now = self.clock()
        fields.update(state=to, updated=now)
        cols = ", ".join(f"{k}=?" for k in fields)
        con.execute(f"UPDATE tasks SET {cols} WHERE id=?", (*fields.values(), tid))
        con.execute("INSERT INTO task_events VALUES(?,?,?,?,?,?)", (tid, now, actor, cur, to, note))

    def move(self, tid, to, actor, note=None, expect=None, **fields):
        with self._tx() as con:
            self._move(con, tid, to, actor, note, expect, **fields)

    def assign(self, tid: str, worker: str, actor: str = "hq-supervisor") -> None:
        with self._tx() as con:
            self._move(con, tid, "ASSIGNED", actor, f"assigned to {worker}", "QUEUED", owner=worker,
                       assigned_at=self.clock(), claim_token=None, lease_expires=self.clock() + 60)
            self._send(con, actor, worker, "task_assigned", {"task_id": tid}, tid)

    def start(self, tid: str, worker: str, lease_s: float) -> str:
        """The assigned worker starts its task; returns the claim token needed for every later call."""
        tok = secrets.token_hex(16)
        now = self.clock()
        with self._tx() as con:
            t = con.execute("SELECT owner, state, attempts FROM tasks WHERE id=?", (tid,)).fetchone()
            if t is None or t["owner"] != worker or t["state"] != "ASSIGNED":
                raise NotOwner(f"{worker} cannot start task {tid}")
            self._move(con, tid, "RUNNING", worker, f"attempt {t['attempts'] + 1}", "ASSIGNED", claim_token=tok,
                       started_at=now, lease_expires=now + lease_s, attempts=t["attempts"] + 1, cancel_requested=0)
            self._set_worker(con, worker, status="BUSY", current_task=tid, task_started=now)
        return tok

    def _owned(self, con, tid, worker, token, state="RUNNING"):
        t = con.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
        if t is None or t["claim_token"] != token or t["state"] != state or \
                (state == "RUNNING" and t["owner"] != worker) or (state == "UNDER_REVIEW" and t["reviewer"] != worker):
            raise NotOwner(f"{worker} no longer holds task {tid}; its result is refused")
        return t

    def finish(self, tid: str, worker: str, token: str, outcome: str, *, result=None, error: str | None = None,
               output_ref: str | None = None, output_sha: str | None = None) -> str:
        """Report the outcome of a run: OK, BLOCKED, TRANSIENT or FAILED. Returns the task's new state."""
        now = self.clock()
        with self._tx() as con:
            t = self._owned(con, tid, worker, token)
            common = dict(result_json=_j(result) if result is not None else None, error=error, claim_token=None,
                          lease_expires=None)
            if outcome == "OK":
                self._move(con, tid, "COMPLETED", worker, "completed", finished_at=now, output_ref=output_ref,
                           output_sha=output_sha, **common)
                self._set_worker(con, worker, status="IDLE", current_task=None, task_started=None,
                                 last_success_task=tid, last_success_at=now)
                new = "COMPLETED"
            elif outcome == "BLOCKED":
                self._move(con, tid, "BLOCKED", worker, error, finished_at=now, **common)
                self._set_worker(con, worker, status="IDLE", current_task=None, task_started=None)
                new = "BLOCKED"
            else:
                retry = t["attempts"] < t["max_attempts"]
                new = "QUEUED" if retry else "FAILED"
                note = f"{outcome}: {error}" + (" (retry)" if retry else " (attempts exhausted)")
                self._move(con, tid, new, worker, note, owner=None if retry else t["owner"],
                           finished_at=None if retry else now, **common)
                self._set_worker(con, worker, status="IDLE", current_task=None, task_started=None,
                                 last_error=f"{t['type']}: {error}")
            self._send(con, worker, "hq-supervisor", "work_result", {"task_id": tid, "state": new}, tid)
            return new

    def to_review(self, tid: str, reviewer: str, actor: str = "hq-supervisor") -> None:
        with self._tx() as con:
            t = con.execute("SELECT owner, author, state FROM tasks WHERE id=?", (tid,)).fetchone()
            if reviewer in (t["owner"], t["author"]):
                raise StoreError(f"{reviewer} authored task {tid} and cannot review it")
            if t["state"] == "COMPLETED":
                self._move(con, tid, "UNDER_REVIEW", actor, f"review by {reviewer}", reviewer=reviewer,
                           claim_token=None, lease_expires=self.clock() + 60)
            else:
                con.execute("UPDATE tasks SET reviewer=?, claim_token=NULL, lease_expires=? WHERE id=? AND "
                            "state='UNDER_REVIEW'", (reviewer, self.clock() + 60, tid))
                con.execute("INSERT INTO task_events VALUES(?,?,?,?,?,?)",
                            (tid, self.clock(), actor, "UNDER_REVIEW", "UNDER_REVIEW", f"reviewer now {reviewer}"))
            self._send(con, actor, reviewer, "review_requested", {"task_id": tid}, tid)

    def start_review(self, tid: str, reviewer: str, lease_s: float) -> str:
        tok = secrets.token_hex(16)
        with self._tx() as con:
            t = con.execute("SELECT reviewer, state, claim_token FROM tasks WHERE id=?", (tid,)).fetchone()
            if t is None or t["state"] != "UNDER_REVIEW" or t["reviewer"] != reviewer or t["claim_token"]:
                raise NotOwner(f"{reviewer} cannot review task {tid}")
            con.execute("UPDATE tasks SET claim_token=?, lease_expires=? WHERE id=?", (tok, self.clock() + lease_s,
                                                                                     tid))
            self._set_worker(con, reviewer, status="BUSY", current_task=tid, task_started=self.clock())
        return tok

    def finish_review(self, tid: str, reviewer: str, token: str, verdict: str, reasons: list[str]) -> str:
        if verdict not in ("APPROVED", "REJECTED"):
            raise StoreError("verdict must be APPROVED or REJECTED")
        now = self.clock()
        with self._tx() as con:
            t = self._owned(con, tid, reviewer, token, "UNDER_REVIEW")
            rev = {"reviewer": reviewer, "verdict": verdict, "reasons": reasons, "at": now, "revision": t["revision"]}
            new = verdict
            if verdict == "REJECTED" and t["revision"] < t["max_revisions"]:
                new = "ASSIGNED"            # returned to its author for correction
                self._move(con, tid, "ASSIGNED", reviewer, "returned for correction: " + "; ".join(reasons),
                           review_json=_j(rev), revision=t["revision"] + 1, reviewer=None, claim_token=None,
                           lease_expires=None, owner=t["author"] or t["owner"])
            else:
                self._move(con, tid, verdict, reviewer, "; ".join(reasons) or verdict, review_json=_j(rev),
                           claim_token=None, lease_expires=None, finished_at=now)
            self._set_worker(con, reviewer, status="IDLE", current_task=None, task_started=None,
                             last_success_task=tid, last_success_at=now)
            self._send(con, reviewer, "hq-supervisor", "review_result", {"task_id": tid, "verdict": verdict,
                                                                        "reasons": reasons}, tid)
            return new

    def request_cancel(self, tid: str, actor: str, reason: str) -> None:
        with self._tx() as con:
            t = con.execute("SELECT state FROM tasks WHERE id=?", (tid,)).fetchone()
            if t["state"] in ("QUEUED", "ASSIGNED", "COMPLETED", "UNDER_REVIEW"):
                self._move(con, tid, "CANCELLED", actor, reason, finished_at=self.clock(), claim_token=None)
            elif t["state"] == "RUNNING":
                con.execute("UPDATE tasks SET cancel_requested=1 WHERE id=?", (tid,))
                con.execute("INSERT INTO task_events VALUES(?,?,?,?,?,?)",
                            (tid, self.clock(), actor, "RUNNING", "RUNNING", f"cancel requested: {reason}"))

    # ---------------------------------------------------------------------------------------------- messages
    def _participants(self, con) -> set[str]:
        return {r[0] for r in con.execute("SELECT name FROM workers")} | set(SYSTEM)

    def _send(self, con, sender, recipient, kind, body, task_id=None, parent_id=None) -> str:
        if kind not in MESSAGE_KINDS:
            raise MessageRejected(f"unknown message kind {kind!r}")
        miss = [k for k in MESSAGE_KINDS[kind] if k not in body]
        if miss:
            raise MessageRejected(f"{kind} body is missing {miss}")
        who = self._participants(con)
        if sender not in who:
            raise MessageRejected(f"unknown sender {sender!r}")
        if recipient not in who:
            raise MessageRejected(f"unknown recipient {recipient!r}")
        if sender == recipient:
            raise MessageRejected("a worker cannot message itself")
        if recipient == OWNER and kind != "escalation":
            raise MessageRejected("only escalations go to the owner")
        chain, depth, seen = None, 0, set()
        if parent_id:
            p = con.execute("SELECT chain_id, depth FROM messages WHERE id=?", (parent_id,)).fetchone()
            if p is None:
                raise MessageRejected(f"unknown parent message {parent_id}")
            chain, depth = p["chain_id"], p["depth"] + 1
            seen = {r[0] for r in con.execute("SELECT sender FROM messages WHERE chain_id=?", (chain,))}
            if depth > MAX_CHAIN_DEPTH:
                raise MessageRejected(f"message chain deeper than {MAX_CHAIN_DEPTH}")
            if recipient in seen and kind in ("work_request",):
                raise MessageRejected(f"circular request: {recipient} is already in this chain")
        mid = str(uuid.uuid4())
        con.execute("INSERT INTO messages VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (mid, self.clock(), sender, recipient, kind, task_id, _j(body), chain or mid, parent_id, depth))
        return mid

    def send(self, sender, recipient, kind, body, task_id=None, parent_id=None) -> str:
        with self._tx() as con:
            return self._send(con, sender, recipient, kind, body, task_id, parent_id)

    def inbox(self, worker: str, unacked_only: bool = True) -> list[dict]:
        q = ("SELECT m.* FROM messages m LEFT JOIN receipts r ON r.message_id=m.id AND r.worker=? "
             "WHERE m.recipient=?" + (" AND r.message_id IS NULL" if unacked_only else "") + " ORDER BY m.rowid")
        return [dict(r, body=json.loads(r["body_json"])) for r in self.con.execute(q, (worker, worker))]

    def ack(self, message_id: str, worker: str) -> bool:
        with self._tx() as con:
            if con.execute("SELECT 1 FROM receipts WHERE message_id=? AND worker=?", (message_id, worker)).fetchone():
                return False
            con.execute("INSERT INTO receipts VALUES(?,?,?)", (message_id, worker, self.clock()))
            return True

    def messages(self, task_id: str | None = None) -> list[dict]:
        q, a = ("SELECT * FROM messages WHERE task_id=? ORDER BY rowid", (task_id,)) if task_id else \
            ("SELECT * FROM messages ORDER BY rowid", ())
        return [dict(r, body=json.loads(r["body_json"])) for r in self.con.execute(q, a)]

    def request_work(self, requester: str, parent_message: str | None, task_type: str, department: str, role: str,
                     payload: dict, reason: str, reviewer_role: str, parent_task: str | None = None) -> str:
        """A worker asks another role for work. Creates a task with provenance and a validated message."""
        with self._tx() as con:
            w = con.execute("SELECT role, department FROM workers WHERE name=?", (requester,)).fetchone()
            if w is None:
                raise MessageRejected(f"unknown requester {requester}")
            if w["role"] == role:
                raise MessageRejected("a worker cannot request work from its own role")
            # department isolation: a department worker may only ask for work in its own department; only the
            # HQ's own operations department (jarvis_ops) coordinates across departments
            if w["department"] not in (department, CROSS_DEPARTMENT):
                raise MessageRejected(f"{requester} ({w['department']}) cannot request {department} work")
            targets = [r[0] for r in con.execute("SELECT name FROM workers WHERE role=? AND department=? ORDER BY name",
                                                 (role, department))]
            if not targets:
                raise MessageRejected(f"no {department} worker has role {role}")
            mid = self._send(con, requester, targets[0], "work_request", {"task_type": task_type, "reason": reason},
                             parent_task, parent_message)
        return self.submit(task_type, department, role, payload, f"req:{mid}", reviewer_role=reviewer_role,
                           requested_by=requester, parent_task=parent_task,
                           inputs={"requested_by": requester, "request_message": mid, "reason": reason})

    # --------------------------------------------------------------------------------------------- approvals
    def _request_approval(self, con, action, summary, args, requested_by) -> str:
        if action not in SENSITIVE_ACTIONS:
            raise ApprovalError(f"{action!r} is not a sensitive action category")
        asha = sha_json(args)
        r = con.execute("SELECT id FROM approvals WHERE action=? AND args_sha=? AND state='PENDING'",
                        (action, asha)).fetchone()
        if r:
            return r["id"]
        aid = "appr-" + uuid.uuid4().hex[:12]
        con.execute("INSERT INTO approvals VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (aid, self.clock(), action, summary, _j(args), asha, requested_by, "PENDING", None, None, None,
                     None))
        con.execute("INSERT INTO approval_events VALUES(?,?,?,?,?)", (aid, self.clock(), requested_by, "REQUESTED",
                                                                      summary))
        return aid

    def request_approval(self, action: str, summary: str, args: dict, requested_by: str) -> str:
        with self._tx() as con:
            return self._request_approval(con, action, summary, args, requested_by)

    def approvals(self, state: str | None = None) -> list[dict]:
        q, a = ("SELECT * FROM approvals WHERE state=? ORDER BY created", (state,)) if state else \
            ("SELECT * FROM approvals ORDER BY created", ())
        return [dict(r, args=json.loads(r["args_json"])) for r in self.con.execute(q, a)]

    def decide(self, aid: str, decision: str, actor: str, confirm_sha_prefix: str, note: str = "") -> None:
        if decision not in ("APPROVED", "DENIED"):
            raise ApprovalError("decision must be APPROVED or DENIED")
        with self._tx() as con:
            if actor != OWNER or actor in {r[0] for r in con.execute("SELECT name FROM workers")}:
                raise ApprovalError(f"only the owner can decide approvals (not {actor!r})")
            a = con.execute("SELECT * FROM approvals WHERE id=?", (aid,)).fetchone()
            if a is None or a["state"] != "PENDING":
                raise ApprovalError(f"approval {aid} is not pending")
            if len(confirm_sha_prefix) < 12 or not a["args_sha"].startswith(confirm_sha_prefix):
                raise ApprovalError("confirmation does not match the request's arguments hash")
            if a["action"] == "live_trading" and decision == "APPROVED":
                raise ApprovalError("live trading cannot be approved in this system")
            con.execute("UPDATE approvals SET state=?, decided_by=?, decided_at=?, note=? WHERE id=?",
                        (decision, actor, self.clock(), note, aid))
            con.execute("INSERT INTO approval_events VALUES(?,?,?,?,?)", (aid, self.clock(), actor, decision, note))
            for t in con.execute("SELECT id FROM tasks WHERE approval_id=? AND state='BLOCKED'", (aid,)).fetchall():
                if decision == "APPROVED":
                    self._move(con, t[0], "QUEUED", actor, f"owner approval {aid}", error=None)
                else:
                    con.execute("UPDATE tasks SET error=? WHERE id=?", (f"owner denied {aid}", t[0]))

    def consume(self, aid: str, action: str, args: dict, actor: str) -> None:
        """Use an approval once, for exactly the arguments that were approved."""
        with self._tx() as con:
            a = con.execute("SELECT * FROM approvals WHERE id=?", (aid,)).fetchone()
            if a is None or a["state"] != "APPROVED" or a["consumed_at"] is not None:
                raise ApprovalError(f"approval {aid} is not approved or was already used")
            if a["action"] != action or a["args_sha"] != sha_json(args):
                raise ApprovalError("approval does not cover this action or these arguments")
            con.execute("UPDATE approvals SET consumed_at=? WHERE id=?", (self.clock(), aid))
            con.execute("INSERT INTO approval_events VALUES(?,?,?,?,?)", (aid, self.clock(), actor, "CONSUMED", None))

    # ------------------------------------------------------------------------------------------------ cycles
    def cycle(self, cid: str) -> dict | None:
        r = self.con.execute("SELECT * FROM cycles WHERE id=?", (cid,)).fetchone()
        return dict(r, summary=json.loads(r["summary_json"]) if r["summary_json"] else None) if r else None

    def set_cycle(self, cid: str, **f) -> None:
        if "summary" in f:
            f["summary_json"] = _j(f.pop("summary"))
        with self._tx() as con:
            if not con.execute("SELECT 1 FROM cycles WHERE id=?", (cid,)).fetchone():
                con.execute("INSERT INTO cycles(id) VALUES(?)", (cid,))
            cols = ", ".join(f"{k}=?" for k in f)
            con.execute(f"UPDATE cycles SET {cols} WHERE id=?", (*f.values(), cid))

    def cycles(self) -> list[dict]:
        return [self.cycle(r[0]) for r in self.con.execute("SELECT id FROM cycles ORDER BY started")]
