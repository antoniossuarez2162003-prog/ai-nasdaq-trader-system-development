"""HQ worker and supervisor runtime.

Worker: takes a per-name process lock, runs its health checks, and registers ONLINE only if every check passes
(otherwise ERROR, and it takes no work). A heartbeat thread, separate from the task, updates ``last_heartbeat`` and
renews the running task's lease, so a worker waiting a long time (for example on a slow model response or a long
backtest) stays healthy. A run is stopped only when the task exceeds its own ``max_runtime_s`` or the supervisor
cancels it; the worker itself stays online.

Supervisor: one per state folder (OS lock). Each tick it:

1. marks workers whose heartbeat is older than ``hb_timeout`` as ERROR and recovers their tasks
   (RUNNING/ASSIGNED back to QUEUED, or FAILED once attempts are exhausted; reviews are reassigned);
2. for a RUNNING task whose lease expired while its worker's heartbeat is fresh, extends the lease and records it
   (expired lease is not the same as a dead worker);
3. asks a task that ran past ``max_runtime_s`` to stop (the worker ends the run; the task is retried or FAILED);
4. blocks tasks whose dependency ended REJECTED, FAILED, BLOCKED or CANCELLED, with the reason;
5. blocks queued tasks for a role that has no healthy worker after ``role_grace_s``, with the reason;
6. assigns queued tasks (priority, then age) to idle healthy workers of the right role, unless the emergency stop
   is engaged;
7. sends completed tasks to review by a healthy worker of the reviewer role who is not the author;
8. escalates each FAILED, BLOCKED or REJECTED task to the owner once.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import threading
import time
import traceback
import uuid
from dataclasses import dataclass
from pathlib import Path

from .proclock import ProcessLock
from .safety import EmergencyStop
from .store import DEAD_END, LIVE, TERMINAL, HQStore, NotOwner

SETTLED = TERMINAL | {"BLOCKED"}


@dataclass
class Timing:
    hb_interval: float = 5.0
    lease_s: float = 60.0
    hb_timeout: float = 45.0
    poll: float = 1.0
    role_grace_s: float = 120.0


@dataclass
class Outcome:
    status: str                       # OK, BLOCKED, TRANSIENT, FAILED (for reviews: APPROVED, REJECTED)
    reason: str | None = None
    result: dict | None = None
    output_ref: str | None = None
    output_sha: str | None = None
    reasons: list | None = None


class Cancelled(RuntimeError):
    pass


# ------------------------------------------------------------------------------------------------------ worker
class Worker:
    def __init__(self, store: HQStore, name: str, department: str, role: str, handlers: dict, reviewers: dict | None,
                 health_checks: dict, state_dir: Path, estop: EmergencyStop, timing: Timing = Timing()):
        self.s, self.name, self.department, self.role = store, name, department, role
        self.handlers, self.reviewers, self.checks = handlers, reviewers or {}, health_checks
        self.state_dir, self.estop, self.t = Path(state_dir), estop, timing
        self.lock = ProcessLock(self.state_dir / "locks" / f"worker-{name}.lock")
        self.run_id = str(uuid.uuid4())
        self._token = None
        self._cancel = threading.Event()
        self._stop = threading.Event()
        self._hb = None
        self.online = False

    # lifecycle ----------------------------------------------------------------------------------------------
    def start(self) -> bool:
        self.lock.acquire()
        prev = self.s.worker(self.name)
        restarted = prev is not None and prev["status"] not in ("OFFLINE",) and prev.get("started") is not None
        self.s.register(self.name, self.department, self.role, status="RECOVERING" if restarted else "OFFLINE")
        results, ok = {}, True
        for label, fn in self.checks.items():
            try:
                r = fn()
                passed, detail = (r, None) if isinstance(r, bool) else (bool(r[0]), r[1])
            except Exception as e:  # a check that raises has failed
                passed, detail = False, f"{type(e).__name__}: {e}"
            results[label] = {"ok": passed, "detail": detail}
            ok = ok and passed
        now = self.s.clock()
        fields = dict(pid=os.getpid(), run_id=self.run_id, started=now, stopped=None, last_heartbeat=now,
                      current_task=None, task_started=None,
                      health_json=json.dumps({"checked_at": now, "host": socket.gethostname(), "checks": results,
                                              "passed": ok}),
                      note=None)
        if restarted:
            fields.update(restarts=(prev["restarts"] or 0) + 1,
                          recovery_status=f"restarted after {prev['status']}; health checks "
                                          f"{'passed' if ok else 'FAILED'}")
        if not ok:
            failed = [k for k, v in results.items() if not v["ok"]]
            fields["last_error"] = "health check failed: " + ", ".join(failed)
        self.s.set_worker(self.name, status="ONLINE" if ok else "ERROR", **fields)
        self.s.audit(self.name, "worker_start", {"run_id": self.run_id, "health_passed": ok})
        self.online = ok
        self._hb = threading.Thread(target=self._heartbeat_loop, daemon=True)
        self._hb.start()
        return ok

    def _heartbeat_loop(self):
        hb = HQStore(self.s.path, self.s.clock)      # own connection: never shares a transaction with the work thread
        while not self._stop.wait(self.t.hb_interval):
            try:
                r = hb.heartbeat(self.name, self.t.lease_s, self._token)
                if r.get("cancel") and self._token:
                    self._cancel.set()
            except Exception:
                pass
        hb.close()

    def stop(self, reason: str = "shutdown") -> None:
        self._stop.set()
        if self._hb:
            self._hb.join(timeout=self.t.hb_interval + 2)
        now = self.s.clock()
        w = self.s.worker(self.name) or {}
        self.s.set_worker(self.name, status="OFFLINE" if w.get("status") != "ERROR" else "ERROR", stopped=now,
                          current_task=None, task_started=None, note=reason)
        self.s.audit(self.name, "worker_stop", {"run_id": self.run_id, "reason": reason})
        self.lock.release()

    # work ---------------------------------------------------------------------------------------------------
    def poll_once(self) -> bool:
        """Do at most one unit of work. Returns True if something was done."""
        if not self.online:
            return False
        if self.estop.is_engaged():
            return False
        t = self.s.tasks("state='ASSIGNED' AND owner=?", (self.name,), "priority DESC, created")
        if t:
            self._run(t[0])
            return True
        r = self.s.tasks("state='UNDER_REVIEW' AND reviewer=? AND claim_token IS NULL", (self.name,))
        if r:
            self._review(r[0])
            return True
        w = self.s.worker(self.name)
        if w and w["status"] == "ONLINE":
            self.s.set_worker(self.name, status="IDLE")
        return False

    def serve(self, until: float) -> None:
        while time.time() < until and not self._stop.is_set():
            if not self.poll_once():
                self._stop.wait(self.t.poll)

    def _run(self, task: dict) -> None:
        h = self.handlers.get(task["type"])
        try:
            self._token = self.s.start(task["id"], self.name, self.t.lease_s)
        except NotOwner:
            return
        self._cancel.clear()
        if h is None:
            out = Outcome("FAILED", f"{self.name} has no handler for {task['type']}")
        else:
            try:
                out = h(task, self._cancel)
            except Cancelled as e:
                out = Outcome("FAILED", f"stopped: {e}")
            except Exception as e:
                out = Outcome("FAILED", f"{type(e).__name__}: {e}", {"traceback": traceback.format_exc()[-2000:]})
        tok, self._token = self._token, None
        try:
            self.s.finish(task["id"], self.name, tok, out.status, result=out.result, error=out.reason,
                          output_ref=out.output_ref, output_sha=out.output_sha)
        except NotOwner:
            self.s.audit(self.name, "late_result_refused", {"task": task["id"]})

    def _review(self, task: dict) -> None:
        h = self.reviewers.get(task["type"])
        try:
            self._token = self.s.start_review(task["id"], self.name, self.t.lease_s)
        except NotOwner:
            return
        try:
            out = h(task, self._cancel) if h else Outcome("REJECTED", reasons=[f"{self.name} cannot review "
                                                                               f"{task['type']}"])
        except Exception as e:
            out = Outcome("REJECTED", reasons=[f"review raised {type(e).__name__}: {e}"])
        tok, self._token = self._token, None
        try:
            self.s.finish_review(task["id"], self.name, tok, out.status, out.reasons or [])
        except NotOwner:
            self.s.audit(self.name, "late_review_refused", {"task": task["id"]})


# --------------------------------------------------------------------------------------------------- supervisor
class Supervisor:
    NAME = "hq-supervisor"

    def __init__(self, store: HQStore, state_dir: Path, estop: EmergencyStop, timing: Timing = Timing()):
        self.s, self.state_dir, self.estop, self.t = store, Path(state_dir), estop, timing
        self.lock = ProcessLock(self.state_dir / "locks" / "supervisor.lock")
        self.started = None
        self.actions: list[str] = []
        self._role_seen: dict[str, float] = {}      # last time each role had a healthy worker

    def start(self) -> None:
        self.lock.acquire()
        prev = self.s.worker(self.NAME)
        restarted = prev is not None and prev["status"] not in ("OFFLINE",) and prev.get("started") is not None
        self.s.register(self.NAME, "jarvis_ops", "supervisor", status="ONLINE")
        now = self.s.clock()
        self.started = now
        f = dict(pid=os.getpid(), started=now, stopped=None, last_heartbeat=now,
                 health_json=json.dumps({"checked_at": now, "passed": self.s.integrity()["ok"],
                                         "checks": {"store_append_only": self.s.integrity()}}))
        if restarted:
            f.update(restarts=(prev["restarts"] or 0) + 1, recovery_status=f"restarted after {prev['status']}")
        self.s.set_worker(self.NAME, **f)
        self.s.audit(self.NAME, "supervisor_start", {"restarted": restarted})

    def stop(self) -> None:
        self.s.set_worker(self.NAME, status="OFFLINE", stopped=self.s.clock(), current_task=None)
        self.s.audit(self.NAME, "supervisor_stop", None)
        self.lock.release()

    def _act(self, text):
        self.actions.append(text)
        self.s.audit(self.NAME, "action", text)

    def tick(self) -> list[str]:
        now = self.s.clock()
        self.actions = []
        self.s.set_worker(self.NAME, last_heartbeat=now, status="BUSY")
        workers = {w["name"]: w for w in self.s.workers()}

        # 1. dead workers: heartbeat lost
        for w in workers.values():
            if w["kind"] != "process" or w["name"] == self.NAME:
                continue
            if w["status"] in LIVE and (w["last_heartbeat"] or 0) < now - self.t.hb_timeout:
                self.s.set_worker(w["name"], status="ERROR", last_error="heartbeat lost",
                                  recovery_status=f"heartbeat lost; tasks recovered at {now:.0f}")
                w["status"] = "ERROR"
                self._act(f"{w['name']} heartbeat lost")
                for t in self.s.tasks("state IN ('ASSIGNED','RUNNING') AND owner=?", (w["name"],)):
                    to = "QUEUED" if t["attempts"] < t["max_attempts"] else "FAILED"
                    self.s.move(t["id"], to, self.NAME, f"worker {w['name']} lost its heartbeat", owner=None if
                                to == "QUEUED" else t["owner"], claim_token=None, lease_expires=None,
                                error=None if to == "QUEUED" else "worker died; attempts exhausted")
                    self._act(f"recovered {t['type']} {t['id'][:8]} -> {to}")
                for t in self.s.tasks("state='UNDER_REVIEW' AND reviewer=?", (w["name"],)):
                    self.s.con.execute("UPDATE tasks SET reviewer=NULL, claim_token=NULL WHERE id=?", (t["id"],))
                    self._act(f"review of {t['id'][:8]} released from {w['name']}")

        # 2./3. leases and runtime caps
        for t in self.s.tasks("state='RUNNING'"):
            w = workers.get(t["owner"]) or {}
            alive = w.get("status") in LIVE and (w.get("last_heartbeat") or 0) >= now - self.t.hb_timeout
            if t["lease_expires"] and t["lease_expires"] < now and alive:
                self.s.con.execute("UPDATE tasks SET lease_expires=?, lease_extensions=lease_extensions+1 WHERE id=?",
                                   (now + self.t.lease_s, t["id"]))
                self.s.con.execute("INSERT INTO task_events VALUES(?,?,?,?,?,?)",
                                   (t["id"], now, self.NAME, "RUNNING", "RUNNING",
                                    "lease expired but worker heartbeat is fresh: lease extended"))
                self._act(f"lease of {t['id'][:8]} extended (worker alive)")
            if t["started_at"] and now - t["started_at"] > t["max_runtime_s"] and not t["cancel_requested"]:
                self.s.request_cancel(t["id"], self.NAME, f"exceeded max runtime {t['max_runtime_s']:.0f} s")
                self._act(f"{t['id'][:8]} asked to stop: runtime cap")

        # 4. dependencies that can no longer succeed
        for t in self.s.tasks("state='QUEUED'"):
            for d in t["depends"]:
                dt = self.s.task(d)
                if dt["state"] in DEAD_END:
                    self.s.move(t["id"], "BLOCKED", self.NAME, f"dependency {dt['type']} is {dt['state']}",
                                error=f"dependency {dt['type']} {d[:8]} ended {dt['state']}: {dt['error'] or ''}")
                    self._act(f"{t['type']} blocked by {dt['type']}")
                    break

        # 5. roles with no healthy worker
        healthy = {}
        for w in self.s.workers():
            if w["kind"] == "process" and w["status"] in LIVE and (w["last_heartbeat"] or 0) >= now - self.t.hb_timeout:
                healthy.setdefault(w["role"], []).append(w)
        for role in healthy:
            self._role_seen[role] = now
        for t in self.s.tasks("state='QUEUED'"):
            seen = max(self._role_seen.get(t["role"], 0), t["created"], self.started or now)
            if t["role"] not in healthy and now - seen > self.t.role_grace_s:
                self.s.move(t["id"], "BLOCKED", self.NAME, f"no healthy worker for role {t['role']}",
                            error=f"no healthy worker for role {t['role']}")
                self._act(f"{t['type']} blocked: no healthy {t['role']} worker")

        # 6. assignment
        if self.estop.is_engaged():
            self._act("emergency stop engaged: nothing assigned")
        else:
            busy = {t["owner"] for t in self.s.tasks("state IN ('ASSIGNED','RUNNING')")} | \
                   {t["reviewer"] for t in self.s.tasks("state='UNDER_REVIEW' AND reviewer IS NOT NULL")}
            for t in self.s.tasks("state='QUEUED'", (), "priority DESC, created"):
                if any(self.s.task(d)["state"] != "APPROVED" for d in t["depends"]):
                    continue
                if any(self.s.task(d)["state"] not in SETTLED for d in t["payload"].get("_after", [])):
                    continue
                free = [w for w in healthy.get(t["role"], []) if w["name"] not in busy]
                if free:
                    self.s.assign(t["id"], free[0]["name"])
                    busy.add(free[0]["name"])
                    self._act(f"assigned {t['type']} to {free[0]['name']}")

            # 7. reviews
            for t in self.s.tasks("state='COMPLETED' OR (state='UNDER_REVIEW' AND reviewer IS NULL)"):
                free = [w for w in healthy.get(t["reviewer_role"], []) if w["name"] not in busy
                        and w["name"] not in (t["owner"], t["author"])]
                if free:
                    self.s.to_review(t["id"], free[0]["name"])
                    busy.add(free[0]["name"])
                    self._act(f"review of {t['type']} to {free[0]['name']}")

        # 8. escalations (once per task)
        for t in self.s.tasks("state IN ('FAILED','BLOCKED','REJECTED') AND escalated=0"):
            reason = t["error"] or (t["review"] or {}).get("reasons") or t["state"]
            self.s.send(self.NAME, "owner", "escalation", {"task_id": t["id"], "type": t["type"],
                                                             "state": t["state"], "reason": str(reason)[:500]},
                        t["id"])
            self.s.con.execute("UPDATE tasks SET escalated=1 WHERE id=?", (t["id"],))
            self._act(f"escalated {t['type']} ({t['state']})")
        self.s.set_worker(self.NAME, status="IDLE", last_heartbeat=self.s.clock())
        return self.actions


# ----------------------------------------------------------------------------------------------------- handlers
def file_sha(p: Path) -> str:
    import hashlib
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def command_handler(build_cmd, workdir: Path, env: dict | None = None, parse=None):
    """Handler that runs a department tool as a subprocess.

    ``build_cmd(task, out_dir) -> list[str]``. Exit codes: 0 OK, 3 BLOCKED (data missing, stale or corrupt),
    75 TRANSIENT (for example a network interruption; retried), anything else FAILED (retried until attempts run
    out). If the tool writes ``result.json`` in its output folder, its ``status``, ``reason`` and ``result`` are
    used. ``parse(task, out_dir, proc_rc) -> Outcome`` can replace that reading. The subprocess is killed if the task
    is cancelled (runtime cap or supervisor request)."""
    def run(task: dict, cancel: threading.Event) -> Outcome:
        out = Path(workdir) / task["id"] / f"attempt{task['attempts'] + 1}"
        out.mkdir(parents=True, exist_ok=True)
        cmd = build_cmd(task, out)
        with open(out / "console.txt", "w", encoding="utf-8") as log:
            p = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, env={**os.environ, **(env or {})},
                                 cwd=str(out))
            while p.poll() is None:
                if cancel.wait(0.2):
                    p.kill()
                    p.wait()
                    raise Cancelled("cancelled (runtime cap or supervisor request); tool process killed")
        rc = p.returncode
        if parse:
            return parse(task, out, rc)
        res = out / "result.json"
        doc = json.loads(res.read_text(encoding="utf-8")) if res.exists() else {}
        status = {0: "OK", 3: "BLOCKED", 75: "TRANSIENT"}.get(rc, "FAILED")
        if doc.get("status") in ("OK", "BLOCKED", "TRANSIENT", "FAILED") and not (status != "OK" and
                                                                                  doc["status"] == "OK"):
            status = doc["status"]
        tail = (out / "console.txt").read_text(encoding="utf-8", errors="replace")[-600:]
        reason = doc.get("reason") or (None if status == "OK" else f"exit {rc}: {tail.strip()[-300:]}")
        result = {"exit_code": rc, **(doc.get("result") or {})}
        ref = res if res.exists() else out / "console.txt"
        return Outcome(status, reason, result, str(ref), file_sha(ref))
    return run
