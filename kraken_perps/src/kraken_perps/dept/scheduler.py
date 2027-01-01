"""Kraken supervisor scheduling: bounded, reviewed coordination of approved research and monitoring tasks.

The supervisor drives tasks through the ledger one action at a time:

  QUEUED        dependencies all APPROVED -> assign to the online worker of the owner role (worker selection)
                a dependency FAILED / REJECTED / BLOCKED -> BLOCK this task too (failures never pass silently)
                no online worker for the role -> left QUEUED, escalated once
  ASSIGNED      the assigned worker runs it (only if it is online)
  COMPLETED     request an independent review (reviewer role differs from the owner role, enforced by the ledger)
  UNDER_REVIEW  the reviewer decides APPROVED or REJECTED
  RUNNING       lease valid -> owned by a live run, not touched; lease expired -> ``recover_expired`` requeues it
  FAILED / REJECTED / BLOCKED -> escalated to the owner exactly once (a message of kind ``escalation``)

Ordering is by priority (higher first), then creation time. Every loop is bounded (``max_steps``); retries are bounded
by the ledger (``max_attempts``, ``MAX_REQUEUES``). The supervisor cannot review its own output (the ledger refuses),
cannot change risk policy (frozen dataclass, no setter), cannot clear the emergency stop (no function exists) and
places no orders (no order path exists in the package).
"""
from __future__ import annotations

from .ledger import (APPROVED, ASSIGNED, BLOCKED, COMPLETED, FAILED, QUEUED, REJECTED, RUNNING, UNDER_REVIEW,
                     LedgerError)
from .messages import MAX_CHAIN, OWNER, MessageRejected

TERMINAL_BAD = (FAILED, REJECTED, BLOCKED)


class Scheduler:
    def __init__(self, dept):
        self.dept = dept
        self.led = dept.ledger

    @property
    def sup(self):
        return self.dept.supervisor

    # -------------------------------------------------------------------------------------- one action
    def stall_reason(self, t: dict) -> str | None:
        st = t["state"]
        if st == RUNNING:
            return "task is running in another process (lease not expired)"
        if st == QUEUED:
            deps = self.led.dependencies(t["id"])
            waiting = [d for d in deps if d["state"] != APPROVED]
            if waiting:
                return f"waiting for dependencies {[(d['task_type'], d['state']) for d in waiting]}"
            if self.dept.online_worker(t["owner_role"]) is None:
                return f"no online worker for role {t['owner_role']}"
        if st == ASSIGNED and not self._worker_by_name(t["assigned_to"]).online:
            return f"assigned worker {t['assigned_to']} is not online"
        if st == UNDER_REVIEW and self.dept.online_worker(t["reviewer_role"]) is None:
            return f"no online reviewer for role {t['reviewer_role']}"
        return None

    def _worker_by_name(self, name):
        return next(w for w in self.dept.workers.values() if w.name == name)

    def advance(self, t: dict) -> str | None:
        """Perform at most one action on task ``t``; return a description, or None if nothing can be done now."""
        led, sup, st = self.led, self.sup.name, t["state"]
        tid, tt = t["id"], t["task_type"]
        if st == QUEUED:
            deps = led.dependencies(tid)
            bad = [d for d in deps if d["state"] in TERMINAL_BAD]
            if bad:
                led.block(tid, sup, f"dependency {bad[0]['task_type']} ({bad[0]['task_id']}) ended {bad[0]['state']}")
                return f"blocked {tt}: dependency failed"
            if any(d["state"] != APPROVED for d in deps):
                return None
            worker = self.dept.online_worker(t["owner_role"])
            if worker is None:
                return None
            led.heartbeat(sup, "IDLE")
            led.assign(tid, worker.name, sup)
            if worker.name != sup:              # the supervisor's own publish task needs no self-message
                led.send(sup, worker.name, "task_assigned", {"task_id": tid, "task_type": tt}, tid)
            return f"assigned {tt} to {worker.name}"
        if st == ASSIGNED:
            worker = self._worker_by_name(t["assigned_to"])
            if not worker.online:
                return None
            return f"{worker.name} ran {tt}: {worker.run_task(tid)}"
        if st == COMPLETED:
            reviewer = self.dept.online_worker(t["reviewer_role"])
            if reviewer is None:
                return None
            led.request_review(tid, sup)
            if reviewer.name != sup:            # the supervisor reviewing audit completeness needs no self-message
                led.send(sup, reviewer.name, "review_requested", {"task_id": tid, "task_type": tt}, tid)
            return f"review of {tt} requested from {reviewer.name}"
        if st == UNDER_REVIEW:
            reviewer = self.dept.online_worker(t["reviewer_role"])
            if reviewer is None:
                return None
            led.heartbeat(reviewer.name, "BUSY")
            ok, review = reviewer.review_task(t)
            led.review(tid, reviewer.name, ok, review)
            led.heartbeat(reviewer.name, "IDLE")
            if reviewer.name != sup:
                led.send(reviewer.name, sup, "review_result", {"task_id": tid, "approved": ok, **review}, tid)
            return f"{reviewer.name} {'approved' if ok else 'REJECTED'} {tt}"
        return None

    # ------------------------------------------------------------------------------------ escalation
    def escalated(self, tid: str) -> bool:
        return any(m["kind"] == "escalation" for m in self.led.messages(task_id=tid))

    def escalate(self, t: dict, reason: str | None = None) -> bool:
        if self.escalated(t["id"]):
            return False
        self.led.send(self.sup.name, OWNER, "escalation",
                      {"task_id": t["id"], "task_type": t["task_type"], "state": t["state"],
                       "reason": reason or t["last_error"] or (t["review"] or {}).get("reason") or t["state"]},
                      t["id"])
        return True

    # ------------------------------------------------------------------------------------- scheduling
    def ready_order(self) -> list[dict]:
        live = [t for t in self.led.tasks() if t["state"] not in (APPROVED, FAILED, REJECTED, BLOCKED)]
        return sorted(live, key=lambda t: (-t.get("priority", 100), t["created_at"], t["id"]))

    def run(self, max_steps: int = 500) -> dict:
        """Coordinate every live task until nothing can progress or ``max_steps`` actions were taken."""
        report = {"actions": [], "recovered": self.led.recover_expired(self.sup.name), "escalations": 0,
                  "stalled": [], "hit_step_limit": False}
        for _ in range(max_steps):
            acted = None
            for t in self.ready_order():
                acted = self.advance(t)
                if acted:
                    report["actions"].append(acted)
                    break
            if acted is None:
                break
        else:
            report["hit_step_limit"] = True
        for t in self.led.tasks():
            if t["state"] in TERMINAL_BAD and self.escalate(t):
                report["escalations"] += 1
            elif t["state"] not in (APPROVED,) + TERMINAL_BAD:
                why = self.stall_reason(t)
                report["stalled"].append({"task_id": t["id"], "task_type": t["task_type"], "state": t["state"],
                                          "reason": why})
                if why and why.startswith("no online") and self.escalate(t, why):
                    report["escalations"] += 1
        report["counts"] = self.led.counts()
        return report

    # ---------------------------------------------------------------------------------- work requests
    def request_work(self, requester: str, task_type: str, payload: dict, *, idempotency_key: str, reason: str,
                     chain: list[str] | None = None, depends_on: tuple[str, ...] = ()) -> str:
        """A worker asks for work from another role. The supervisor validates and submits it as a normal task.

        Refused: unknown task types, a requester asking its own role for work, a role appearing twice in the
        request chain (circular), or a chain longer than ``MAX_CHAIN``. Duplicates return the existing task."""
        req = self._worker_by_name(requester)
        if task_type not in self.dept.owner:
            raise LedgerError(f"no worker runs task type {task_type}")
        target = self.dept.owner[task_type]
        chain = list(chain or []) + [req.role]
        if target == req.role:
            raise MessageRejected(f"{requester} cannot request {task_type} from its own role")
        if target in chain:
            raise MessageRejected(f"circular work request: {target} is already in the chain {chain}")
        if len(chain) > MAX_CHAIN:
            raise MessageRejected(f"work request chain longer than {MAX_CHAIN}: {chain}")
        self.led.send(requester, self.sup.name, "work_request",
                      {"task_type": task_type, "reason": reason, "chain": chain, "idempotency_key": idempotency_key})
        from .workers import REVIEWER
        tid = self.led.submit(task_type, {**payload, "_request": {"by": requester, "chain": chain, "reason": reason}},
                              idempotency_key=idempotency_key, owner_role=target, reviewer_role=REVIEWER[task_type],
                              created_by=self.sup.name, depends_on=depends_on)
        return tid

    def report_result(self, tid: str) -> dict | None:
        """Tell the requester how its requested task ended (once the task is terminal)."""
        t = self.led.task(tid)
        req = (t["payload"] or {}).get("_request")
        if not req or t["state"] not in (APPROVED,) + TERMINAL_BAD:
            return None
        if any(m["kind"] == "work_result" for m in self.led.messages(task_id=tid)):
            return None
        return self.led.send(self.sup.name, req["by"], "work_result",
                             {"task_id": tid, "state": t["state"], "result_sha256": t["result_sha256"]}, tid)
