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
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path

from .estop import EmergencyStop
from .ledger import (APPROVED, ASSIGNED, BLOCKED, COMPLETED, FAILED, QUEUED, REJECTED, RUNNING, UNDER_REVIEW,
                     Ledger)
from .workers import REVIEWER, WORKER_CLASSES, WORKER_NAMES, DeptContext

SYMBOLS = ("PF_XBTUSD", "PF_ETHUSD")
STAGES = ("validate_data", "analyse_funding", "propose_hypotheses", "preregister", "backtest", "risk_review",
          "audit", "publish")
HEALTH_STALE_S = 26 * 3600


class StageStopped(RuntimeError):
    def __init__(self, key, state, error):
        super().__init__(f"stage {key} ended {state}: {error}")
        self.key, self.state, self.error = key, state, error


class KrakenDepartment:
    def __init__(self, data_root: Path, state_dir: Path, jarvis_db: Path | None = None, clock=time.time):
        state_dir = Path(state_dir)
        self.ledger = Ledger(state_dir / "ledger.sqlite", "kraken", clock)
        self.estop = EmergencyStop(state_dir, jarvis_db)
        self.ctx = DeptContext(Path(data_root), state_dir, self.ledger, self.estop, clock)
        self.workers = {cls.role: cls(WORKER_NAMES[cls], self.ctx) for cls in WORKER_CLASSES}
        self.owner = {tt: w.role for w in self.workers.values() for tt in w.task_types}
        self.clock = clock

    @property
    def supervisor(self):
        return self.workers["supervisor"]

    def run_stage(self, key: str, task_type: str, payload: dict, depends_on: tuple[str, ...] = ()) -> str:
        led, sup = self.ledger, self.supervisor.name
        tid = led.submit(task_type, payload, idempotency_key=key, owner_role=self.owner[task_type],
                         reviewer_role=REVIEWER[task_type], created_by=sup, depends_on=depends_on)
        led.recover_expired(sup)
        led.heartbeat(sup, "IDLE")              # the supervisor acted (submit/assign/request review)
        for _ in range(30):                     # bounded: a stage cannot loop forever
            t = led.task(tid)
            st = t["state"]
            if st == APPROVED:
                return tid
            if st in (REJECTED, FAILED, BLOCKED):
                raise StageStopped(key, st, t["last_error"] or (t["review"] or {}))
            if st == QUEUED:
                worker = self.workers[t["owner_role"]]
                led.assign(tid, worker.name, sup)
                led.send(sup, worker.name, "task_assigned", {"task_id": tid, "task_type": task_type}, tid)
            elif st == ASSIGNED:
                self.workers[t["owner_role"]].run_task(tid)
            elif st == COMPLETED:
                led.request_review(tid, sup)
                reviewer = self.workers[t["reviewer_role"]]
                led.send(sup, reviewer.name, "review_requested", {"task_id": tid, "task_type": task_type}, tid)
            elif st == UNDER_REVIEW:
                reviewer = self.workers[t["reviewer_role"]]
                led.heartbeat(reviewer.name, "BUSY")
                ok, review = reviewer.review_task(t)
                led.review(tid, reviewer.name, ok, review)
                led.heartbeat(reviewer.name, "IDLE")
                led.send(reviewer.name, sup, "review_result", {"task_id": tid, "approved": ok, **review}, tid)
            elif st == RUNNING:
                raise StageStopped(key, st, "task is running in another process (lease not expired)")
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
        for key, tt, payload in (
                (f"daily:{day}:validate_data", "validate_data", {"symbols": list(SYMBOLS), "interval": "1h"}),
                (f"daily:{day}:monitor_funding", "monitor_funding", {"symbols": list(SYMBOLS)}),
                (f"daily:{day}:paper_update", "paper_update", {"books": books})):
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
        now = self.clock()
        out = []
        for w in self.ledger.workers():
            hb = w["heartbeat_at"]
            if hb is None:
                h = "NEVER_RAN"
            elif w["state"] == "BUSY" and now - hb < 3600:
                h = "BUSY"
            elif now - hb <= HEALTH_STALE_S:
                h = "IDLE_RECENT"
            else:
                h = "STALE"
            out.append({"name": w["name"], "role": w["role"], "health": h,
                        "last_heartbeat_utc": None if hb is None else
                        datetime.fromtimestamp(hb, timezone.utc).isoformat(timespec="seconds"),
                        "note": "runs only during scheduled jobs; not a resident process"})
        return out
