"""JARVIS Research HQ: bounded daily research cycle (research and paper simulation only).

Usage: python hq_daily.py --config <hq_config.json> [--day YYYY-MM-DD] [--deadline-min 60]

1. takes the supervisor lock (a second supervisor is refused and writes nothing);
2. registers the external AI agents (manual relay) and submits the day's task graph (idempotent: a restart the same
   day continues the same tasks);
3. starts the seven HQ workers as separate processes; each runs its health checks first;
4. supervises until every task of the cycle has settled (APPROVED, REJECTED, FAILED, BLOCKED or CANCELLED), restarting
   a worker process that died (at most twice each). Tasks still open at the deadline are CANCELLED with that reason;
5. stops the workers (OFFLINE) BEFORE writing the status, so nothing is shown online that is not running;
6. writes hq_status.json (with last_job) and the Command Centre page, even when the cycle failed.

Exit codes: 0 every task approved; 4 completed with blocked, rejected or failed tasks (see the summary);
1 the cycle itself failed (for example its summary was not produced); 2 another supervisor is running.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))
from jarvis_trading.hq import collab  # noqa: E402
from jarvis_trading.hq.departments import WORKERS, load_config, mirror_kraken, submit_daily  # noqa: E402
from jarvis_trading.hq.proclock import LockBusy  # noqa: E402
from jarvis_trading.hq.runtime import SETTLED, Supervisor, Timing  # noqa: E402
from jarvis_trading.hq.status import build as build_status  # noqa: E402
from jarvis_trading.hq.store import HQStore  # noqa: E402

sys.path.insert(0, str(HERE))
from hq_worker import estop_from  # noqa: E402

MAX_RESTARTS = 2


def write_json(path: Path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, indent=1, default=str), encoding="utf-8")
    os.replace(tmp, path)


def publish_status(store: HQStore, estop, hb_timeout: float, cfg: dict, last_job: dict | None):
    """Write hq_status.json and the Command Centre page from the store as it is now. Returns (doc, page path)."""
    doc = build_status(store, estop, hb_timeout, cfg)
    doc["last_job"] = last_job
    write_json(Path(cfg["status_out"]), doc)
    page = cfg.get("command_centre_out")
    if page:
        from jarvis_trading.dashboard import render_hq
        docs = {}
        for k in ("kraken", "nasdaq"):
            p = (cfg.get(k) or {}).get("status_out")
            if p and Path(p).exists():
                docs[k] = json.loads(Path(p).read_text(encoding="utf-8"))
        Path(page).parent.mkdir(parents=True, exist_ok=True)
        Path(page).write_text(render_hq(doc, docs), encoding="utf-8")
    return doc, page


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True, type=Path)
    ap.add_argument("--day", default=None)
    ap.add_argument("--deadline-min", type=float, default=60.0)
    ap.add_argument("--workers", nargs="*", default=None, help="subset of workers to start (tests and drills)")
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    state = Path(cfg["state_dir"])
    state.mkdir(parents=True, exist_ok=True)
    timing = Timing(**cfg.get("timing", {}))
    day = a.day or datetime.now(timezone.utc).date().isoformat()
    run_id = str(uuid.uuid4())
    log = open(state / "hq_daily.log", "a", encoding="utf-8")

    def say(m):
        line = f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} [{run_id[:8]}] {m}"
        print(line, flush=True)
        log.write(line + "\n")
        log.flush()

    store = HQStore(state / "hq.db")
    estop = estop_from(cfg)
    sup = Supervisor(store, state, estop, timing)
    try:
        sup.start()
    except LockBusy as e:
        say(f"REFUSED: {e}")
        return 2
    rc, error, cid, procs = 1, None, f"daily:{day}", {}
    stop_file = state / "locks" / f"stop_{run_id}"
    try:
        collab.register_agents(store)
        ks = (cfg.get("kraken") or {}).get("status_out")
        if ks and Path(ks).exists():
            mirror_kraken(store, json.loads(Path(ks).read_text(encoding="utf-8")),
                          Path(cfg["kraken"]["dept_state"]) / "ledger.sqlite")
        ids = submit_daily(store, day, cfg)
        say(f"cycle {cid}: {len(ids)} tasks; emergency stop engaged={estop.is_engaged()}")
        deadline = time.time() + a.deadline_min * 60
        names = a.workers if a.workers is not None else list(WORKERS)
        restarts = {n: 0 for n in names}

        def spawn(n):
            return subprocess.Popen([sys.executable, str(HERE / "hq_worker.py"), "--config", str(a.config), "--name",
                                     n, "--until", str(deadline + 30), "--stop-file", str(stop_file)],
                                    stdout=open(state / f"worker_{n}.log", "a"), stderr=subprocess.STDOUT)
        t_spawn = store.clock()
        for n in names:
            procs[n] = spawn(n)
        # wait until every worker has run its start-up health checks (or exited), so the first health report is
        # complete; bounded by the role grace period
        while store.clock() - t_spawn < timing.role_grace_s:
            up = [n for n in names if ((store.worker(n) or {}).get("started") or 0) >= t_spawn - 1
                  or procs[n].poll() is not None]
            if len(up) == len(names):
                break
            time.sleep(timing.poll)
        say(f"workers started: {len(up)}/{len(names)} in {store.clock() - t_spawn:.1f} s")
        while True:
            acts = sup.tick()
            for x in acts:
                say(f"supervisor: {x}")
            for n, p in list(procs.items()):
                if p.poll() is not None and restarts[n] < MAX_RESTARTS:
                    w = store.worker(n) or {}
                    if w.get("status") in ("ERROR", "OFFLINE", "RECOVERING") or \
                            (w.get("last_heartbeat") or 0) < store.clock() - timing.hb_timeout:
                        restarts[n] += 1
                        say(f"worker process {n} exited (code {p.returncode}); restart {restarts[n]}/{MAX_RESTARTS}")
                        procs[n] = spawn(n)
            ct = store.tasks("cycle_id=?", (cid,))
            if all(t["state"] in SETTLED for t in ct):
                break
            if time.time() > deadline:
                for t in ct:
                    if t["state"] not in SETTLED:
                        store.request_cancel(t["id"], Supervisor.NAME, f"cycle deadline of {a.deadline_min:.0f} min")
                say("deadline reached: open tasks cancelled")
                time.sleep(timing.poll * 3)
                sup.tick()
                break
            time.sleep(timing.poll)
        ct = store.tasks("cycle_id=?", (cid,))
        states = {t["type"]: t["state"] for t in ct}
        summary_ok = states.get("ops.daily_summary") == "APPROVED"
        if summary_ok and all(s == "APPROVED" for s in states.values()):
            status, rc = "COMPLETED", 0
        elif summary_ok:
            status, rc = "COMPLETED_WITH_BLOCKERS", 4
        else:
            status, rc = "FAILED", 1
        store.set_cycle(cid, finished=store.clock(), status=status, summary={"states": states, "run_id": run_id})
        say(f"cycle {cid}: {status} {states}")
    except Exception as e:  # noqa: BLE001 - recorded in the log and the status; never hidden
        error, rc = f"{type(e).__name__}: {e}"[:300], 1
        say(f"FAILED: {error}")
        log.write(traceback.format_exc())
    finally:
        stop_file.parent.mkdir(parents=True, exist_ok=True)
        stop_file.write_text(run_id)
        for n, p in procs.items():
            try:
                p.wait(timeout=timing.hb_interval * 4 + 30)
            except subprocess.TimeoutExpired:
                p.kill()
                say(f"worker process {n} did not stop; killed")
        sup.tick()
        sup.stop()
    try:
        doc, page = publish_status(store, estop, timing.hb_timeout, cfg,
                                   {"run_id": run_id, "cycle": cid, "exit_code": rc, "error": error,
                                    "finished_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")})
        say(f"status written: exit={rc} counts={doc['tasks']['counts']}")
        if page:
            say(f"command centre written: {Path(page).name}")
    except Exception as e:  # noqa: BLE001
        say(f"FAILED writing status: {type(e).__name__}: {e}")
        log.write(traceback.format_exc())
        rc = 1
    log.close()
    return rc


if __name__ == "__main__":
    sys.exit(main())
