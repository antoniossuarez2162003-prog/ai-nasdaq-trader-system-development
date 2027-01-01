"""Phase Q: worker lifecycle, failure and recovery, message contract and supervisor coordination.

Every test runs in its own temporary state directory with synthetic data. "Process death" is simulated by releasing
the department lock without calling ``shutdown`` - exactly what the operating system does when a process crashes or
the computer loses power.
"""
from __future__ import annotations

import dataclasses
import json

import pytest

from kraken_perps.dept import risk as risk_mod
from kraken_perps.dept.department import KrakenDepartment, StageStopped
from kraken_perps.dept.ledger import APPROVED, BLOCKED, FAILED, QUEUED, REJECTED, LedgerError
from kraken_perps.dept.messages import MessageRejected
from kraken_perps.dept.proclock import DepartmentBusy
from kraken_perps.dept.status import capture_history
from kraken_perps.dept.workers import AuditWorker, BacktestWorker, MarketDataWorker, NotOnline, PermanentError
from test_dept import H, Clock, _ms, spec, synthetic_dataset  # noqa: F401 - spec is a fixture

T0 = 1_830_000_000.0
SUP = "kraken-supervisor"
VALIDATE = {"symbols": ["PF_XBTUSD"], "interval": "1h"}
ALL = ("kraken-market-data", "kraken-funding", "kraken-strategy", "kraken-backtest", "kraken-risk", "kraken-audit",
       SUP)


def make(tmp_path, spec, clock=None, data=True, **kw):
    if data:
        (tmp_path / "data").mkdir(exist_ok=True)
    d = KrakenDepartment(tmp_path / "data", tmp_path / "state", clock=clock or Clock(T0), **kw)
    for i, sym in enumerate(("PF_XBTUSD", "PF_ETHUSD")):
        d.ctx._cache[(sym, "1h")] = synthetic_dataset(spec, sym, i + 7)
    return d


def transitions(led, tid, to):
    return sum(1 for e in led.events(tid) if e["kind"] == "state" and e["detail"]["to"] == to)


def submit_validate(led, key, **kw):
    return led.submit("validate_data", VALIDATE, idempotency_key=key, owner_role="market_data",
                      reviewer_role="audit", created_by=SUP, **kw)


# ------------------------------------------------------------------------------------------ Q2 lifecycle
def test_seven_workers_pass_role_specific_checks_execute_work_and_stop(tmp_path, spec):
    d = make(tmp_path, spec)
    role_check = {"kraken-market-data": "capture_root_readable", "kraken-funding": "capture_root_readable",
                  "kraken-strategy": "rules_module_hashable", "kraken-backtest": "holm_selftest",
                  "kraken-risk": "policy_refuses_leverage_above_ceiling", "kraken-audit": "ledger_append_only",
                  SUP: "supervisor_never_reviews_research"}
    h = {w["name"]: w for w in d.health()}
    for name, check in role_check.items():
        assert h[name]["health"] == "ONLINE_IDLE" and h[name]["online"] and h[name]["resident"] is False
        assert h[name]["health_checks"][check] is True and h[name]["health_checks"]["registered_with_role"]
    r = d.research_cycle("LIFE")
    assert r.get("completed"), r
    stats = d.ledger.worker_stats()
    done = {"kraken-market-data": 1, "kraken-funding": 1, "kraken-strategy": 2, "kraken-backtest": 1,
            "kraken-risk": 1, "kraken-audit": 1, SUP: 1}
    assert {n: stats[n]["completed"] for n in ALL} == done          # every one of the seven executed real work
    assert stats["kraken-audit"]["reviews"] == 7 and stats[SUP]["reviews"] == 1
    d.shutdown()
    h = {w["name"]: w for w in d.health()}
    assert all(w["health"] == "OFFLINE" and not w["online"] for w in h.values())
    for name in ALL:
        kinds = [a["kind"] for a in d.ledger.activity(name, limit=500)]
        assert "worker_started" in kinds and kinds[-1] == "worker_stopped", name


def test_failed_health_check_keeps_worker_offline_and_its_work_unassigned(tmp_path, spec):
    d = make(tmp_path, spec, data=False)                    # capture root missing
    h = {w["name"]: w for w in d.health()}
    assert h["kraken-market-data"]["health"] == "UNHEALTHY" and not h["kraken-market-data"]["online"]
    assert h["kraken-market-data"]["health_checks"]["capture_root_readable"] is False
    assert h["kraken-backtest"]["health"] == "ONLINE_IDLE"
    with pytest.raises(StageStopped, match="no online worker for role market_data"):
        d.run_stage("x:validate", "validate_data", VALIDATE)
    t = d.ledger.tasks()[0]
    assert t["state"] == QUEUED and t["attempts"] == 0
    rep = d.scheduler.run()
    assert rep["stalled"][0]["reason"] == "no online worker for role market_data" and rep["escalations"] == 1
    assert d.scheduler.run()["escalations"] == 0            # escalated once, not on every run
    with pytest.raises(NotOnline):
        d.workers["market_data"].run_task(t["id"])
    d.shutdown()


def test_health_check_that_raises_counts_as_failed(tmp_path, spec, monkeypatch):
    monkeypatch.setattr(BacktestWorker, "role_checks", lambda self: 1 / 0)
    d = make(tmp_path, spec)
    w = {x["name"]: x for x in d.health()}["kraken-backtest"]
    assert w["health"] == "UNHEALTHY" and w["health_checks_passed"] is False
    assert "ZeroDivisionError" in w["health_checks"]["health_check_raised"]
    d.shutdown()


def test_missed_heartbeat_is_crashed_and_detected_on_restart(tmp_path, spec):
    clock = Clock(T0)
    d = make(tmp_path, spec, clock)
    clock.t += 901                                          # silent longer than the heartbeat timeout
    assert {w["health"] for w in d.health()} == {"CRASHED"}
    d.lock.release()                                        # the process died; nobody called shutdown
    d2 = make(tmp_path, spec, clock)
    crashes = [e for e in d2.ledger.events() if e["kind"] == "worker_crash_detected"]
    assert sorted(e["actor"] for e in crashes) == sorted(ALL)
    assert {w["health"] for w in d2.health()} == {"ONLINE_IDLE"}
    d2.shutdown()


def test_second_live_process_is_refused(tmp_path, spec):
    d = make(tmp_path, spec)
    with pytest.raises(DepartmentBusy):
        make(tmp_path, spec)
    d.shutdown()
    make(tmp_path, spec).shutdown()                         # free again after a clean shutdown


# ------------------------------------------------------------------------------------ Q8 failure/recovery
def test_crash_mid_task_recovered_on_restart_without_duplicate_execution(tmp_path, spec):
    clock = Clock(T0)
    d = make(tmp_path, spec, clock)
    policy_before = risk_mod.POLICY.sha256
    tid = submit_validate(d.ledger, "crash:1")
    d.ledger.assign(tid, "kraken-market-data", SUP)
    d.ledger.start(tid, "kraken-market-data")               # work begins ... then the computer loses power
    d.lock.release()
    d2 = make(tmp_path, spec, clock)                        # restart: lease still valid, but no live owner
    assert d2.recovered == [(tid, QUEUED)]
    assert "orphaned in RUNNING" in d2.ledger.task(tid)["last_error"]
    d2.scheduler.run()
    t = d2.ledger.task(tid)
    assert t["state"] == APPROVED and t["attempts"] == 2
    assert transitions(d2.ledger, tid, "COMPLETED") == 1    # ran to completion exactly once
    with pytest.raises(LedgerError):                        # the dead run cannot deliver a late result
        d.ledger.complete(tid, "kraken-market-data", {"late": True})
    assert risk_mod.POLICY.sha256 == policy_before and risk_mod.POLICY.max_leverage == 1.0
    assert {w["name"]: w for w in d2.health()}["kraken-risk"]["health_checks_passed"] is True
    d2.shutdown()


def test_lease_expiry_requeues_then_fails_and_late_result_refused(tmp_path, spec):
    clock = Clock(T0)
    d = make(tmp_path, spec, clock)
    led = d.ledger
    tid = submit_validate(led, "lease:1", max_attempts=2, timeout_s=60)
    led.assign(tid, "kraken-market-data", SUP)
    led.start(tid, "kraken-market-data")
    clock.t += 61
    with pytest.raises(LedgerError, match="lease"):
        led.complete(tid, "kraken-market-data", {"late": True})
    assert led.recover_expired(SUP) == [(tid, QUEUED)]
    led.assign(tid, "kraken-market-data", SUP)
    led.start(tid, "kraken-market-data")
    clock.t += 61
    assert led.recover_expired(SUP) == [(tid, FAILED)]
    rep = d.scheduler.run()
    assert rep["escalations"] == 1 and led.counts()[FAILED] == 1      # failed task stays visible
    d.shutdown()


def test_duplicate_task_submission_executes_once(tmp_path, spec):
    d = make(tmp_path, spec)
    a = d.run_stage("dup:1", "validate_data", VALIDATE)
    b = d.run_stage("dup:1", "validate_data", VALIDATE)
    assert a == b and len(d.ledger.tasks()) == 1 and transitions(d.ledger, a, "RUNNING") == 1
    assert any(e["kind"] == "duplicate_submission_ignored" for e in d.ledger.events(a))
    with pytest.raises(LedgerError):
        d.run_stage("dup:1", "validate_data", {**VALIDATE, "interval": "4h"})
    d.shutdown()


def test_invalid_data_blocks_reports_and_downstream_never_runs(tmp_path, spec):
    d = make(tmp_path, spec)
    ds = d.ctx._cache[("PF_XBTUSD", "1h")]
    ds.gaps = [(_ms("2026-03-01"), _ms("2026-03-01") + 5 * H)]
    r = d.research_cycle("BAD")
    assert r["stopped"] == "BAD:validate_data" and r["state"] == BLOCKED
    assert len(d.ledger.tasks()) == 1
    kinds = [(m["sender"], m["kind"], m["recipient"]) for m in d.ledger.messages()]
    assert ("kraken-market-data", "error_report", SUP) in kinds and (SUP, "escalation", "owner") in kinds
    from kraken_perps.dept.status import build_status
    st = build_status(d, tmp_path / "data")["tasks"]
    assert [(r["type"], r["state"]) for r in st["failed_assignments"]] == [("validate_data", BLOCKED)]
    assert st["failed_assignments"][0]["error"] and len(st["escalations"]) == 1
    d.shutdown()


def test_reviewer_rejection_stops_pipeline_and_stays_visible(tmp_path, spec, monkeypatch):
    orig = AuditWorker.review_task

    def picky(self, task):
        if task["task_type"] == "backtest":
            return False, {"reason": "test rejection"}
        return orig(self, task)

    monkeypatch.setattr(AuditWorker, "review_task", picky)
    d = make(tmp_path, spec)
    r = d.research_cycle("REJ")
    assert r["stopped"] == "REJ:backtest" and r["state"] == REJECTED
    assert d.ledger.counts()[REJECTED] == 1 and d.ledger.counts()[APPROVED] == 4
    assert not any(t["task_type"] in ("risk_review", "audit", "publish") for t in d.ledger.tasks())
    esc = [m for m in d.ledger.messages() if m["kind"] == "escalation"]
    assert len(esc) == 1 and esc[0]["recipient"] == "owner" and esc[0]["body"]["reason"] == "test rejection"
    assert not list((d.ctx.state_dir / "reports").glob("*.json"))
    from kraken_perps.dept.status import build_status
    st = build_status(d, tmp_path / "data")["tasks"]             # the Command Centre sees the rejection and why
    assert [(r["type"], r["review_reason"]) for r in st["rejected_reviews"]] == [("backtest", "test rejection")]
    assert [e["reason"] for e in st["escalations"]] == ["test rejection"]
    assert st["queue"] == [] and st["review_queue"] == []
    d.shutdown()


def test_supervisor_restart_resumes_cycle_without_repeating_stages(tmp_path, spec):
    clock = Clock(T0)
    d = make(tmp_path, spec, clock)
    first = d.research_cycle("RESUME", stop_after="preregister")
    d.shutdown()
    d2 = make(tmp_path, spec, clock)
    r = d2.research_cycle("RESUME")
    assert r.get("completed") and all(r["stages"][k] == v for k, v in first["stages"].items())
    assert all(transitions(d2.ledger, tid, "COMPLETED") == 1 for tid in r["stages"].values())
    d2.shutdown()


def test_usb_disconnected_is_reported_not_assumed(tmp_path):
    day = tmp_path / "data" / "2026-12-30"
    day.mkdir(parents=True)
    (day / "DONE.json").write_text("{}")
    h = capture_history(tmp_path / "data", tmp_path / "E_drive_missing")
    assert h["days_captured"] == 1 and h["usb_verified_days"] is None and "not reachable" in h["usb_note"]


def test_emergency_stop_fails_closed_when_jarvis_db_unreadable(tmp_path, spec):
    bad = tmp_path / "jarvis.db"
    bad.write_bytes(b"not a database")
    d = make(tmp_path, spec, jarvis_db=bad)
    assert d.estop.is_engaged() and d.estop.status()["jarvis"]["readable"] is False
    assert all(w["online"] for w in d.health())             # healthy workers; the stop is a control, not a fault
    r = d.research_cycle("ESTOP")
    assert r["stopped"] == "ESTOP:analyse_funding" and r["state"] == BLOCKED   # only read-only validation ran
    d.shutdown()


def test_retries_are_bounded(tmp_path, spec, monkeypatch):
    def flaky(self, tt, p):
        raise RuntimeError("transient")

    monkeypatch.setattr(MarketDataWorker, "handle", flaky)
    d = make(tmp_path, spec)
    with pytest.raises(StageStopped):
        d.run_stage("flaky:1", "validate_data", VALIDATE)
    t = d.ledger.tasks()[0]
    assert t["state"] == FAILED and t["attempts"] == 3
    led = d.ledger
    tid = submit_validate(led, "blk:1")
    for _ in range(2):
        led.block(tid, SUP, "needs a decision")
        led.requeue_blocked(tid, SUP)
    led.block(tid, SUP, "needs a decision")
    with pytest.raises(LedgerError, match="requeued"):
        led.requeue_blocked(tid, SUP)
    d.shutdown()


# ------------------------------------------------------------------------------------ Q5 messaging
def test_message_contract_rejects_violations_and_stores_nothing(tmp_path, spec):
    d = make(tmp_path, spec)
    led = d.ledger
    tid = submit_validate(led, "msg:1")
    n0 = len(led.messages())
    bad = [
        ("kraken-audit", "kraken-market-data", "task_assigned", {"task_id": tid, "task_type": "validate_data"}, tid),
        (SUP, "kraken-backtest", "task_assigned", {"task_id": tid, "task_type": "validate_data"}, tid),
        (SUP, SUP, "note", {}, None),
        ("kraken-risk", "*", "error_report", {"task_id": tid, "error": "x"}, tid),
        ("kraken-risk", SUP, "error_report", {"error": "x"}, None),
        ("kraken-risk", SUP, "order_request", {}, None),
        ("kraken-risk", "owner", "note", {}, None),
        ("kraken-risk", "nobody", "note", {}, None),
        ("kraken-risk", SUP, "error_report", {"task_id": "nope", "error": "x"}, "nope"),
        ("kraken-funding", "kraken-audit", "review_result", {"task_id": tid, "approved": True}, tid),
        ("kraken-risk", SUP, "note", "not an object", None),
    ]
    for args in bad:
        with pytest.raises(MessageRejected):
            led.send(*args)
    assert len(led.messages()) == n0
    with pytest.raises(LedgerError):
        led.send("ghost", SUP, "note", {})
    d.shutdown()


def test_inbox_resume_and_no_duplicate_processing(tmp_path, spec):
    d = make(tmp_path, spec)
    m1 = d.ledger.send(SUP, "kraken-risk", "note", {"n": 1})
    m2 = d.ledger.send(SUP, "kraken-risk", "note", {"n": 2})
    assert {m["id"] for m in d.ledger.inbox("kraken-risk")} == {m1["id"], m2["id"]}
    assert d.ledger.ack(m1["id"], "kraken-risk") is True
    d.lock.release()                                        # crash before m2 is processed
    d2 = make(tmp_path, spec)
    assert [m["id"] for m in d2.ledger.inbox("kraken-risk")] == [m2["id"]]
    assert d2.ledger.ack(m1["id"], "kraken-risk") is False  # never processed twice
    d2.shutdown()


def test_work_request_between_workers_with_provenance(tmp_path, spec):
    d = make(tmp_path, spec)
    sch = d.scheduler
    tid = sch.request_work("kraken-strategy", "validate_data", VALIDATE, idempotency_key="req:1",
                           reason="data check before proposing")
    assert sch.request_work("kraken-strategy", "validate_data", VALIDATE, idempotency_key="req:1",
                            reason="data check before proposing") == tid
    rep = sch.run()
    t = d.ledger.task(tid)
    assert t["state"] == APPROVED and t["reviewer"] == "kraken-audit" and rep["stalled"] == []
    assert t["payload"]["_request"] == {"by": "kraken-strategy", "chain": ["strategy"],
                                        "reason": "data check before proposing"}
    msg = sch.report_result(tid)
    assert msg["recipient"] == "kraken-strategy" and msg["body"]["state"] == APPROVED
    assert sch.report_result(tid) is None
    assert {m["id"] for m in d.ledger.inbox("kraken-strategy")} == {msg["id"]}
    d.shutdown()


def test_circular_self_and_overlong_requests_refused(tmp_path, spec):
    d = make(tmp_path, spec)
    sch = d.scheduler
    with pytest.raises(MessageRejected, match="own role"):
        sch.request_work("kraken-market-data", "validate_data", VALIDATE, idempotency_key="c1", reason="r")
    with pytest.raises(MessageRejected, match="circular"):
        sch.request_work("kraken-strategy", "validate_data", VALIDATE, idempotency_key="c2", reason="r",
                         chain=["market_data"])
    with pytest.raises(MessageRejected, match="longer"):
        sch.request_work("kraken-risk", "validate_data", VALIDATE, idempotency_key="c3", reason="r",
                         chain=["funding", "strategy", "backtest"])
    with pytest.raises(LedgerError, match="unknown dependency"):   # a dependency cycle cannot even be expressed
        d.ledger.submit("monitor_funding", {}, idempotency_key="cyc", owner_role="funding", reviewer_role="audit",
                        created_by=SUP, depends_on=("not-yet-created",))
    assert d.ledger.tasks() == []
    d.shutdown()


# ------------------------------------------------------------------------------------ Q7 supervisor
def test_priority_orders_assignment_and_run_reports_completion(tmp_path, spec):
    d = make(tmp_path, spec)
    led = d.ledger
    lo = submit_validate(led, "lo", priority=10)
    hi = led.submit("monitor_funding", {"symbols": ["PF_XBTUSD"]}, idempotency_key="hi", owner_role="funding",
                    reviewer_role="audit", created_by=SUP, priority=500)
    rep = d.scheduler.run()
    assert rep["actions"][0].startswith("assigned monitor_funding")
    assert led.task(lo)["state"] == APPROVED and led.task(hi)["state"] == APPROVED
    assert rep["stalled"] == [] and rep["counts"][APPROVED] == 2 and not rep["hit_step_limit"]
    d.shutdown()


def test_dependency_failure_propagates_and_is_escalated(tmp_path, spec, monkeypatch):
    def broken(self, tt, p):
        raise PermanentError("bad input")

    monkeypatch.setattr(MarketDataWorker, "handle", broken)
    d = make(tmp_path, spec)
    led = d.ledger
    a = submit_validate(led, "dep:a")
    b = led.submit("monitor_funding", {"symbols": ["PF_XBTUSD"]}, idempotency_key="dep:b", owner_role="funding",
                   reviewer_role="audit", created_by=SUP, depends_on=(a,))
    rep = d.scheduler.run()
    assert led.task(a)["state"] == FAILED and led.task(b)["state"] == BLOCKED
    assert "dependency validate_data" in led.task(b)["last_error"] and rep["escalations"] == 2
    d.shutdown()


def test_supervisor_cannot_approve_own_output_or_change_risk_or_clear_stop(tmp_path, spec):
    d = make(tmp_path, spec)
    led = d.ledger
    tid = led.submit("publish", {"x": 1}, idempotency_key="own", owner_role="supervisor", reviewer_role="audit",
                     created_by=SUP)
    led.assign(tid, SUP, SUP)
    led.start(tid, SUP)
    led.complete(tid, SUP, {"report": "r"})
    led.request_review(tid, SUP)
    with pytest.raises(LedgerError):
        led.review(tid, SUP, True, {})
    with pytest.raises(LedgerError):
        led.submit("backtest", {}, idempotency_key="self", owner_role="supervisor", reviewer_role="supervisor",
                   created_by=SUP)
    with pytest.raises(dataclasses.FrozenInstanceError):
        risk_mod.POLICY.max_leverage = 5.0
    with pytest.raises(ValueError):
        risk_mod.KrakenRiskPolicy(max_leverage=2.0)
    assert not any(hasattr(d.estop, n) for n in ("reset", "clear", "disengage", "release"))
    d.shutdown()


def test_status_document_is_json_and_reflects_shutdown(tmp_path, spec):
    from kraken_perps.dept.status import build_status
    d = make(tmp_path, spec)
    d.shutdown()
    st = json.loads(json.dumps(build_status(d, tmp_path / "data")))
    assert all(w["health"] == "OFFLINE" and w["last_stopped_utc"] for w in st["workers"])


def test_legacy_ledger_schema_migrates_in_place(tmp_path, spec):
    """The ledger on the owner's PC predates Phase Q; opening it must add the new columns and keep every row."""
    import sqlite3
    from pathlib import Path
    state = tmp_path / "state"
    state.mkdir()
    con = sqlite3.connect(state / "ledger.sqlite")
    con.executescript((Path(__file__).parent / "legacy_ledger_ddl.sql").read_text())
    con.execute("INSERT INTO workers(name,role,department,task_types_json,registered_at,heartbeat_at,state) "
                "VALUES('kraken-audit','audit','kraken','[]',1,1830000000,'IDLE')")
    con.execute("INSERT INTO events(at,task_id,actor,kind,detail_json) VALUES(1,NULL,'kraken-audit','legacy','{}')")
    con.commit()
    con.close()
    d = make(tmp_path, spec)
    cols = {r[1] for r in sqlite3.connect(state / "ledger.sqlite").execute("PRAGMA table_info(tasks)")}
    assert "priority" in cols
    ev = d.ledger.events()
    assert ev[0]["kind"] == "legacy"                         # old audit history preserved
    legacy = [e for e in ev if e["kind"] == "worker_crash_detected"]
    assert len(legacy) == 1 and "legacy record" in legacy[0]["detail"]["previous_state"]
    assert d.ledger.integrity()["ok"]
    d.shutdown()


def test_daily_runs_on_a_day_the_pre_phase_q_code_already_ran(tmp_path, spec):
    """Found by the Q9 operational test on the owner's PC: the 03:47 run (old code) had created
    daily:<day>:validate_data without max_age_hours, and the new payload under the same key was refused."""
    d = make(tmp_path, spec, Clock(_ms("2026-08-02") / 1000 + 3600))
    d.ledger.submit("validate_data", {"symbols": ["PF_XBTUSD", "PF_ETHUSD"], "interval": "1h"},
                    idempotency_key="daily:2026-08-02:validate_data", owner_role="market_data",
                    reviewer_role="audit", created_by="kraken-supervisor")
    with pytest.raises(LedgerError, match="different payload"):      # the guard itself stays strict
        d.ledger.submit("validate_data", {"symbols": ["PF_XBTUSD"]}, idempotency_key="daily:2026-08-02:validate_data",
                        owner_role="market_data", reviewer_role="audit", created_by="kraken-supervisor")
    out = d.daily([], day="2026-08-02")
    assert d.ledger.task(out["validate_data"])["state"] == APPROVED
    assert d.ledger.task(out["validate_data"])["idempotency_key"] == "daily:v2:2026-08-02:validate_data"
    d.shutdown()


def _dept_daily():
    import importlib.util
    from pathlib import Path
    p = Path(__file__).resolve().parent.parent / "tools" / "dept_daily.py"
    sp = importlib.util.spec_from_file_location("dept_daily_under_test", p)
    mod = importlib.util.module_from_spec(sp)
    sp.loader.exec_module(mod)
    return mod


def test_daily_job_writes_status_even_when_the_job_fails(tmp_path, monkeypatch):
    mod = _dept_daily()

    def boom(self, books, day=None):
        raise LedgerError("simulated failure inside the daily job")

    monkeypatch.setattr(KrakenDepartment, "daily", boom)
    (tmp_path / "data").mkdir()
    out = tmp_path / "status.json"
    rc = mod.main(["--data", str(tmp_path / "data"), "--state", str(tmp_path / "state"), "--status-out", str(out)])
    st = json.loads(out.read_text())
    assert rc == 1 and st["last_job"]["exit_code"] == 1 and "simulated failure" in st["last_job"]["error"]
    assert all(w["health"] == "OFFLINE" for w in st["workers"])          # shut down, not left "online"
    assert "FAILED: LedgerError" in (tmp_path / "state" / "dept_daily.log").read_text()


def test_daily_job_refused_by_lock_leaves_the_other_runs_status_alone(tmp_path):
    mod = _dept_daily()
    (tmp_path / "data").mkdir()
    out = tmp_path / "status.json"
    holder = KrakenDepartment(tmp_path / "data", tmp_path / "state")
    try:
        rc = mod.main(["--data", str(tmp_path / "data"), "--state", str(tmp_path / "state"), "--status-out", str(out)])
    finally:
        holder.shutdown()
    assert rc == 1 and not out.exists()
    assert "DepartmentBusy" in (tmp_path / "state" / "dept_daily.log").read_text()


def test_crash_drill_refuses_without_marker_and_real_abrupt_death_is_recovered(tmp_path):
    """A real process dies with os._exit mid-task (no cleanup). The next run detects the crash and recovers."""
    import subprocess
    import sys
    from pathlib import Path
    tool = Path(__file__).resolve().parent.parent / "tools" / "crash_drill.py"
    (tmp_path / "data").mkdir()
    state = tmp_path / "state"
    state.mkdir()
    args = [sys.executable, "-I", str(tool), "--data", str(tmp_path / "data"), "--state", str(state)]
    p = subprocess.run(args, capture_output=True, text=True)
    assert p.returncode != 0 and "refused" in p.stderr + p.stdout          # never on a state without the marker
    (state / "THIS_IS_A_DRILL_COPY").write_text("drill")
    p = subprocess.run(args, capture_output=True, text=True)
    assert p.returncode == 9, p.stderr
    info = json.loads(p.stdout.strip().splitlines()[-1])
    assert info["state"] == "RUNNING"
    d = KrakenDepartment(tmp_path / "data", state)                          # lock is free: the holder is dead
    try:
        assert d.recovered == [(info["task_id"], QUEUED)]
        crashes = [e for e in d.ledger.events() if e["kind"] == "worker_crash_detected"]
        assert {e["actor"] for e in crashes} >= {"kraken-market-data"} and len(crashes) == 7
        out = d.daily([])                                                   # same key: resumes, never duplicates
        assert out["validate_data"]["stopped"] == BLOCKED                  # blocked stage, reported
        keys = [t["idempotency_key"] for t in d.ledger.tasks()]
        assert keys.count(info["key"]) == 1
        t = d.ledger.task(info["task_id"])
        assert t["attempts"] == 2 and t["state"] == BLOCKED                 # empty capture dir: blocked, visible
    finally:
        d.shutdown()


def test_funding_monitor_reports_z_at_the_last_decision_or_why_not(tmp_path, spec):
    """The old monitor evaluated the NEXT midnight, which the frozen S2 rule can almost never score with data
    captured today; the dashboard then blamed 'stale funding'. It now scores the last decision time and says why
    when the frozen rule leaves z undefined."""
    from kraken_perps.dept.workers import FundingWorker
    from kraken_perps.research import s2
    d = make(tmp_path, spec, Clock(_ms("2026-08-02") / 1000 + 3600))
    out = d.daily([], day="2026-08-02")
    fu = d.ledger.task(out["monitor_funding"])["result"]["symbols"]
    for sym, v in fu.items():
        fi = s2.FundingIndex(d.ctx.dataset(sym).funding)
        t = _ms(v["z_decision_utc"][:10])
        assert v["z_decision_utc"] <= v["latest_utc"] and v["z_at_last_decision"] == s2.zscore(fi, t)
        assert (v["z_note"] is None) == (v["z_at_last_decision"] is not None)
        assert "z_at_next_decision" not in v
    fi = s2.FundingIndex(d.ctx.dataset("PF_XBTUSD").funding[:10])
    assert "fewer than 24" in FundingWorker._z_note(fi, fi.t[-1])
    d.shutdown()
