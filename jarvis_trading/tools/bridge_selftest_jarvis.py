"""Self-test of the trading bridge against the REAL ``jarvis.core.task_store.TaskStore`` class, in memory.

Usage: python tools/bridge_selftest_jarvis.py --jarvis-src <JARVIS_V2/src> --status <status.json> [--status ...]
       [--jarvis-db <path, only hashed before and after to prove it was not touched>]

It creates ``TaskStore(":memory:")``. It never opens the live jarvis.db. It prints a JSON report and exits non-zero
if any check fails.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from jarvis_trading.bridge import TASK_TYPE, JarvisTaskBridge  # noqa: E402


def _sha(p: Path | None):
    return hashlib.sha256(p.read_bytes()).hexdigest() if p and p.exists() else None


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--jarvis-src", type=Path, required=True)
    ap.add_argument("--status", type=Path, action="append", required=True)
    ap.add_argument("--jarvis-db", type=Path)
    a = ap.parse_args(argv)
    before = _sha(a.jarvis_db)
    sys.path.insert(0, str(a.jarvis_src))
    from jarvis.core.task_store import TaskStore  # the real class, unmodified
    store = TaskStore(":memory:")
    br = JarvisTaskBridge(store)
    checks, created = {}, []
    for p in a.status:
        doc = json.loads(p.read_text(encoding="utf-8"))
        tid, new = br.report(doc)
        again, new2 = br.report(doc)
        t = store.get_task(tid)
        ev = [e["event_type"] for e in store.events(tid)]
        created.append({"department": doc["department"], "task_id": tid, "status": t["status"], "events": ev})
        checks[f"{doc['department']}_succeeded"] = t["status"] == "succeeded" and new
        checks[f"{doc['department']}_idempotent"] = again == tid and not new2
        checks[f"{doc['department']}_type"] = t["task_type"] == TASK_TYPE
    counts = store.counts_by_status()
    checks["no_ready_or_running_left"] = counts.get("ready", 0) == 0 and counts.get("running", 0) == 0
    checks["one_task_per_document"] = sum(counts.values()) == len(a.status)
    after = _sha(a.jarvis_db)
    store.close()
    ok = all(checks.values())
    # Informational: JARVIS itself may write its own database during the test, so a change is not proof of a
    # bridge write. The bridge only ever held an in-memory store.
    info = {"store": "TaskStore(':memory:')", "jarvis_db_sha256_before": before, "jarvis_db_sha256_after": after,
            "jarvis_db_unchanged": before == after}
    print(json.dumps({"ok": ok, "checks": checks, "counts": counts, "tasks": created, "info": info}, indent=1))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
