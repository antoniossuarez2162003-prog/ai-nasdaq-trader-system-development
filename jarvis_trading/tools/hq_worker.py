"""Run one Research HQ worker process until a deadline or until the cycle's stop file appears.

Usage: python hq_worker.py --config <hq_config.json> --name <worker> --until <unix time> [--stop-file <path>]
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from jarvis_trading.hq.departments import WORKERS, build_worker, load_config  # noqa: E402
from jarvis_trading.hq.proclock import LockBusy  # noqa: E402
from jarvis_trading.hq.runtime import Timing, Worker  # noqa: E402
from jarvis_trading.hq.safety import EmergencyStop  # noqa: E402
from jarvis_trading.hq.store import HQStore  # noqa: E402


def estop_from(cfg: dict) -> EmergencyStop:
    return EmergencyStop(Path(cfg["state_dir"]), cfg.get("jarvis_db"), tuple(cfg.get("department_stop_files") or ()))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True, type=Path)
    ap.add_argument("--name", required=True, choices=sorted(WORKERS))
    ap.add_argument("--until", required=True, type=float)
    ap.add_argument("--stop-file", type=Path)
    a = ap.parse_args(argv)
    cfg = load_config(a.config)
    timing = Timing(**cfg.get("timing", {}))
    store = HQStore(Path(cfg["state_dir"]) / "hq.db")
    h, r, checks = build_worker(a.name, cfg, store, timing.hb_timeout)
    dept, role = WORKERS[a.name]
    w = Worker(store, a.name, dept, role, h, r, checks, Path(cfg["state_dir"]), estop_from(cfg), timing)
    try:
        ok = w.start()
    except LockBusy as e:
        print(f"{a.name}: {e}")
        return 2
    print(f"{a.name}: online={ok}", flush=True)
    try:
        while time.time() < a.until and not (a.stop_file and a.stop_file.exists()):
            if not w.poll_once():
                time.sleep(timing.poll)
    finally:
        w.stop("cycle finished" if a.stop_file and a.stop_file.exists() else "deadline reached")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
