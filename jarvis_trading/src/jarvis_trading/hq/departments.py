"""Department wiring for the Research HQ: task types, workers, handlers, independent reviewers, health checks, the
Kraken registry mirror and the bounded daily research cycle.

Workers (HQ processes):

==================  ===========  ================  ===========================================================
name                department   role              work
==================  ===========  ================  ===========================================================
hq-ops              jarvis_ops   ops               worker health, storing approved outputs, daily summary
hq-auditor          jarvis_ops   auditor           independent review of Kraken and ops tasks
hq-kraken-gateway   kraken       kraken_gateway    runs the Kraken department's own tools (capture, daily job,
                                                   S2 reproduction) and checks captured data; the 7 Kraken
                                                   workers run inside that job and are mirrored from its ledger
nasdaq-data         nasdaq       nasdaq_data       MNQ data validation, owner-export check
nasdaq-research     nasdaq       nasdaq_research   regime and ICT/SMC context (advisory)
nasdaq-backtest     nasdaq       nasdaq_backtest   frozen H15-H19 backtest and exact reproduction
nasdaq-review       nasdaq       nasdaq_review     independent review of MNQ tasks (separate-process reviewer)
==================  ===========  ================  ===========================================================

The Kraken department's seven workers are NOT duplicated: they appear in the registry as ``kind='mirror'`` rows read
from the Kraken ledger (read-only) after each Kraken job. ChatGPT and Claude appear as ``kind='external'`` rows.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from ..contract import problems as contract_problems
from .runtime import Outcome, command_handler, file_sha
from .store import LIVE, HQStore

ADAPTERS = Path(__file__).resolve().parents[3] / "tools" / "adapters"

WORKERS = {
    "hq-ops": ("jarvis_ops", "ops"), "hq-auditor": ("jarvis_ops", "auditor"),
    "hq-kraken-gateway": ("kraken", "kraken_gateway"),
    "nasdaq-data": ("nasdaq", "nasdaq_data"), "nasdaq-research": ("nasdaq", "nasdaq_research"),
    "nasdaq-backtest": ("nasdaq", "nasdaq_backtest"), "nasdaq-review": ("nasdaq", "nasdaq_review"),
}
# type: (department, role, reviewer_role, priority, max_runtime_s, max_attempts)
TASK_TYPES = {
    "ops.worker_health": ("jarvis_ops", "ops", "auditor", 95, 120, 2),
    "kraken.data_integrity": ("kraken", "kraken_gateway", "auditor", 85, 600, 2),
    "kraken.collect": ("kraken", "kraken_gateway", "auditor", 80, 900, 3),
    "kraken.daily": ("kraken", "kraken_gateway", "auditor", 70, 1800, 2),
    "kraken.research_repro": ("kraken", "kraken_gateway", "auditor", 60, 1800, 2),
    "mnq.collect": ("nasdaq", "nasdaq_data", "nasdaq_review", 80, 300, 2),
    "mnq.validate_data": ("nasdaq", "nasdaq_data", "nasdaq_review", 85, 900, 2),
    "mnq.context": ("nasdaq", "nasdaq_research", "nasdaq_review", 60, 1800, 2),
    "mnq.backtest": ("nasdaq", "nasdaq_backtest", "nasdaq_review", 60, 3600, 2),
    "mnq.status": ("nasdaq", "nasdaq_data", "nasdaq_review", 50, 300, 2),
    "ops.store_outputs": ("jarvis_ops", "ops", "auditor", 40, 600, 2),
    "ops.daily_summary": ("jarvis_ops", "ops", "auditor", 30, 300, 2),
}
RESEARCH = ["kraken.data_integrity", "kraken.collect", "kraken.daily", "kraken.research_repro", "mnq.collect",
            "mnq.validate_data", "mnq.context", "mnq.backtest", "mnq.status"]
KRAKEN_HEALTH = {"ONLINE_IDLE": "IDLE", "ONLINE_BUSY": "BUSY", "OFFLINE": "OFFLINE", "NEVER_RAN": "OFFLINE",
                 "UNHEALTHY": "ERROR", "CRASHED": "ERROR", "IDLE_RECENT": "OFFLINE", "BUSY": "OFFLINE",
                 "STALE": "OFFLINE"}


PATH_KEYS = {None: ("state_dir", "status_out", "command_centre_out", "jarvis_db"),
             "kraken": ("kraken_dir", "capture_root", "mirror", "dept_state", "status_out", "study_data", "published_s2"),
             "nasdaq": ("repo", "phase_n_root", "published_run", "status_out", "export_inbox")}


def load_config(path: Path) -> dict:
    """Read the HQ config; relative paths are resolved against the config file's folder (tools run in task folders,
    so a relative path would silently point somewhere else)."""
    path = Path(path).resolve()
    cfg = json.loads(path.read_text(encoding="utf-8"))
    for sect, keys in PATH_KEYS.items():
        d = cfg if sect is None else cfg.get(sect) or {}
        for k in keys:
            if d.get(k):
                d[k] = str((path.parent / d[k]).resolve())
    for k, v in list((cfg.get("scheduled_status") or {}).items()):
        cfg["scheduled_status"][k] = str((path.parent / v).resolve())
    return cfg


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _p(v) -> Path | None:
    return Path(v) if v else None


def _iso_to_ts(v):
    """An ISO-8601 time or an epoch number (the Kraken ledger stores event times as REAL epoch seconds)."""
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(v)
    except ValueError:
        return datetime.fromisoformat(str(v).replace("Z", "+00:00")).timestamp()


# ------------------------------------------------------------------------------------------------ Kraken mirror
def mirror_kraken(store: HQStore, status_doc: dict, ledger: Path | None) -> int:
    """Register the Kraken department's workers from its own status document (and, read-only, its ledger for the
    last successful task). No Kraken worker is created or started here."""
    last = {}
    if ledger and Path(ledger).exists():
        con = sqlite3.connect(f"file:{Path(ledger).as_posix()}?mode=ro", uri=True, timeout=10)
        try:
            for actor, tid, at, d in con.execute("SELECT actor, task_id, at, detail_json FROM events WHERE kind='state'"
                                                 " ORDER BY seq"):
                if json.loads(d).get("to") == "COMPLETED":
                    last[actor] = (tid, at)
        finally:
            con.close()
    n = 0
    for w in status_doc.get("workers") or []:
        h = w.get("health")
        st = KRAKEN_HEALTH.get(h, "OFFLINE")
        note = (f"Kraken ledger: health {h}; completed {w.get('completed', 0)}, reviews {w.get('reviews', 0)}, "
                f"failed {w.get('failed', 0)}; non-resident (runs only inside a Kraken department job)")
        store.register(w["name"], "kraken", w.get("role") or "kraken_worker", kind="mirror", source="kraken_ledger",
                       status=st, note=note)
        lt = last.get(w["name"])
        store.set_worker(w["name"], last_heartbeat=_iso_to_ts(w.get("last_heartbeat_utc")),
                         started=_iso_to_ts(w.get("last_started_utc")), stopped=_iso_to_ts(w.get("last_stopped_utc")),
                         run_id=w.get("run_id"), last_error=w.get("last_error"),
                         health_json=json.dumps({"checks": w.get("health_checks"),
                                                 "passed": w.get("health_checks_passed"),
                                                 "checked_at": w.get("last_health_check_utc")}),
                         last_success_task=lt[0] if lt else None, last_success_at=_iso_to_ts(lt[1]) if lt else None,
                         recovery_status="crashed; detected and recovered on the next job" if h == "CRASHED" else None)
        n += 1
    return n


# --------------------------------------------------------------------------------------------- health checks
def _py_ok(python: str, code: str, env=None, cwd=None) -> tuple[bool, str]:
    if not python or not Path(python).exists():
        return False, f"interpreter not found: {python}"
    p = subprocess.run([python, "-c", code], capture_output=True, text=True, timeout=120, env={**os.environ,
                                                                                            **(env or {})}, cwd=cwd)
    return p.returncode == 0, (p.stdout + p.stderr).strip()[-200:] or "ok"


def health_checks(name: str, cfg: dict, store: HQStore) -> dict:
    st = Path(cfg["state_dir"])
    k, n = cfg.get("kraken") or {}, cfg.get("nasdaq") or {}

    def writable():
        f = st / f".write_check_{name}"
        f.write_text("ok")
        f.unlink()
        return True
    checks = {"state_dir_writable": writable}
    if name == "hq-auditor":
        checks["store_append_only"] = lambda: (store.integrity()["ok"], store.integrity())
    if name == "hq-kraken-gateway":
        checks["kraken_python"] = lambda: _py_ok(k.get("python"), "import sqlite3, json; print('ok')")
        checks["kraken_tools_present"] = lambda: all((Path(k["kraken_dir"]) / "tools" / t).exists() for t in (
            "daily_capture.py", "dept_daily.py", "research_repro.py"))
        checks["capture_readable"] = lambda: (Path(k["capture_root"]) / "data").is_dir()
        checks["adapter_present"] = lambda: (ADAPTERS / "kraken_adapter.py").exists()
    if name.startswith("nasdaq-"):
        env = {"PYTHONPATH": str(Path(n["repo"]) / "src")}
        checks["nasdaq_python_imports"] = lambda: _py_ok(n.get("python"), n.get(
            "health_import", "import pandas, nasdaq_trader; print('ok')"), env)
        checks["stage_tool_present"] = lambda: (Path(n["repo"]) / "tools" / "mnq_stage.py").exists()
        if name in ("nasdaq-data", "nasdaq-research", "nasdaq-backtest"):
            checks["phase_n_root_readable"] = lambda: Path(n.get("phase_n_root") or "/nonexistent").is_dir()
        if name in ("nasdaq-backtest", "nasdaq-review"):
            checks["published_run_present"] = lambda: (Path(n["published_run"]) / "jv2_results.json").exists()
    return checks


# ------------------------------------------------------------------------------------------------------ handlers
def _work(cfg) -> Path:
    return Path(cfg["state_dir"]) / "work"


def kraken_handlers(cfg: dict, store: HQStore) -> dict:
    k = cfg["kraken"]
    base = [k["python"], "-I", str(ADAPTERS / "kraken_adapter.py")]
    mirror = ["--mirror", k["mirror"]] if k.get("mirror") else []

    def integ(task, out):
        return base + ["integrity", "--capture", k["capture_root"], "--max-age-h",
                       str(task["payload"].get("max_age_h", 48)), "--out", str(out)] + mirror

    def coll(task, out):
        return base + ["collect", "--kraken", k["kraken_dir"], "--capture", k["capture_root"], "--out", str(out)] + mirror

    def daily(task, out):
        c = base + ["daily", "--kraken", k["kraken_dir"], "--capture", k["capture_root"], "--state", k["dept_state"],
                    "--status-out", k["status_out"], "--out", str(out)] + mirror
        return c + (["--jarvis-db", cfg["jarvis_db"]] if cfg.get("jarvis_db") else [])

    def repro(task, out):
        return base + ["repro", "--kraken", k["kraken_dir"], "--capture", k["capture_root"], "--data",
                       k["study_data"], "--published", k["published_s2"], "--out", str(out)]

    daily_h = command_handler(daily, _work(cfg))

    def daily_and_mirror(task, cancel):
        o = daily_h(task, cancel)
        sp = Path(k["status_out"])
        if sp.exists():
            mirror_kraken(store, json.loads(sp.read_text(encoding="utf-8")), Path(k["dept_state"]) / "ledger.sqlite")
        return o
    return {"kraken.data_integrity": command_handler(integ, _work(cfg)),
            "kraken.collect": command_handler(coll, _work(cfg)),
            "kraken.daily": daily_and_mirror,
            "kraken.research_repro": command_handler(repro, _work(cfg))}


def nasdaq_handlers(cfg: dict) -> dict:
    n = cfg["nasdaq"]
    tool = str(Path(n["repo"]) / "tools" / "mnq_stage.py")
    env = {"PHASE_N_ROOT": n.get("phase_n_root") or "", "PYTHONIOENCODING": "utf-8",
           "PYTHONPATH": str(Path(n["repo"]) / "src")}

    def cmd(stage, extra=()):
        return lambda task, out: [n["python"], tool, stage, "--out", str(out), *extra]
    known = Path(cfg["state_dir"]) / "mnq_known_exports.json"
    return {"mnq.collect": command_handler(cmd("collect", ["--inbox", n.get("export_inbox") or "",
                                                           "--known", str(known)]), _work(cfg), env),
            "mnq.validate_data": command_handler(cmd("validate"), _work(cfg), env),
            "mnq.context": command_handler(cmd("context"), _work(cfg), env),
            "mnq.backtest": command_handler(cmd("backtest", ["--published-run", n["published_run"]]), _work(cfg), env),
            "mnq.status": command_handler(lambda task, out: [
                n["python"], str(Path(n["repo"]) / "tools" / "mnq_status.py"), "--root", n.get("phase_n_root") or "",
                "--jv2-run", n["published_run"], "--out", n["status_out"]], _work(cfg), env, parse=_status_parse(n))}


def _status_parse(n):
    def parse(task, out, rc):
        sp = Path(n["status_out"])
        if rc != 0 or not sp.exists():
            return Outcome("FAILED", f"mnq_status.py exit {rc}")
        return Outcome("OK", None, {"status_file": str(sp), "status_sha256": file_sha(sp)}, str(sp), file_sha(sp))
    return parse


# ------------------------------------------------------------------------------------------------------ reviewers
def _load_result(task) -> tuple[dict | None, list[str]]:
    ref, why = task.get("output_ref"), []
    if not ref or not Path(ref).exists():
        return None, ["output file is missing"]
    if file_sha(Path(ref)) != task.get("output_sha"):
        return None, ["output file changed after the task finished (SHA-256 mismatch)"]
    try:
        doc = json.loads(Path(ref).read_text(encoding="utf-8"))
    except ValueError:
        return None, ["output is not valid JSON"]
    return doc.get("result") or {}, why


def _verdict(checks: dict) -> Outcome:
    bad = [k for k, v in checks.items() if not v]
    return Outcome("REJECTED" if bad else "APPROVED",
                   reasons=[f"failed: {b}" for b in bad] or [f"passed {len(checks)} checks: " + ", ".join(checks)])


def auditor_reviewers(cfg: dict, store: HQStore) -> dict:
    def integ(task, cancel):
        r, why = _load_result(task)
        if r is None:
            return Outcome("REJECTED", reasons=why)
        return _verdict({"no_bad_parts": r.get("bad_parts") == 0, "no_integrity_problems": not r.get("problems"),
                         "has_completed_days": (r.get("days") or 0) > 0})

    def coll(task, cancel):
        r, why = _load_result(task)
        if r is None:
            return Outcome("REJECTED", reasons=why)
        return _verdict({"exit_code_0": r.get("exit_code") == 0, "no_failed_requests": r.get("failures") == 0})

    def daily(task, cancel):
        r, why = _load_result(task)
        if r is None:
            return Outcome("REJECTED", reasons=why)
        sp = Path(r.get("status_file") or "/nonexistent")
        doc = json.loads(sp.read_text(encoding="utf-8")) if sp.exists() else {}
        return _verdict({"status_file_present": sp.exists(),
                         "status_contract_valid": bool(doc) and contract_problems(doc) == [],
                         "simulation_only": (doc.get("engine") or {}).get("simulation_only") is True,
                         "last_job_exit_0": (doc.get("last_job") or {}).get("exit_code") == 0,
                         "no_failed_kraken_tasks": ((doc.get("tasks") or {}).get("counts") or {}).get("FAILED", 0) == 0,
                         "no_worker_online_after_job": not any(w.get("online") for w in doc.get("workers") or [])})

    def repro(task, cancel):
        r, why = _load_result(task)
        if r is None:
            return Outcome("REJECTED", reasons=why)
        cf = Path(r.get("comparison_file") or "/nonexistent")
        out = _verdict({"reproduced": r.get("reproduced") is True, "zero_mismatches": r.get("mismatches") == 0,
                        "audit_passed": r.get("audit_passed") is True,
                        "comparison_unchanged": cf.exists() and file_sha(cf) == r.get("comparison_sha256")})
        if out.status == "APPROVED" and r.get("eligible_for_paper"):
            aid = store.request_approval("strategy_promotion", "S2 reproduction lists candidates eligible for paper",
                                         {"task": task["id"], "eligible": r["eligible_for_paper"]}, "hq-auditor")
            out.reasons.append(f"candidates need owner approval {aid}; nothing is promoted automatically")
        return out

    def health(task, cancel):
        r, why = _load_result(task)
        if r is None:
            return Outcome("REJECTED", reasons=why)
        names = {w["name"] for w in store.workers() if w["kind"] == "process" and (w["started"] or 0) <=
                 (task.get("finished_at") or store.clock())}     # workers that had started when the report was made
        return _verdict({"every_process_worker_listed": set(r.get("workers", {})) >= names - {"hq-supervisor"},
                         "counts_consistent": r.get("healthy", 0) + r.get("unhealthy", 0) == len(r.get("workers", {}))})

    def stored(task, cancel):
        r, why = _load_result(task)
        if r is None:
            return Outcome("REJECTED", reasons=why)
        d = Path(r.get("archive") or "/nonexistent")
        bad = []
        if (d / "SHA256SUMS").exists():
            for line in (d / "SHA256SUMS").read_text().splitlines():
                h, rel = line.split("  ", 1)
                if not (d / rel).exists() or file_sha(d / rel) != h:
                    bad.append(rel)
        return _verdict({"archive_present": d.is_dir(), "sums_present": (d / "SHA256SUMS").exists(),
                         "every_file_verified": not bad, "count_matches": r.get("files") == len(
                             (d / "SHA256SUMS").read_text().splitlines()) if (d / "SHA256SUMS").exists() else False})

    def summary(task, cancel):
        r, why = _load_result(task)
        if r is None:
            return Outcome("REJECTED", reasons=why)
        states = {t["type"]: t["state"] for t in store.tasks("cycle_id=?", (task["cycle_id"],))}
        listed = {k: v["state"] for k, v in (r.get("tasks") or {}).items()}
        same = all(states.get(k) == v for k, v in listed.items() if k != "ops.daily_summary")
        return _verdict({"summary_matches_store": same, "lists_every_task": set(listed) >= set(states) -
                         {"ops.daily_summary"}})
    return {"kraken.data_integrity": integ, "kraken.collect": coll, "kraken.daily": daily,
            "kraken.research_repro": repro, "ops.worker_health": health, "ops.store_outputs": stored,
            "ops.daily_summary": summary}


def nasdaq_reviewers(cfg: dict) -> dict:
    n = cfg["nasdaq"]
    tool = str(Path(n["repo"]) / "tools" / "mnq_stage.py")

    def validate(task, cancel):
        r, why = _load_result(task)
        if r is None:
            return Outcome("REJECTED", reasons=why)
        checks = {f"{s}.{c}": v for s, d in r.items() for c, v in (d.get("checks") or {}).items()}
        return _verdict({**checks, "two_samples": len(r) == 2})

    def context(task, cancel):
        r, why = _load_result(task)
        if r is None:
            return Outcome("REJECTED", reasons=why)
        return _verdict({"advisory_only": r.get("advisory_only") is True, "has_regime": bool(r.get("regime")),
                         "has_structure": bool(r.get("structure_ict"))})

    def collect(task, cancel):
        r, why = _load_result(task)
        if r is None:
            return Outcome("REJECTED", reasons=why)
        return _verdict({"new_files_listed": isinstance(r.get("new_files"), list)})

    def backtest(task, cancel):
        r, why = _load_result(task)
        if r is None:
            return Outcome("REJECTED", reasons=why)
        if (r.get("reproduce") or {}).get("mismatch_count") != 0:
            return Outcome("REJECTED", reasons=["reproduction has mismatches"])
        out = Path(task["output_ref"]).parent / "review"
        out.mkdir(exist_ok=True)
        p = subprocess.run([n["python"], tool, "review", "--out", str(out), "--run", r["run_dir"], "--registration",
                            n["registration"]], capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env={**os.environ, "PYTHONPATH": str(Path(n["repo"]) / "src"), "PYTHONIOENCODING": "utf-8"})
        doc = json.loads((out / "result.json").read_text(encoding="utf-8")) if (out / "result.json").exists() else {}
        checks = (doc.get("result") or {}).get("checks") or {}
        if p.returncode == 0:
            return Outcome("APPROVED", reasons=["independent review (separate process) accepted the run: "
                                                + ", ".join(k for k, v in checks.items() if v)])
        return Outcome("REJECTED", reasons=[f"independent review exit {p.returncode}: {doc.get('reason')}"] +
                       [f"failed: {k}" for k, v in checks.items() if not v])
    def status(task, cancel):
        sp = Path(task.get("output_ref") or "/nonexistent")
        if not sp.exists() or file_sha(sp) != task.get("output_sha"):
            return Outcome("REJECTED", reasons=["status file missing or changed after the task finished"])
        doc = json.loads(sp.read_text(encoding="utf-8"))
        return _verdict({"status_contract_valid": contract_problems(doc) == [],
                         "simulation_only": (doc.get("engine") or {}).get("simulation_only") is True,
                         "live_trading_prohibited": (doc.get("readiness") or {}).get("live_trading") == "PROHIBITED"})
    return {"mnq.validate_data": validate, "mnq.context": context, "mnq.collect": collect, "mnq.backtest": backtest,
            "mnq.status": status}


# ----------------------------------------------------------------------------------------------- ops handlers
def ops_handlers(cfg: dict, store: HQStore, hb_timeout: float) -> dict:
    arch_root = Path(cfg["state_dir"]) / "archive"

    def _write(task, name, doc) -> Outcome:
        out = _work(cfg) / task["id"] / f"attempt{task['attempts'] + 1}"
        out.mkdir(parents=True, exist_ok=True)
        f = out / "result.json"
        f.write_text(json.dumps({"status": "OK", "reason": None, "result": doc}, indent=1, default=str),
                     encoding="utf-8")
        return Outcome("OK", None, doc, str(f), file_sha(f))

    def health(task, cancel):
        now = store.clock()
        ws = {}
        for w in store.workers():
            if w["kind"] != "process" or w["name"] == "hq-supervisor":
                continue
            h = json.loads(w["health_json"]) if w["health_json"] else {}
            ok = w["status"] in LIVE and (w["last_heartbeat"] or 0) >= now - hb_timeout and h.get("passed") is True
            ws[w["name"]] = {"status": w["status"], "health_checks_passed": h.get("passed"), "healthy": ok,
                             "failed_checks": [k for k, v in (h.get("checks") or {}).items() if not v.get("ok")]}
        return _write(task, "health", {"workers": ws, "healthy": sum(v["healthy"] for v in ws.values()),
                                       "unhealthy": sum(not v["healthy"] for v in ws.values())})

    def store_outputs(task, cancel):
        cid = task["cycle_id"]
        safe = cid.replace(":", "_")               # ':' is not allowed in Windows file names
        d = arch_root / safe
        k = 1
        while d.exists():                          # never overwrite an earlier archive (e.g. after a restart)
            d = arch_root / f"{safe}_{k}"
            k += 1
        d.mkdir(parents=True)
        sums, n = [], 0
        for t in store.tasks("cycle_id=? AND state='APPROVED' AND output_ref IS NOT NULL", (cid,)):
            src = Path(t["output_ref"])
            if not src.exists():
                continue
            files = [(src, f"{t['type']}/{'result.json' if src.name == 'result.json' else src.name}")]
            r = t["result"] or {}
            for key in ("status_file", "comparison_file"):
                if r.get(key) and Path(r[key]).exists() and Path(r[key]) != src:
                    files.append((Path(r[key]), f"{t['type']}/{Path(r[key]).name}"))
            if r.get("run_dir"):
                for nm in ("jv2_results.json", "independent_review.json"):
                    if (Path(r["run_dir"]) / nm).exists():
                        files.append((Path(r["run_dir"]) / nm, f"{t['type']}/{nm}"))
            for s, rel in files:
                (d / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(s, d / rel)
                sums.append(f"{file_sha(d / rel)}  {rel}")
                n += 1
        (d / "SHA256SUMS").write_text("\n".join(sums) + ("\n" if sums else ""))
        return _write(task, "store", {"archive": str(d), "files": n,
                                      "sums_sha256": file_sha(d / "SHA256SUMS")})

    def summary(task, cancel):
        cid = task["cycle_id"]
        rows = {}
        for t in store.tasks("cycle_id=?", (cid,)):
            rows[t["type"]] = {"state": t["state"], "attempts": t["attempts"], "owner": t["owner"],
                               "reviewer": t["reviewer"], "error": t["error"],
                               "review": (t["review"] or {}).get("reasons"),
                               "seconds": round((t["finished_at"] or store.clock()) - (t["started_at"] or t["created"]),
                                                1)}
        rows["ops.daily_summary"]["state"] = "RUNNING (this task)"
        doc = {"cycle": cid, "written_utc": now_iso(), "tasks": rows,
               "blocked_or_failed": {k: v["error"] for k, v in rows.items() if v["state"] in
                                     ("BLOCKED", "FAILED", "REJECTED", "CANCELLED")},
               "pending_approvals": [{k: a[k] for k in ("id", "action", "summary")} for a in store.approvals("PENDING")],
               "statement": "Research and paper simulation only. No live orders. No strategy was promoted."}
        arch_root.mkdir(parents=True, exist_ok=True)
        md = [f"# JARVIS Research HQ daily summary {cid}", "", f"Written {doc['written_utc']}", "",
              "| Task | State | Attempts | Worker | Reviewer | Note |", "|---|---|---|---|---|---|"]
        for k2, v in rows.items():
            note = v["error"] or "; ".join(v["review"] or []) or ""
            md.append(f"| {k2} | {v['state']} | {v['attempts']} | {v['owner'] or ''} | {v['reviewer'] or ''} | "
                      f"{str(note)[:160]} |")
        md += ["", doc["statement"], ""]
        (arch_root / f"summary_{cid.replace(':', '_')}.md").write_text("\n".join(md), encoding="utf-8")
        return _write(task, "summary", doc)
    return {"ops.worker_health": health, "ops.store_outputs": store_outputs, "ops.daily_summary": summary}


def build_worker(name: str, cfg: dict, store: HQStore, hb_timeout: float):
    """(handlers, reviewers, health checks) for one HQ worker."""
    dept, role = WORKERS[name]
    if role == "ops":
        h, r = ops_handlers(cfg, store, hb_timeout), {}
    elif role == "auditor":
        h, r = {}, auditor_reviewers(cfg, store)
    elif role == "kraken_gateway":
        h, r = kraken_handlers(cfg, store), {}
    elif role == "nasdaq_review":
        h, r = {}, nasdaq_reviewers(cfg)
    else:
        allh = nasdaq_handlers(cfg)
        h = {t: f for t, f in allh.items() if TASK_TYPES[t][1] == role}
        r = {}
    return h, r, health_checks(name, cfg, store)


# ------------------------------------------------------------------------------------------------- daily cycle
def submit_daily(store: HQStore, day: str, cfg: dict) -> dict:
    """Submit the bounded daily research cycle for ``day`` (idempotent: a restart returns the same tasks)."""
    cid = f"daily:{day}"
    ids = {}

    def sub(t, deps=(), after=(), **payload):
        dept, role, rev, prio, rt, att = TASK_TYPES[t]
        payload = {"day": day, **payload}
        if after:
            payload["_after"] = [ids[a] for a in after]
        ids[t] = store.submit(t, dept, role, payload, f"hq:v1:{day}:{t}", reviewer_role=rev, priority=prio,
                              depends=[ids[d] for d in deps], max_runtime_s=rt, max_attempts=att, cycle_id=cid,
                              inputs={"day": day, "provenance": PROVENANCE.get(t)})
    sub("ops.worker_health")
    sub("kraken.data_integrity", ["ops.worker_health"], max_age_h=(cfg.get("kraken") or {}).get("max_age_h", 48))
    sub("kraken.collect", ["kraken.data_integrity"])
    sub("kraken.daily", ["kraken.collect"])
    sub("kraken.research_repro", ["kraken.data_integrity"])
    sub("mnq.collect", ["ops.worker_health"])
    sub("mnq.validate_data", ["ops.worker_health"])
    sub("mnq.context", ["mnq.validate_data"])
    sub("mnq.backtest", ["mnq.validate_data"])
    sub("mnq.status", [], ["mnq.backtest", "mnq.context"])
    sub("ops.store_outputs", ["ops.worker_health"], RESEARCH)
    sub("ops.daily_summary", [], ["ops.worker_health", *RESEARCH, "ops.store_outputs"])   # after every other task
    if store.cycle(cid) is None:
        store.set_cycle(cid, started=store.clock(), status="RUNNING")
    return ids


PROVENANCE = {
    "kraken.data_integrity": "Kraken public capture folder: every part re-hashed against its manifest and DONE.json",
    "kraken.collect": "Kraken public REST endpoints (GET only, no keys) via the department's daily_capture.py",
    "kraken.daily": "captured public data; department validate_data, funding monitor, benchmark paper books",
    "kraken.research_repro": "frozen S2 rules on the S2 study snapshot; compared with the published S2 report",
    "mnq.collect": "owner export folder only (no free MNQ feed); nothing downloaded",
    "mnq.validate_data": "exact-contract MNQ exports via the holdout quarantine guard (locked holdout never loaded)",
    "mnq.context": "causal prior-day regime labels and ICT/SMC setup intelligence (advisory only)",
    "mnq.backtest": "frozen H15-H19 via tools/jv2_mnq_runs.py; compared with the published JV2 run",
    "mnq.status": "tools/mnq_status.py over the MNQ exports, the published JV2 run and the research registry",
    "ops.worker_health": "HQ worker registry: health-check results and heartbeats",
    "ops.store_outputs": "outputs of this cycle's APPROVED tasks, copied with a SHA-256 manifest",
    "ops.daily_summary": "the HQ task store for this cycle",
}
