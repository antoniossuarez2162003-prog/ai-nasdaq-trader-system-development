"""Crash drill for a COPY of the department state: die abruptly while a real task is RUNNING.

Research and testing only. It refuses to run unless the state directory holds a file named THIS_IS_A_DRILL_COPY,
which the drill script creates only in its own copy. The production state never has it.

Usage: python -I tools/crash_drill.py --data <capture data> --state <drill copy>

It starts the department, submits today's daily validate_data task (same key and payload as the daily job), assigns
it to the market-data worker, starts it, then calls os._exit(9): no shutdown, no lock release, no ledger cleanup, as
if power were lost. The next dept_daily run must report the crashed workers, recover the orphaned task and complete
it exactly once.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from kraken_perps.dept.department import DAILY_KEY_VERSION, DAILY_MAX_DATA_AGE_H, SYMBOLS, KrakenDepartment  # noqa: E402

MARKER = "THIS_IS_A_DRILL_COPY"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--state", required=True, type=Path)
    a = ap.parse_args(argv)
    if not (a.state / MARKER).exists():
        raise SystemExit(f"refused: {a.state} has no {MARKER} file; the drill runs only on a copy")
    dept = KrakenDepartment(a.data, a.state)
    day = datetime.fromtimestamp(dept.clock(), timezone.utc).date().isoformat()
    key = f"daily:{DAILY_KEY_VERSION}:{day}:validate_data"
    tid = dept.ledger.submit("validate_data", {"symbols": list(SYMBOLS), "interval": "1h",
                                               "max_age_hours": DAILY_MAX_DATA_AGE_H},
                             idempotency_key=key, owner_role="market_data", reviewer_role="audit",
                             created_by="kraken-supervisor")
    t = dept.ledger.task(tid)
    if t["state"] != "QUEUED":
        raise SystemExit(f"refused: task {key} is already {t['state']}; use a fresh copy")
    dept.ledger.assign(tid, "kraken-market-data", "kraken-supervisor")
    dept.ledger.start(tid, "kraken-market-data")
    dept.ledger.heartbeat("kraken-market-data", "BUSY")
    print(json.dumps({"task_id": tid, "key": key, "state": dept.ledger.task(tid)["state"], "run_id": dept.run_id,
                      "pid": os.getpid()}), flush=True)
    os._exit(9)                                                    # abrupt death: nothing below this line runs


if __name__ == "__main__":
    sys.exit(main())
