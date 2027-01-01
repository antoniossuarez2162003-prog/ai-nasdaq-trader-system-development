"""Kraken department: registers the seven workers and runs the research loop and the daily job.

Research loop (no stage can be skipped: each task depends on the previous one being APPROVED, and the ledger
refuses to assign a task whose dependencies are not APPROVED):

  1 validate_data (market data)        -> reviewed by audit
  2 analyse_funding (funding)          -> reviewed by audit
  3 propose_hypotheses (strategy)      -> reviewed by audit
  4 preregister (strategy)             -> reviewed by audit       [run can stop here so the file is committed first]
  5 backtest (backtest)                -> reviewed by audit
  6 risk_review (risk)                 -> reviewed by audit
  7 audit (audit)                      -> reviewed by supervisor (completeness only)
  8 publish (supervisor)               -> reviewed by audit

Re-running is safe: stages are keyed by idempotency keys, so APPROVED stages are reused, never repeated.

Lifecycle: constructing the department takes the process lock (``proclock``), records crashes of the previous run,
recovers tasks it left ASSIGNED/RUNNING, and starts the seven workers (each goes online only if its health checks
pass). ``shutdown`` stops them gracefully and releases the lock. Use it as a context manager.
"""
from __future__ import annotations

import json
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .estop import EmergencyStop
from .proclock import DepartmentBusy, DeptLock
from .scheduler import Scheduler
from .ledger import (APPROVED, ASSIGNED, BLOCKED, COMPLETED, FAILED, QUEUED, REJECTED, RUNNING, UNDER_REVIEW,
                     Ledger)
from .workers import REVIEWER, WORKER_CLASSES, WORKER_NAMES, DeptContext

SYMBOLS = ("PF_XBTUSD", "PF_ETHUSD")
STAGES = ("validate_data", "analyse_funding", "propose_hypotheses", "preregister", "backtest", "risk_review",
          "audit", "publish")
DAILY_MAX_DATA_AGE_H = 48        # the daily job refuses to update paper books on data older than this
DAILY_KEY_VERSION = "v2"         # bump when a daily task's payload contract changes
HEARTBEAT_TIMEOUT_S = 900       # a non-stopped worker silent for longer than this is reported CRASHED


class StageStopped(RuntimeError):
    def __init__(self, key, state, error):
        super().__init__(f"stage {key} ended {state}: {error}")
        self.key, self.state, self.error = key, state, error


class KrakenDepartment:
    def __init__(self, data_root: Path, state_dir: Path, jarvis_db: Path | None = None, clock=time.time,
                 start: bool = True):
        state_dir = Path(state_dir)
        self.lock = DeptLock(state_dir / "dept.lock")
        if not self.lock.acquire():
            raise DepartmentBusy(f"another live process is running the department in {state_dir}")
        self.ledger = Ledger(state_dir / "ledger.sqlite", "kraken", clock)
        self.estop = EmergencyStop(state_dir, jarvis_db)
        self.ctx = DeptContext(Path(data_root), state_dir, self.ledger, self.estop, clock)
        self.workers = {cls.role: cls(WORKER_NAMES[cls], self.ctx) for cls in WORKER_CLASSES}
        self.owner = {tt: w.role for w in self.workers.values() for tt in w.task_types}
        self.clock = clock
        self.scheduler = Scheduler(self)
        self.run_id: str | None = None
        self.recovered: list = []
        if start:
            self.start()

    # ------------------------------------------------------------------------------------------ lifecycle
    def start(self) -> dict:
        """Detect crashes of the previous run, recover its orphaned tasks, then start every worker."""
        if not self.lock.held:
            raise DepartmentBusy("the department lock is not held")
        for w in self.ledger.workers():
            if w["heartbeat_at"] is not None and w["state"] not in ("STOPPED", "UNHEALTHY"):
                if w.get("run_id") is None:
                    self.ledger.note_crash(w["name"], f"{w['state']} (legacy record, before lifecycle tracking)",
                                           w["heartbeat_at"])
                else:
                    self.ledger.note_crash(w["name"], w["state"], w["heartbeat_at"])
        self.recovered = self.ledger.recover_orphans(self.supervisor.name)
        self.run_id = str(uuid.uuid4())
        started = {w.name: w.start(self.run_id) for w in self.workers.values()}
        return {"run_id": self.run_id, "online": started, "recovered": self.recovered}

    def shutdown(self, reason: str = "graceful shutdown") -> None:
        for w in self.workers.values():
            w.stop(reason)
        self.lock.release()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.shutdown("graceful shutdown" if exc[0] is None else f"shutdown after {exc[0].__name__}")
        return False

    def online_worker(self, role: str):
        """Worker selection: the department's worker for ``role`` if it is online in this run, else None."""
        w = self.workers.get(role)
        return w if w is not None and w.online else None

    @property
    def supervisor(self):
        return self.workers["supervisor"]

    def run_stage(self, key: str, task_type: str, payload: dict, depends_on: tuple[str, ...] = (),
                  priority: int = 100) -> str:
        """Submit one stage and let the supervisor drive it to a decision (bounded). Failures raise StageStopped."""
        led, sup = self.ledger, self.supervisor.name
        tid = led.submit(task_type, payload, idempotency_key=key, owner_role=self.owner[task_type],
                         reviewer_role=REVIEWER[task_type], created_by=sup, depends_on=depends_on, priority=priority)
        led.recover_expired(sup)
        led.heartbeat(sup, "IDLE")              # the supervisor acted (submit/assign/request review)
        for _ in range(30):                     # bounded: a stage cannot loop forever
            t = led.task(tid)
            if t["state"] == APPROVED:
                return tid
            if t["state"] in (REJECTED, FAILED, BLOCKED):
                self.scheduler.escalate(t)
                raise StageStopped(key, t["state"], t["last_error"] or (t["review"] or {}))
            if self.scheduler.advance(t) is None:
                raise StageStopped(key, t["state"], self.scheduler.stall_reason(t) or "no action possible")
        raise StageStopped(key, "LOOP_LIMIT", "stage did not settle")

    # --------------------------------------------------------------------------------------- research loop
    def research_cycle(self, study_id: str, period: str = "DISCOVERY", stop_after: str | None = None) -> dict:
        from ..research import s2
        start, end = s2.guard(period)
        done: dict[str, str] = {}
        k = lambda s: f"{study_id}:{s}"  # noqa: E731
        try:
            done["validate_data"] = self.run_stage(
                k("validate_data"), "validate_data",
                {"symbols": list(SYMBOLS), "interval": "1h", "window_ms": [start, end]})
            done["analyse_funding"] = self.run_stage(
                k("analyse_funding"), "analyse_funding", {"symbols": list(SYMBOLS), "period": period},
                (done["validate_data"],))
            done["propose_hypotheses"] = self.run_stage(
                k("propose_hypotheses"), "propose_hypotheses", {"funding_task": done["analyse_funding"]},
                (done["analyse_funding"],))
            done["preregister"] = self.run_stage(
                k("preregister"), "preregister",
                {"study_id": study_id, "period": period, "proposal_task": done["propose_hypotheses"]},
                (done["propose_hypotheses"],))
            if stop_after == "preregister":
                return {"stopped_after": "preregister", "stages": done}
            done["backtest"] = self.run_stage(k("backtest"), "backtest", {"prereg_task": done["preregister"]},
                                              (done["preregister"],))
            done["risk_review"] = self.run_stage(k("risk_review"), "risk_review",
                                                 {"backtest_task": done["backtest"]}, (done["backtest"],))
            done["audit"] = self.run_stage(
                k("audit"), "audit", {"data_task": done["validate_data"], "prereg_task": done["preregister"],
                                      "backtest_task": done["backtest"], "risk_task": done["risk_review"]},
                (done["risk_review"],))
            done["publish"] = self.run_stage(
                k("publish"), "publish", {"audit_task": done["audit"], "backtest_task": done["backtest"],
                                          "funding_task": done["analyse_funding"], "risk_task": done["risk_review"],
                                          "stages": dict(done)}, (done["audit"],))
        except StageStopped as e:
            return {"stopped": e.key, "state": e.state, "error": str(e.error), "stages": done}
        return {"completed": True, "stages": done, "report": self.ledger.task(done["publish"])["result"]}

    # ------------------------------------------------------------------------------------------ daily job
    def daily(self, books: list[dict], day: str | None = None) -> dict:
        day = day or datetime.fromtimestamp(self.clock(), timezone.utc).date().isoformat()
        out = {"day": day}
        # Keys carry the payload contract version. Phase Q added max_age_hours to validate_data; reusing the v1 key
        # on a day the old code already ran would (rightly) be refused by the ledger as a changed payload.
        v = DAILY_KEY_VERSION
        for key, tt, payload in (
                (f"daily:{v}:{day}:validate_data", "validate_data", {"symbols": list(SYMBOLS), "interval": "1h",
                                                                  "max_age_hours": DAILY_MAX_DATA_AGE_H}),
                (f"daily:{v}:{day}:monitor_funding", "monitor_funding", {"symbols": list(SYMBOLS)}),
                (f"daily:{v}:{day}:paper_update", "paper_update", {"books": books})):
            try:
                out[tt] = self.run_stage(key, tt, payload,
                                         (out["validate_data"],) if tt == "paper_update" else ())
            except StageStopped as e:
                out[tt] = {"stopped": e.state, "error": str(e.error)}
                if tt == "validate_data":
                    break
        return out

    # --------------------------------------------------------------------------------------------- health
    def health(self) -> list[dict]:
        """Worker health from recorded facts only. ONLINE_* needs passing health checks in a run whose heartbeat is
        fresh; a clean shutdown is OFFLINE; a worker that went silent without stopping is CRASHED."""
        now = self.clock()
        running = {t["assigned_to"] for t in self.ledger.tasks(RUNNING)
                   if t["lease_expires"] is not None and t["lease_expires"] > now}
        stats = self.ledger.worker_stats()
        out = []
        for w in self.ledger.workers():
            hb, st = w["heartbeat_at"], w["state"]
            if hb is None:
                h = "NEVER_RAN"
            elif st == "UNHEALTHY":
                h = "UNHEALTHY"
            elif st == "STOPPED":
                h = "OFFLINE"
            elif w.get("run_id") is None:
                h = "OFFLINE"                    # legacy record from before lifecycle tracking; not a live process
            elif st == "BUSY" and (now - hb < HEARTBEAT_TIMEOUT_S or w["name"] in running):
                h = "ONLINE_BUSY"
            elif st in ("IDLE", "STARTING") and now - hb < HEARTBEAT_TIMEOUT_S:
                h = "ONLINE_IDLE"
            else:
                h = "CRASHED"
            iso = (lambda t: None if t is None else datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds"))
            health = json.loads(w["health_json"]) if w.get("health_json") else None
            out.append({"name": w["name"], "role": w["role"], "health": h, "online": h.startswith("ONLINE"),
                        "resident": False, "last_heartbeat_utc": iso(hb), "last_started_utc": iso(w.get("started_at")),
                        "last_stopped_utc": iso(w.get("stopped_at")), "last_health_check_utc": iso(w.get("health_at")),
                        "health_checks_passed": None if health is None else all(v is True for v in health.values()),
                        "health_checks": health, "run_id": w.get("run_id"), **stats.get(w["name"], {}),
                        "note": "runs only while a department job runs; not a resident process"})
        return out
