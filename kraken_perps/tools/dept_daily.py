"""Daily Kraken department job: validate captured data, monitor funding, update paper books, write status.

Runs after ``daily_capture.py``. Research and simulation only: no network access at all (it reads the capture
tree), no exchange account, no orders.

  python -I tools/dept_daily.py --data <capture>/data --state <dept state dir> [--mirror <USB capture dir>]
                                [--jarvis-db <jarvis.db, opened read-only>] --status-out <status json>
"""
from __future__ import annotations

import argparse
import json
import sys
import traceback
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kraken_perps.dept.department import KrakenDepartment  # noqa: E402
from kraken_perps.dept.status import build_status  # noqa: E402

# Paper books. Benchmarks only until a study makes a rule eligible (paper.py refuses ineligible hypotheses).
BOOKS = [
    {"id": "BENCHMARK_LONG_XBT_0.5X", "kind": "benchmark_long", "symbol": "PF_XBTUSD", "start_utc": "2026-12-16",
     "fraction": 0.5},
    {"id": "BENCHMARK_LONG_ETH_0.5X", "kind": "benchmark_long", "symbol": "PF_ETHUSD", "start_utc": "2026-12-16",
     "fraction": 0.5},
]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--state", required=True, type=Path)
    ap.add_argument("--mirror", type=Path)
    ap.add_argument("--jarvis-db", type=Path)
    ap.add_argument("--status-out", required=True, type=Path)
    a = ap.parse_args(argv)
    a.state.mkdir(parents=True, exist_ok=True)
    log = open(a.state / "dept_daily.log", "a", encoding="utf-8")

    def say(msg):
        line = f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {msg}"
        print(line, flush=True)
        log.write(line + "\n")

    rc, error, dept = 0, None, None
    try:
        dept = KrakenDepartment(a.data, a.state, a.jarvis_db)   # takes the process lock, starts the 7 workers
    except Exception as e:  # noqa: BLE001 - e.g. DepartmentBusy: another run holds the lock; it owns the status
        say(f"FAILED: {type(e).__name__}: {e}")
        log.write(traceback.format_exc())
        log.close()
        return 1
    try:
        started = {w["name"]: w["health"] for w in dept.health()}
        say(f"run {dept.run_id}: workers {started}; recovered orphans {dept.recovered}")
        out = dept.daily(BOOKS)
        for k, v in out.items():
            say(f"{k}: {v if isinstance(v, (str, dict)) else v}")
            if isinstance(v, dict) and "stopped" in v:
                rc = 1
        sched = dept.scheduler.run()                               # escalate anything that failed or stalled
        say(f"supervisor: escalations={sched['escalations']} stalled={len(sched['stalled'])}")
    except Exception as e:  # noqa: BLE001 - recorded in the log and in the status; never hidden
        error, rc = f"{type(e).__name__}: {e}"[:300], 1
        say(f"FAILED: {error}")
        log.write(traceback.format_exc())
    finally:
        dept.shutdown()                                            # workers STOPPED before status: no false online
    try:                                                           # the status is written even when the job failed
        status = build_status(dept, a.data, a.mirror)
        status["last_job"] = {"run_id": dept.run_id, "exit_code": rc, "error": error,
                              "finished_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}
        a.status_out.parent.mkdir(parents=True, exist_ok=True)
        tmp = a.status_out.with_suffix(".tmp")
        tmp.write_text(json.dumps(status, indent=1, default=str))
        tmp.replace(a.status_out)                                   # atomic: readers never see half a file
        say(f"status written: exit={rc} workers={len(status['workers'])} tasks={status['tasks']['counts']}")
    except Exception as e:  # noqa: BLE001
        say(f"FAILED writing status: {type(e).__name__}: {e}")
        log.write(traceback.format_exc())
        rc = 1
    log.close()
    return rc


if __name__ == "__main__":
    sys.exit(main())
