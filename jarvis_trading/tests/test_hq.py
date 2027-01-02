"""Research HQ: integration and recovery tests (Phase R, sections 8 and 10).

End-to-end tests run the real ``hq_daily.py`` with real worker processes against stub department tools
(``hq_env.py``); in-process tests drive the store, workers and supervisor directly with short leases."""
from __future__ import annotations

import hashlib
import json
import os
import re
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from hq_env import HQ_TOOLS, calls, make_env, write_capture_day
from jarvis_trading.dashboard import render_hq
from jarvis_trading.hq import collab
from jarvis_trading.hq.departments import WORKERS, _load_result, auditor_reviewers, load_config
from jarvis_trading.hq.proclock import LockBusy, ProcessLock
from jarvis_trading.hq.runtime import Outcome, Supervisor, Timing, Worker
from jarvis_trading.hq.safety import PROHIBITED, EmergencyStop, ProhibitedAction, create_live_order, prohibit
from jarvis_trading.hq.status import build as build_status
from jarvis_trading.hq.store import (ApprovalError, DuplicateConflict, HQStore, MessageRejected, NotOwner,
                                     StoreError)

FAST = Timing(hb_interval=0.1, lease_s=0.6, hb_timeout=0.5, poll=0.02, role_grace_s=1.0)
SRC = Path(__file__).resolve().parent.parent


def run_daily(env, *extra, timeout=240):
    p = subprocess.run([sys.executable, str(HQ_TOOLS / "hq_daily.py"), "--config", str(env["config"]),
                        "--deadline-min", "3", *extra], capture_output=True, text=True, timeout=timeout,
                       env={**os.environ, **env["env"]})
    return p


def status(env) -> dict:
    return json.loads(Path(env["cfg"]["status_out"]).read_text())


def states(env) -> dict:
    return {t["type"]: t["state"] for t in status(env)["last_cycle"]["tasks"]}


def sha_file(p) -> str:
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def jarvis_db(path: Path, engaged: int = 0) -> Path:
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE emergency_stop(id INTEGER PRIMARY KEY, engaged INTEGER, reason TEXT, changed_at TEXT)")
    con.execute("INSERT INTO emergency_stop VALUES(1, ?, 'test', '2027-01-01T00:00:00+00:00')", (engaged,))
    con.commit()
    con.close()
    return path


# --------------------------------------------------------------------------------------------- end to end
@pytest.fixture
def env(tmp_path):
    e = make_env(tmp_path / "hq")
    jdb = jarvis_db(tmp_path / "jarvis_copy.db")
    cfg = json.loads(e["config"].read_text())
    cfg["jarvis_db"] = str(jdb)
    e["config"].write_text(json.dumps(cfg))
    e["cfg"] = load_config(e["config"])
    e["jarvis_db"] = jdb
    return e


def test_full_daily_cycle_both_departments(env):
    before = sha_file(env["jarvis_db"])
    p = run_daily(env)
    assert p.returncode == 0, p.stdout + p.stderr
    doc = status(env)
    assert set(states(env).values()) == {"APPROVED"} and len(states(env)) == 12
    reg = {w["name"]: w for w in doc["registry"]}
    # both departments registered: HQ-native NASDAQ workers and the Kraken department's own 7 workers (mirrored)
    assert {n for n, w in reg.items() if w["department"] == "nasdaq"} == {
        "nasdaq-data", "nasdaq-research", "nasdaq-backtest", "nasdaq-review"}
    assert sorted(n for n, w in reg.items() if w["kind"] == "mirror") == sorted(
        ["kraken-supervisor", "kraken-market-data", "kraken-funding", "kraken-strategy", "kraken-risk",
         "kraken-backtest", "kraken-audit"])
    assert reg["hq-kraken-gateway"]["department"] == "kraken"
    assert reg["kraken-market-data"]["last_success_task"] == "t-k1"        # read from the Kraken ledger
    # no false "online": every process worker stopped before the status was written
    assert all(w["status"] == "OFFLINE" for w in doc["registry"]) and doc["registry_summary"]["online"] == 0
    assert all(w["health_checks_passed"] for w in doc["registry"] if w["kind"] == "process")
    # every task: owner != reviewer, full lifecycle in the persistent history, structured messages
    store = HQStore(Path(env["cfg"]["state_dir"]) / "hq.db")
    for t in store.tasks():
        assert t["reviewer"] and t["reviewer"] != t["owner"]
        path = [e["to_state"] for e in store.events(t["id"])]
        assert path[:6] == ["QUEUED", "ASSIGNED", "RUNNING", "COMPLETED", "UNDER_REVIEW", "APPROVED"], path
        kinds = {m["kind"] for m in store.messages(t["id"])}
        assert {"task_assigned", "work_result", "review_requested", "review_result"} <= kinds
        assert t["inputs"]["provenance"]
    # approved outputs stored with a verified SHA-256 manifest
    arch = next((Path(env["cfg"]["state_dir"]) / "archive").glob("daily_*"))
    lines = (arch / "SHA256SUMS").read_text().splitlines()
    assert len(lines) >= 10
    for line in lines:
        h, rel = line.split("  ", 1)
        assert sha_file(arch / rel) == h
    # scheduled run auditable; JARVIS database only read
    assert doc["last_job"]["exit_code"] == 0 and doc["last_job"]["run_id"]
    assert sha_file(env["jarvis_db"]) == before
    assert doc["emergency_stop"]["jarvis"]["engaged"] is False
    log = (Path(env["cfg"]["state_dir"]) / "hq_daily.log").read_text()
    assert "cycle daily:" in log and "COMPLETED" in log


def test_dashboard_values_match_backend(env):
    assert run_daily(env).returncode == 0
    doc = status(env)
    page = Path(env["cfg"]["command_centre_out"]).read_text()
    rs, tc = doc["registry_summary"], doc["tasks"]["counts"]
    assert f'{rs["total"]} registered ({rs["process_workers"]} HQ processes, {rs["mirrored"]} mirrored' in page
    assert f'{tc["APPROVED"]} approved' in page and f'{tc["FAILED"]} failed' in page
    for w in doc["registry"]:
        assert f"<td>{w['name']}</td>" in page
    for sec in ("JARVIS OPERATIONS", "AI NASDAQ TRADER", "KRAKEN PERPETUALS", "Approval inbox",
                "ChatGPT and Claude collaboration", 'name="viewport"'):
        assert sec in page
    assert "not connected" in page and ">connected<" not in page          # no pretend AI integration
    # rebuilding from the same backend state gives the same numbers
    again = render_hq(doc, {})
    assert f'{tc["APPROVED"]} approved' in again


def test_same_day_rerun_does_not_execute_twice(env):
    assert run_daily(env).returncode == 0
    ids = sorted(t["id"] for t in status(env)["last_cycle"]["tasks"])
    n_calls = len(calls(env))
    p = run_daily(env)
    assert p.returncode == 0, p.stdout
    assert sorted(t["id"] for t in status(env)["last_cycle"]["tasks"]) == ids
    assert len(calls(env)) == n_calls                          # no department tool ran again
    store = HQStore(Path(env["cfg"]["state_dir"]) / "hq.db")
    assert all(t["attempts"] == 1 for t in store.tasks())


def test_network_interruption_is_retried(env):
    (env["faults"] / "capture_fail").write_text("1")
    assert run_daily(env).returncode == 0
    t = next(t for t in status(env)["last_cycle"]["tasks"] if t["type"] == "kraken.collect")
    assert t["state"] == "APPROVED" and t["attempts"] == 2
    assert calls(env).count("daily_capture mirror") == 2


def test_missing_usb_mirror_is_reported_not_fatal(env):
    import shutil
    shutil.rmtree(env["cfg"]["kraken"]["mirror"])
    assert run_daily(env).returncode == 0
    assert "daily_capture" in calls(env) and "daily_capture mirror" not in calls(env)
    store = HQStore(Path(env["cfg"]["state_dir"]) / "hq.db")
    integ = store.tasks("type='kraken.data_integrity'")[0]
    assert integ["result"]["mirror"] == "not reachable"


def test_corrupt_data_stops_affected_research_only(env):
    day = sorted(p.name for p in (Path(env["cfg"]["kraken"]["capture_root"]) / "data").iterdir())[-1]
    write_capture_day(Path(env["cfg"]["kraken"]["capture_root"]), day, corrupt=True)
    p = run_daily(env)
    assert p.returncode == 4, p.stdout
    s = states(env)
    assert s["kraken.data_integrity"] == "BLOCKED"
    assert s["kraken.collect"] == s["kraken.daily"] == s["kraken.research_repro"] == "BLOCKED"
    assert s["mnq.backtest"] == "APPROVED" and s["ops.daily_summary"] == "APPROVED"
    assert "dept_daily" not in calls(env) and "research_repro" not in calls(env)
    t = next(t for t in status(env)["last_cycle"]["tasks"] if t["type"] == "kraken.data_integrity")
    assert "integrity problem" in t["error"]
    summary = next((Path(env["cfg"]["state_dir"]) / "archive").glob("summary_*.md")).read_text()
    assert "kraken.data_integrity | BLOCKED" in summary
    esc = status(env)["escalations"]
    assert any(e["type"] == "kraken.data_integrity" for e in esc)


def test_stale_and_incomplete_data_blocked(tmp_path):
    e = make_env(tmp_path / "hq", days_back=(6,))
    write_capture_day(Path(e["cfg"]["kraken"]["capture_root"]), "2099-01-01", done=False)   # incomplete day
    assert run_daily(e).returncode == 4
    st = HQStore(Path(e["cfg"]["state_dir"]) / "hq.db").tasks("type='kraken.data_integrity'")[0]
    assert st["state"] == "BLOCKED" and "stale" in st["error"]
    assert "2099-01-01" in st["result"]["incomplete_days"]


def test_render_refreshes_page_after_a_request_and_keeps_last_job(env):
    assert run_daily(env).returncode == 0
    last = status(env)["last_job"]

    def cli(*a):
        return subprocess.run([sys.executable, str(HQ_TOOLS / "hq.py"), "--config", str(env["config"]), *a],
                              capture_output=True, text=True, timeout=60, env={**os.environ, **env["env"]})
    r = cli("request", "production_deployment", "schedule the HQ daily job", "--args", '{"task": "x"}', "--by", "claude")
    assert r.returncode == 0, r.stderr
    aid = r.stdout.strip()
    assert all(a["id"] != aid for a in status(env)["approvals"]["pending"])       # page not yet refreshed
    r = cli("render")
    assert r.returncode == 0, r.stderr
    doc = status(env)
    pend = [a for a in doc["approvals"]["pending"] if a["id"] == aid]
    assert pend and pend[0]["requested_by"] == "claude"       # who filed it is recorded as given
    assert doc["last_job"] == last                             # the last real cycle is kept, not invented
    assert aid in Path(env["cfg"]["command_centre_out"]).read_text()


def test_scheduled_job_without_a_job_record_is_not_shown_as_an_exit_code(env):
    # found on the PC: the production Kraken status was written by code that recorded no last_job
    assert run_daily(env).returncode == 0
    doc = status(env)
    doc["scheduled_runs"] = {"old": {"generated_utc": "2027-01-01T01:47:08+00:00", "last_job": None},
                             "bad": {"error": "unreadable: <OSError>"}}
    page = render_hq(doc, {})
    assert "no job record in its status file" in page and "2027-01-01 01:47" in page
    assert "exit None" not in page and "unreadable: &lt;OSError&gt;" in page and "&amp;lt;" not in page


def test_missing_study_data_blocks_repro_with_reason(env):
    # found in the first real PC run: the study data folder did not hold the published S2 period
    (env["faults"] / "repro_no_candles").write_text("1")
    assert run_daily(env).returncode == 4
    t = HQStore(Path(env["cfg"]["state_dir"]) / "hq.db").tasks("type='kraken.research_repro'")[0]
    assert t["state"] == "BLOCKED" and "no candles for the published study period" in t["error"]
    assert t["attempts"] == 1                                  # a missing input is not retried
    assert states(env)["kraken.daily"] == "APPROVED" and states(env)["mnq.backtest"] == "APPROVED"


def test_missing_mnq_data_blocks_nasdaq_research(env):
    (env["faults"] / "mnq_missing").write_text("1")
    assert run_daily(env).returncode == 4
    s = states(env)
    assert s["mnq.validate_data"] == s["mnq.context"] == s["mnq.backtest"] == "BLOCKED"
    assert s["kraken.daily"] == "APPROVED"                     # the other department is unaffected
    assert s["mnq.status"] == "APPROVED"                       # status still published, showing the blocker


def test_failed_department_job_is_auditable(env):
    (env["faults"] / "daily_fail").write_text("9")
    assert run_daily(env).returncode == 4
    doc = status(env)
    t = next(t for t in doc["last_cycle"]["tasks"] if t["type"] == "kraken.daily")
    assert t["state"] == "FAILED" and t["attempts"] == 2 and "exit 1" in t["error"]
    assert doc["scheduled_runs"]["KrakenPerpsDeptDaily"]["last_job"]["exit_code"] == 1
    assert any(e["type"] == "kraken.daily" and e["state"] == "FAILED" for e in doc["escalations"])


def test_independent_review_rejection(env):
    (env["faults"] / "review_reject").write_text("1")
    assert run_daily(env).returncode == 4
    store = HQStore(Path(env["cfg"]["state_dir"]) / "hq.db")
    t = store.tasks("type='mnq.backtest'")[0]
    assert t["state"] == "REJECTED" and t["reviewer"] == "nasdaq-review" and t["owner"] == "nasdaq-backtest"
    assert any("independent review exit 2" in r for r in t["review"]["reasons"])
    assert states(env)["ops.daily_summary"] == "APPROVED"


def test_worker_process_crash_is_recovered(env):
    (env["faults"] / "backtest_sleep").write_text("4")
    proc = subprocess.Popen([sys.executable, str(HQ_TOOLS / "hq_daily.py"), "--config", str(env["config"]),
                             "--deadline-min", "3"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                            env={**os.environ, **env["env"]})
    db = Path(env["cfg"]["state_dir"]) / "hq.db"
    killed, t0 = None, time.time()
    while time.time() - t0 < 60 and killed is None:
        time.sleep(0.2)
        if not db.exists():
            continue
        s = HQStore(db)
        t = s.tasks("type='mnq.backtest' AND state='RUNNING'")
        if t:
            pid = s.worker("nasdaq-backtest")["pid"]
            os.kill(pid, getattr(signal, "SIGKILL", signal.SIGTERM))   # TerminateProcess on Windows
            killed = pid
        s.close()
    out, _ = proc.communicate(timeout=180)
    assert killed, out
    assert proc.returncode == 0, out
    s = HQStore(db)
    t = s.tasks("type='mnq.backtest'")[0]
    assert t["state"] == "APPROVED" and t["attempts"] == 2
    w = s.worker("nasdaq-backtest")
    assert w["restarts"] >= 1 and "heartbeat lost" in (w["recovery_status"] or "") + out
    assert "exited" in out and "restart 1/2" in out
    assert w["pid"] != killed


def test_two_supervisors_cannot_run(env):
    lock = ProcessLock(Path(env["cfg"]["state_dir"]) / "locks" / "supervisor.lock")
    lock.acquire()
    try:
        p = run_daily(env)
        assert p.returncode == 2 and "REFUSED" in p.stdout
        assert HQStore(Path(env["cfg"]["state_dir"]) / "hq.db").tasks() == []
    finally:
        lock.release()


def test_emergency_stop_in_jarvis_blocks_all_work(env):
    jarvis_db(env["jarvis_db"].with_name("engaged.db"), engaged=1)
    cfg = json.loads(env["config"].read_text())
    cfg["jarvis_db"] = str(env["jarvis_db"].with_name("engaged.db"))
    env["config"].write_text(json.dumps(cfg))
    p = run_daily(env, "--deadline-min", "0.15")
    assert p.returncode == 1
    assert calls(env) == []                                     # no department tool ran
    doc = status(env)
    assert doc["emergency_stop"]["engaged"] is True
    assert all(s in ("CANCELLED", "QUEUED") for s in states(env).values())
    assert "emergency stop engaged: nothing assigned" in (Path(env["cfg"]["state_dir"]) / "hq_daily.log").read_text() \
        or doc["tasks"]["counts"]["CANCELLED"] == 12


# ---------------------------------------------------------------------------------------------- in-process
@pytest.fixture
def hq(tmp_path):
    store = HQStore(tmp_path / "hq.db")
    est = EmergencyStop(tmp_path)
    return store, est, tmp_path


def _worker(store, est, path, name, role, handlers=None, reviewers=None, dept="nasdaq", timing=FAST):
    w = Worker(store, name, dept, role, handlers or {}, reviewers or {}, {"ok": lambda: True}, path, est, timing)
    assert w.start()
    return w


def _submit(store, key="k1", role="r_work", rev="r_rev", **kw):
    return store.submit("x.work", "nasdaq", role, {"n": 1}, key, reviewer_role=rev, **kw)


def _ok(task, cancel):
    return Outcome("OK", None, {"v": 1}, None, None)


def _approve(task, cancel):
    return Outcome("APPROVED", reasons=["checked"])


def test_tasks_survive_restart_and_duplicates_refused(hq):
    store, est, path = hq
    a = _submit(store)
    assert _submit(store) == a                                  # same key, same payload: same task
    with pytest.raises(DuplicateConflict):
        store.submit("x.work", "nasdaq", "r_work", {"n": 2}, "k1", reviewer_role="r_rev")
    store.close()
    s2 = HQStore(path / "hq.db")                                # restart
    assert s2.task(a)["state"] == "QUEUED" and len(s2.events(a)) == 1
    with pytest.raises(sqlite3.DatabaseError):
        s2.con.execute("DELETE FROM task_events")               # history is append-only
    assert s2.integrity()["ok"]


def test_workers_communicate_through_task_system(hq):
    store, est, path = hq
    a = _worker(store, est, path, "research", "r_research")
    b = _worker(store, est, path, "backtest", "r_backtest")
    rv = _worker(store, est, path, "review", "r_review")
    tid = store.request_work("research", None, "x.backtest", "nasdaq", "r_backtest", {"h": "H15"},
                             "needs a backtest", "r_review")
    t = store.task(tid)
    assert t["inputs"]["requested_by"] == "research" and t["requested_by"] == "research"
    req = store.messages()[0]
    assert req["kind"] == "work_request" and req["recipient"] == "backtest"
    with pytest.raises(MessageRejected):                        # circular: back to a worker already in the chain
        store.send("backtest", "research", "work_request", {"task_type": "x", "reason": "y"}, parent_id=req["id"])
    with pytest.raises(MessageRejected):
        store.send("research", "research", "note", {"text": "self"})
    with pytest.raises(MessageRejected):
        store.send("research", "nobody", "note", {"text": "?"})
    with pytest.raises(MessageRejected):
        store.send("research", "backtest", "work_result", {"task_id": tid})           # missing body field
    with pytest.raises(MessageRejected):
        store.send("research", "owner", "note", {"text": "hi"})                       # only escalations to owner
    with pytest.raises(MessageRejected):
        store.request_work("research", None, "x", "nasdaq", "r_research", {}, "own role", "r_review")
    b.handlers = {"x.backtest": _ok}
    rv.reviewers = {"x.backtest": _approve}
    sup = Supervisor(store, path, est, FAST)
    sup.start()
    for _ in range(6):
        sup.tick()
        for w in (a, b, rv):
            w.poll_once()
    assert store.task(tid)["state"] == "APPROVED"
    assert store.task(tid)["owner"] == "backtest" and store.task(tid)["reviewer"] == "review"
    for w in (a, b, rv):
        w.stop()
    sup.stop()


def test_no_self_review_and_correction_loop(hq):
    store, est, path = hq
    w = _worker(store, est, path, "author", "r_work")
    tid = _submit(store, max_revisions=1)
    store.assign(tid, "author")
    tok = store.start(tid, "author", 5)
    store.finish(tid, "author", tok, "OK", result={}, output_ref=None, output_sha=None)
    with pytest.raises(StoreError):
        store.to_review(tid, "author")                          # the owner may not review its own task
    rv = _worker(store, est, path, "rev", "r_rev")
    store.to_review(tid, "rev")
    tok = store.start_review(tid, "rev", 5)
    assert store.finish_review(tid, "rev", tok, "REJECTED", ["numbers differ"]) == "ASSIGNED"
    t = store.task(tid)
    assert t["owner"] == "author" and t["revision"] == 1 and t["review"]["reasons"] == ["numbers differ"]
    tok = store.start(tid, "author", 5)
    store.finish(tid, "author", tok, "OK", result={"fixed": True})
    store.to_review(tid, "rev")
    tok = store.start_review(tid, "rev", 5)
    assert store.finish_review(tid, "rev", tok, "REJECTED", ["still wrong"]) == "REJECTED"
    sup = Supervisor(store, path, est, FAST)
    sup.start()
    sup.tick()
    assert any(m["kind"] == "escalation" and m["body"]["state"] == "REJECTED" for m in store.messages(tid))
    w.stop(), rv.stop(), sup.stop()


def test_reviewer_rejects_output_changed_after_finish(tmp_path):
    f = tmp_path / "result.json"
    f.write_text(json.dumps({"result": {"exit_code": 0, "failures": 0}}))
    task = {"output_ref": str(f), "output_sha": sha_file(f), "id": "t"}
    assert _load_result(task)[0] == {"exit_code": 0, "failures": 0}
    f.write_text(json.dumps({"result": {"exit_code": 0, "failures": 0, "x": 1}}))
    r = auditor_reviewers({"state_dir": str(tmp_path)}, None)["kraken.collect"](task, None)
    assert r.status == "REJECTED" and "SHA-256 mismatch" in r.reasons[0]


def test_slow_but_healthy_worker_keeps_its_task(hq):
    """A long model or tool call must not get a healthy worker shut down: the heartbeat renews the lease."""
    store, est, path = hq

    def slow(task, cancel):
        time.sleep(FAST.lease_s * 4)
        return Outcome("OK", None, {}, None, None)
    w = _worker(store, est, path, "slow", "r_work", {"x.work": slow})
    sup = Supervisor(store, path, est, FAST)
    sup.start()
    tid = _submit(store)
    sup.tick()
    th = threading.Thread(target=w.poll_once)
    th.start()
    end = time.time() + FAST.lease_s * 5
    while time.time() < end:
        sup.tick()
        time.sleep(0.05)
    th.join()
    t = store.task(tid)
    assert t["state"] == "COMPLETED" and t["attempts"] == 1
    assert store.worker("slow")["status"] not in ("ERROR", "RECOVERING")
    assert not any("heartbeat lost" in a for a in sup.actions)
    w.stop(), sup.stop()


def test_dead_worker_task_recovered_and_late_result_refused(hq):
    store, est, path = hq
    w = _worker(store, est, path, "dies", "r_work")
    sup = Supervisor(store, path, est, FAST)
    sup.start()
    tid = _submit(store)
    sup.tick()
    tok = store.start(tid, "dies", FAST.lease_s)
    w._stop.set()                                               # heartbeat stops: the process is gone
    w._hb.join()
    time.sleep(FAST.hb_timeout + 0.2)
    acts = sup.tick()
    assert "dies heartbeat lost" in acts
    assert store.worker("dies")["status"] == "ERROR"
    assert store.task(tid)["state"] == "QUEUED" and store.task(tid)["owner"] is None
    with pytest.raises(NotOwner):                               # the zombie's late result cannot land
        store.finish(tid, "dies", tok, "OK", result={})
    w.lock.release()
    w2 = Worker(store, "dies", "nasdaq", "r_work", {"x.work": _ok}, {}, {"ok": lambda: True}, path, est, FAST)
    w2.start()
    assert store.worker("dies")["restarts"] == 1 and "restarted after ERROR" in store.worker("dies")["recovery_status"]
    sup.tick()
    w2.poll_once()
    t = store.task(tid)
    assert t["state"] == "COMPLETED" and t["attempts"] == 2
    w2.stop(), sup.stop()


def test_supervisor_restart_during_active_task(hq):
    store, est, path = hq
    gate = threading.Event()

    def work(task, cancel):
        gate.wait(5)
        return Outcome("OK", None, {}, None, None)
    w = _worker(store, est, path, "worker", "r_work", {"x.work": work})
    s1 = Supervisor(store, path, est, FAST)
    s1.start()
    tid = _submit(store)
    s1.tick()
    th = threading.Thread(target=w.poll_once)
    th.start()
    time.sleep(0.2)
    s1.lock.release()                                           # supervisor process dies without stopping
    s2 = Supervisor(store, path, est, FAST)
    s2.start()
    assert store.worker("hq-supervisor")["restarts"] == 1
    for _ in range(5):
        s2.tick()
        time.sleep(0.1)
    assert store.task(tid)["state"] == "RUNNING"                # untouched: its worker is alive
    gate.set()
    th.join()
    assert store.task(tid)["state"] == "COMPLETED" and store.task(tid)["attempts"] == 1
    w.stop(), s2.stop()


def test_second_supervisor_process_lock(hq):
    store, est, path = hq
    s1 = Supervisor(store, path, est, FAST)
    s1.start()
    code = ("import sys; sys.path.insert(0, %r); from jarvis_trading.hq.proclock import ProcessLock, LockBusy\n"
            "try:\n    ProcessLock(%r).acquire(); print('ACQUIRED')\nexcept LockBusy: print('BUSY')"
            % (str(SRC / "src"), str(path / "locks" / "supervisor.lock")))
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip() == "BUSY"
    s1.stop()
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip() == "ACQUIRED"


def test_runtime_cap_cancels_task_not_worker(hq):
    store, est, path = hq

    def hang(task, cancel):
        if cancel.wait(10):
            from jarvis_trading.hq.runtime import Cancelled
            raise Cancelled("stopped")
        return Outcome("OK", None, {}, None, None)
    w = _worker(store, est, path, "w", "r_work", {"x.work": hang})
    sup = Supervisor(store, path, est, FAST)
    sup.start()
    tid = _submit(store, max_runtime_s=0.5, max_attempts=1)
    sup.tick()
    th = threading.Thread(target=w.poll_once)
    th.start()
    end = time.time() + 5
    while th.is_alive() and time.time() < end:
        sup.tick()
        time.sleep(0.05)
    th.join(1)
    assert store.task(tid)["state"] == "FAILED" and "stopped" in store.task(tid)["error"]
    assert store.worker("w")["status"] == "IDLE"                # the worker stays healthy
    w.stop(), sup.stop()


def test_unhealthy_worker_never_gets_work(hq):
    store, est, path = hq
    w = Worker(store, "sick", "nasdaq", "r_work", {"x.work": _ok}, {}, {"python": lambda: (False, "missing")}, path,
               est, FAST)
    assert w.start() is False
    assert store.worker("sick")["status"] == "ERROR" and "python" in store.worker("sick")["last_error"]
    sup = Supervisor(store, path, est, FAST)
    sup.start()
    tid = _submit(store)
    sup.tick()
    assert store.task(tid)["state"] == "QUEUED"
    time.sleep(FAST.role_grace_s + 0.1)
    sup.tick()
    assert store.task(tid)["state"] == "BLOCKED" and "no healthy worker" in store.task(tid)["error"]
    w.stop(), sup.stop()


def test_stale_heartbeat_shown_as_error_not_online(hq):
    store, est, path = hq
    store.register("w", "nasdaq", "r_work", status="IDLE")
    store.set_worker("w", last_heartbeat=time.time() - 999, started=time.time() - 1000)
    doc = build_status(store, est, 5.0)
    w = next(x for x in doc["registry"] if x["name"] == "w")
    assert w["status"] == "ERROR" and w["online"] is False and "heartbeat lost" in w["note"]


# ------------------------------------------------------------------------------------------------- safety
def test_emergency_stop_blocks_assignment_and_work(hq):
    store, est, path = hq
    w = _worker(store, est, path, "w", "r_work", {"x.work": _ok})
    sup = Supervisor(store, path, est, FAST)
    sup.start()
    est.engage("owner", "test")
    tid = _submit(store)
    assert "emergency stop engaged: nothing assigned" in sup.tick()
    assert store.task(tid)["state"] == "QUEUED"
    store.assign(tid, "w")
    assert w.poll_once() is False and store.task(tid)["state"] == "ASSIGNED"
    w.stop(), sup.stop()


def test_emergency_stop_fails_closed(tmp_path):
    bad = tmp_path / "broken.db"
    bad.write_text("not a database")
    est = EmergencyStop(tmp_path / "s", bad)
    assert est.is_engaged() is True
    assert EmergencyStop(tmp_path / "s2", jarvis_db(tmp_path / "j.db", engaged=1)).is_engaged() is True
    assert EmergencyStop(tmp_path / "s3", jarvis_db(tmp_path / "k.db", engaged=0)).is_engaged() is False
    stop = tmp_path / "dept_STOP.json"
    stop.write_text("{}")
    assert EmergencyStop(tmp_path / "s4", None, (stop,)).is_engaged() is True


def test_no_live_order_can_be_created():
    with pytest.raises(ProhibitedAction):
        create_live_order("PF_XBTUSD", "buy", 1)
    for a in PROHIBITED:
        with pytest.raises(ProhibitedAction):
            prohibit(a, approved=True)
    # no HQ code or adapter references private or order endpoints, keys or broker SDKs
    files = list((SRC / "src" / "jarvis_trading" / "hq").glob("*.py")) + list(HQ_TOOLS.glob("hq*.py")) + \
        list((HQ_TOOLS / "adapters").glob("*.py"))
    bad = re.compile(r"sendorder|editorder|cancelorder|/api/v3/(send|edit|cancel)|openpositions|accounts\b|"
                     r"api[_-]?secret|apikey\s*=|[\"']Authent[\"']|ibapi|ccxt|alpaca|tradovate", re.I)
    for f in files:
        for i, line in enumerate(f.read_text().splitlines(), 1):
            assert not bad.search(line), f"{f.name}:{i}: {line.strip()}"


def test_approval_inbox(hq):
    store, est, path = hq
    store.register("worker", "nasdaq", "r_work")
    tid = store.submit("x.promote", "nasdaq", "r_work", {"strategy": "H19"}, "p1", reviewer_role="r_rev",
                       approval_action="strategy_promotion", requested_by="worker")
    t = store.task(tid)
    assert t["state"] == "BLOCKED" and "awaiting owner approval" in t["error"]
    aid = t["approval_id"]
    sha = store.approvals("PENDING")[0]["args_sha"]
    with pytest.raises(ApprovalError):
        store.decide(aid, "APPROVED", "worker", sha[:12])      # a worker cannot approve
    with pytest.raises(ApprovalError):
        store.decide(aid, "APPROVED", "owner", "0" * 12)        # must confirm the exact request
    with pytest.raises(ApprovalError):
        store.decide(aid, "APPROVED", "owner", sha[:6])
    store.decide(aid, "APPROVED", "owner", sha[:12], "ok")
    assert store.task(tid)["state"] == "QUEUED"
    live = store.request_approval("live_trading", "go live", {"x": 1}, "worker")
    with pytest.raises(ApprovalError):
        store.decide(live, "APPROVED", "owner", store.approvals("PENDING")[0]["args_sha"][:12])
    with pytest.raises(ApprovalError):
        store.request_approval("research_task", "not sensitive", {}, "worker")
    for action in ("risk_config_change", "credentialed_data_provider", "paid_service", "production_deployment",
                   "protected_database_change"):
        a = store.request_approval(action, action, {"a": action}, "worker")
        asha = next(x for x in store.approvals("PENDING") if x["id"] == a)["args_sha"]
        store.decide(a, "APPROVED", "owner", asha[:12])
        store.consume(a, action, {"a": action}, "hq")
        with pytest.raises(ApprovalError):
            store.consume(a, action, {"a": action}, "hq")       # one use only


def test_ai_collaboration_relay(hq, tmp_path):
    store, est, path = hq
    collab.register_agents(store)
    assert all(collab.integration(a)["connected"] is False for a in collab.AGENTS)
    out, inbox = tmp_path / "out", tmp_path / "in"
    tid = collab.prepare(store, out, "chatgpt", "research", "Funding study", "Check S2 funding z", ["docs/x.md"],
                         reviewer="claude")
    packet = next(out.glob(f"{tid}_r0.md")).read_text()
    tag = next(line for line in packet.splitlines() if line.startswith("TASK-ID"))
    with pytest.raises(collab.CollabError):
        collab.submit(store, inbox, tid, "chatgpt", "no id here")
    with pytest.raises(collab.CollabError):
        collab.submit(store, inbox, tid, "claude", tag + "\nanswer")           # not the assigned agent
    with pytest.raises(collab.CollabError):
        collab.submit(store, inbox, tid, "chatgpt", tag + "\napi_key=abcd1234secret")
    collab.submit(store, inbox, tid, "chatgpt", tag + "\nFirst answer")
    with pytest.raises(collab.CollabError):
        collab.review(store, out, tid, "chatgpt", "APPROVED", ["mine"])         # no self-approval
    with pytest.raises(collab.CollabError):
        collab.review(store, out, tid, "claude", "REJECTED", [])                # reasons required
    collab.review(store, out, tid, "claude", "REJECTED", ["cite the data file"])
    assert store.task(tid)["state"] == "ASSIGNED" and (out / f"{tid}_r1.md").exists()
    assert "cite the data file" in (out / f"{tid}_r1.md").read_text()
    collab.submit(store, inbox, tid, "chatgpt", tag + "\nSecond answer citing data/x.json")
    collab.review(store, out, tid, "owner", "APPROVED", ["good"])
    tr = collab.trace(store, tid)
    assert store.task(tid)["state"] == "APPROVED"
    assert [e["to_state"] for e in tr["events"]].count("COMPLETED") == 2
    assert {m["kind"] for m in tr["messages"]} >= {"ai_assignment", "ai_submission"}


def test_registry_lists_every_hq_worker_once():
    assert len(WORKERS) == len(set(WORKERS)) == 7
    assert {d for d, _ in WORKERS.values()} == {"jarvis_ops", "kraken", "nasdaq"}


# ------------------------------------------------------------------------------- JARVIS registry migration gate
STUB = {
    "jarvis/__init__.py": "",
    "jarvis/agents/__init__.py": "",
    "jarvis/governance/__init__.py": "",
    "jarvis/governance/audit.py": (
        "import sqlite3, json\nclass AuditLog:\n    def __init__(self, db):\n        self.db = str(db)\n"
        "        c = sqlite3.connect(self.db); c.execute('CREATE TABLE IF NOT EXISTS audit_log(ev TEXT, d TEXT)');"
        " c.commit(); c.close()\n    def append(self, ev, **kw):\n        c = sqlite3.connect(self.db);"
        " c.execute('INSERT INTO audit_log VALUES(?,?)', (ev, json.dumps(kw, default=str))); c.commit(); c.close()\n"),
    "jarvis/governance/owner_auth.py": "class OwnerAuthenticator:\n    def __init__(self, db, audit):\n        pass\n",
    "jarvis/agents/registry.py": (
        "import sqlite3, json, time\nfrom dataclasses import dataclass\nSTATUSES = ('probation','active','suspended',"
        "'retired')\nRO = frozenset({'memory.read'})\n@dataclass\nclass Spec:\n    name: str\n    status: str\n"
        "    permissions: frozenset\n    created_by: str\n    @property\n    def effective_permissions(self):\n"
        "        return self.permissions if self.status == 'active' else (self.permissions & RO if self.status == "
        "'probation' else frozenset())\nclass AgentRegistry:\n    def __init__(self, db, audit, auth):\n"
        "        self.db, self.audit = str(db), audit\n        c = sqlite3.connect(self.db); c.execute('CREATE TABLE"
        " IF NOT EXISTS agents(name TEXT PRIMARY KEY, role TEXT, description TEXT, permissions_json TEXT, status TEXT,"
        " created_by TEXT, created_at REAL, updated_at REAL)'); c.commit(); c.close()\n"
        "    def get(self, n):\n        c = sqlite3.connect(self.db); r = c.execute('SELECT name,status,"
        "permissions_json,created_by FROM agents WHERE name=?', (n,)).fetchone(); c.close()\n"
        "        if r is None: raise KeyError(n)\n        return Spec(r[0], r[1], frozenset(json.loads(r[2])), r[3])\n"
        "    def create_agent(self, n, role, d, perms=None, *, created_by):\n        c = sqlite3.connect(self.db);"
        " c.execute('INSERT INTO agents VALUES(?,?,?,?,?,?,?,?)', (n, role, d, json.dumps(sorted(perms)), "
        "'probation', created_by, time.time(), time.time())); c.commit(); c.close()\n"
        "        self.audit.append('agent_created', agent=n)\n"
        "    def suspend(self, n, *, actor='system', reason=''):\n        c = sqlite3.connect(self.db);"
        " c.execute('UPDATE agents SET status=? WHERE name=?', ('suspended', n)); c.commit(); c.close()\n"
        "        self.audit.append('agent_status_changed', agent=n)\n"),
}


def test_jarvis_registration_needs_owner_approval_on_live_db(tmp_path):
    src = tmp_path / "jsrc"
    for rel, code in STUB.items():
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text(code)
    live = tmp_path / "jarvis.db"
    sqlite3.connect(live).close()
    tool = HQ_TOOLS / "hq_jarvis_register.py"

    def run(*a):
        return subprocess.run([sys.executable, str(tool), *a, "--jarvis-src", str(src), "--live-db", str(live),
                               "--backup-dir", str(tmp_path / "bk")], capture_output=True, text=True)
    before = sha_file(live)
    p = run("apply", "--db", str(live))
    assert p.returncode != 0 and "REFUSED" in p.stderr + p.stdout and sha_file(live) == before
    # rehearsal on a copy needs no approval
    copy = tmp_path / "copy.db"
    copy.write_bytes(live.read_bytes())
    assert run("apply", "--db", str(copy)).returncode == 0
    assert run("verify", "--db", str(copy)).returncode == 0
    assert run("rollback", "--db", str(copy)).returncode == 0
    assert sqlite3.connect(copy).execute("SELECT COUNT(*) FROM agents").fetchone()[0] == 0
    # live: with an owner approval for exactly these arguments; usable once
    import importlib.util
    spec = importlib.util.spec_from_file_location("reg", tool)
    reg = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(reg)
    hq = HQStore(tmp_path / "hq.db")
    aid = hq.request_approval("protected_database_change", "register HQ agents", reg.approval_args(live), "owner")
    sha = hq.approvals("PENDING")[0]["args_sha"]
    p = run("apply", "--db", str(live), "--hq-db", str(tmp_path / "hq.db"), "--approval", aid)
    assert p.returncode != 0                                    # not yet approved
    hq.decide(aid, "APPROVED", "owner", sha[:12])
    p = run("apply", "--db", str(live), "--hq-db", str(tmp_path / "hq.db"), "--approval", aid)
    assert p.returncode == 0, p.stdout + p.stderr
    backups = sorted((tmp_path / "bk").glob("jarvis_before_hq_*.db"))
    assert backups and all(json.loads(b.with_suffix(".json").read_text())["integrity_check"] == "ok" for b in backups)
    rows = sqlite3.connect(live).execute("SELECT status, created_by FROM agents").fetchall()
    assert len(rows) == 15 and set(rows) == {("suspended", "research-hq")}
    p = run("rollback", "--db", str(live), "--hq-db", str(tmp_path / "hq.db"), "--approval", aid)
    assert p.returncode != 0                                    # the approval was consumed
