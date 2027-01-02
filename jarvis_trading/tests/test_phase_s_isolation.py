"""Phase S preparation: department isolation of the Research HQ workers (no worker is activated by these tests).

Checks, on the real handler and reviewer maps that ``build_worker`` gives each HQ process worker:
* a department worker holds handlers and reviewers for its own department's task types only;
* the commands its handlers run name only its own department's configured paths (plus the HQ work folder, the
  shared read-only JARVIS emergency-stop database and the Python interpreter);
* a worker given a task type it has no handler for fails it instead of running anything;
* a department worker cannot ask another department for work; only the HQ operations department can.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from jarvis_trading.hq import runtime
from jarvis_trading.hq.departments import TASK_TYPES, WORKERS, build_worker
from jarvis_trading.hq.runtime import Timing, Worker
from jarvis_trading.hq.safety import EmergencyStop
from jarvis_trading.hq.store import HQStore, MessageRejected

FAST = Timing(hb_interval=0.1, lease_s=0.6, hb_timeout=0.5, poll=0.02, role_grace_s=1.0)
DEPARTMENT_WORKERS = {n: d for n, (d, _r) in WORKERS.items() if d in ("kraken", "nasdaq")}


def _cfg(root: Path) -> dict:
    """Disjoint folders per department, so any cross-department path in a command is detectable."""
    k, n = root / "K", root / "N"
    return {"state_dir": str(root / "hq_state"), "status_out": str(root / "hq_status" / "hq_status.json"),
            "command_centre_out": str(root / "hq_status" / "page.html"), "jarvis_db": str(root / "jarvis.db"),
            "kraken": {"python": "py-k", "kraken_dir": str(k / "kraken_perps"), "capture_root": str(k / "capture"),
                       "mirror": str(k / "mirror"), "dept_state": str(k / "dept_state"),
                       "status_out": str(k / "status.json"), "study_data": str(k / "study"),
                       "published_s2": str(k / "S2.json"), "max_age_h": 48},
            "nasdaq": {"python": "py-n", "repo": str(n / "repo"), "phase_n_root": str(n / "phase_n"),
                       "published_run": str(n / "jv2_run"), "registration": "60c138a",
                       "status_out": str(n / "status.json"), "export_inbox": str(n / "inbox")}}


def _dept_paths(cfg: dict, dept: str) -> set[str]:
    return {v for k, v in cfg[dept].items() if isinstance(v, str) and ("/" in v or "\\" in v)}


@pytest.fixture
def setup(tmp_path):
    cfg = _cfg(tmp_path)
    Path(cfg["state_dir"]).mkdir(parents=True)
    return cfg, HQStore(tmp_path / "hq.db"), tmp_path


def test_department_workers_hold_only_their_own_department_task_types(setup):
    cfg, store, _ = setup
    for name, dept in DEPARTMENT_WORKERS.items():
        handlers, reviewers, _checks = build_worker(name, cfg, store, 45)
        types = set(handlers) | set(reviewers)
        assert types, f"{name} has no work at all"
        foreign = {t for t in types if TASK_TYPES[t][0] != dept}
        assert not foreign, f"{name} ({dept}) holds other departments' task types: {sorted(foreign)}"


def test_department_worker_commands_name_only_their_own_department_paths(setup, monkeypatch):
    cfg, store, root = setup
    seen = []

    class FakeProc:
        returncode = 0

        def __init__(self, cmd, stdout=None, stderr=None, env=None, cwd=None):
            seen.append({"cmd": [str(c) for c in cmd], "env": env or {}, "cwd": cwd})

        def poll(self):
            return 0

    monkeypatch.setattr(runtime.subprocess, "Popen", FakeProc)
    for name, dept in DEPARTMENT_WORKERS.items():
        other = "nasdaq" if dept == "kraken" else "kraken"
        own, foreign = _dept_paths(cfg, dept), _dept_paths(cfg, other)
        handlers, _r, _c = build_worker(name, cfg, store, 45)
        for ttype, h in handlers.items():
            seen.clear()
            h({"id": f"t-{name}-{ttype}", "type": ttype, "attempts": 0, "payload": {}}, runtime.threading.Event())
            assert seen, f"{name}/{ttype} ran no command"
            # raw strings, not JSON: JSON would escape Windows backslashes and hide every path from the checks
            text = "\n".join([*(a for c in seen for a in c["cmd"]), *(str(v) for c in seen for v in c["env"].values()),
                              *(str(c["cwd"]) for c in seen)])
            leaked = sorted(p for p in foreign if p in text)
            assert not leaked, f"{name}/{ttype} names {other} paths: {leaked}"
            assert any(p in text for p in own), f"{name}/{ttype} names none of its own department's paths"
            for c in seen:
                assert c["cmd"][0] == cfg[dept]["python"], f"{name}/{ttype} runs another interpreter"


def test_worker_fails_a_task_type_it_has_no_handler_for(setup, monkeypatch):
    cfg, store, root = setup
    monkeypatch.setattr(runtime.subprocess, "Popen", lambda *a, **k: pytest.fail("a command was run"))
    handlers, reviewers, _ = build_worker("nasdaq-data", cfg, store, 45)
    est = EmergencyStop(root / "hq_state")
    w = Worker(store, "nasdaq-data", "nasdaq", "nasdaq_data", handlers, reviewers, {"ok": lambda: True},
               root / "hq_state", est, FAST)
    assert w.start()
    tid = store.submit("kraken.collect", "kraken", "nasdaq_data", {}, "foreign-1", reviewer_role="auditor",
                       max_attempts=1)
    store.assign(tid, "nasdaq-data")
    assert w.poll_once()
    t = store.task(tid)
    assert t["state"] == "FAILED" and "has no handler for kraken.collect" in (t["error"] or "")
    w.stop()


def test_cross_department_work_requests_are_refused(setup):
    _cfg_, store, _ = setup
    store.register("nasdaq-research", "nasdaq", "nasdaq_research")
    store.register("nasdaq-backtest", "nasdaq", "nasdaq_backtest")
    store.register("hq-kraken-gateway", "kraken", "kraken_gateway")
    store.register("hq-ops", "jarvis_ops", "ops")
    with pytest.raises(MessageRejected, match="cannot request kraken work"):
        store.request_work("nasdaq-research", None, "kraken.collect", "kraken", "kraken_gateway", {}, "x", "auditor")
    with pytest.raises(MessageRejected, match="cannot request nasdaq work"):
        store.request_work("hq-kraken-gateway", None, "mnq.backtest", "nasdaq", "nasdaq_backtest", {}, "x",
                           "nasdaq_review")
    with pytest.raises(MessageRejected, match="no kraken worker has role nasdaq_backtest"):
        store.request_work("hq-ops", None, "mnq.backtest", "kraken", "nasdaq_backtest", {}, "x", "nasdaq_review")
    assert not store.tasks("1=1")                                       # nothing was created
    own = store.request_work("nasdaq-research", None, "mnq.backtest", "nasdaq", "nasdaq_backtest", {"h": "H15"},
                             "same department", "nasdaq_review")
    ops = store.request_work("hq-ops", None, "kraken.data_integrity", "kraken", "kraken_gateway", {}, "ops",
                             "auditor")
    assert store.task(own)["department"] == "nasdaq" and store.task(ops)["department"] == "kraken"


# ------------------------------------------------------------------------------ pre-activation backup procedure
def _load_backup_tool():
    import importlib.util
    spec = importlib.util.spec_from_file_location("hq_backup", Path(__file__).resolve().parents[1] / "tools" /
                                                  "hq_backup.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def _wal_db(p: Path, rows: int) -> sqlite3.Connection:
    con = sqlite3.connect(p)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE agents(name TEXT PRIMARY KEY, status TEXT)")
    con.executemany("INSERT INTO agents VALUES(?, 'suspended')", [(f"a{i}",) for i in range(rows)])
    con.commit()
    return con                                     # kept open: the owner is still running during the backup


def test_pre_activation_backup_copies_verifies_and_never_overwrites(tmp_path, capsys):
    tool = _load_backup_tool()
    live = _wal_db(tmp_path / "jarvis.db", 23)
    hq = _wal_db(tmp_path / "hq.db", 5)
    before = hashlib.sha256((tmp_path / "jarvis.db").read_bytes()).hexdigest()
    dest, usb = tmp_path / "backup", tmp_path / "usb" / "backup"
    assert tool.main(["--db", str(tmp_path / "jarvis.db"), "--db", str(tmp_path / "hq.db"), "--dest", str(dest),
                      "--usb", str(usb)]) == 0
    rep = json.loads((dest / "BACKUP_MANIFEST.json").read_text())
    assert rep["complete"] and {d["copy"]: d["row_counts"]["agents"] for d in rep["databases"]} == \
        {"jarvis.db": 23, "hq.db": 5}
    assert all(d["integrity_check"] == "ok" for d in rep["databases"])
    for folder in (dest, usb):
        for line in (folder / "SHA256SUMS").read_text().splitlines():
            h, name = line.split("  ")
            assert hashlib.sha256((folder / name).read_bytes()).hexdigest() == h
    copy = sqlite3.connect(dest / "jarvis.db")
    assert copy.execute("SELECT COUNT(*) FROM agents WHERE status='suspended'").fetchone()[0] == 23
    copy.close()
    assert hashlib.sha256((tmp_path / "jarvis.db").read_bytes()).hexdigest() == before     # source not written
    assert tool.main(["--db", str(tmp_path / "hq.db"), "--dest", str(dest)]) == 1           # never overwrites
    assert "refused" in capsys.readouterr().out
    live.close()
    hq.close()


def test_pre_activation_backup_fails_on_a_corrupt_database(tmp_path):
    tool = _load_backup_tool()
    bad = tmp_path / "broken.db"
    bad.write_bytes(b"SQLite format 3\x00" + b"\x00" * 200)
    assert tool.main(["--db", str(bad), "--dest", str(tmp_path / "b")]) == 1
    assert not (tmp_path / "b" / "BACKUP_MANIFEST.json").exists()           # no manifest claims a complete backup


def test_pre_activation_backup_handles_an_fts_index_whose_rows_cannot_be_counted(tmp_path):
    """JARVIS's jarvis.db has memories_fts (FTS5, external content 'memories') declaring a column the content table
    does not have, so COUNT(*) on it raises. The backup must still copy, check integrity and complete."""
    tool = _load_backup_tool()
    con = sqlite3.connect(tmp_path / "jarvis.db")
    con.execute("CREATE TABLE memories(content TEXT, category TEXT)")
    con.execute("INSERT INTO memories VALUES('m', 'c')")
    con.execute("CREATE VIRTUAL TABLE memories_fts USING fts5(content, tags, category, content='memories', "
                "content_rowid='rowid')")
    con.commit()
    with pytest.raises(sqlite3.OperationalError):
        con.execute("SELECT COUNT(*) FROM memories_fts").fetchone()
    con.close()
    assert tool.main(["--db", str(tmp_path / "jarvis.db"), "--dest", str(tmp_path / "b")]) == 0
    rep = json.loads((tmp_path / "b" / "BACKUP_MANIFEST.json").read_text())
    counts = rep["databases"][0]["row_counts"]
    assert rep["complete"] and counts["memories"] == 1 and counts["memories_fts"] == "virtual table: not counted"
