"""Phase N post-review sensitivity run (NOT a registered test; disclosed deviation).

Review finding R1: stray prints while Globex is closed create phantom trading dates that erase the
previous-day features of nine 2025 Mondays. This script re-runs the *unchanged* registered
replication (tools/phase_n_runs.py stage_replicate, same detectors, costs, pass rule and seeds) on
frames from which those bars are dropped, and writes everything to
reports/phase_n/sensitivity_closed_bars/ so the registered outputs are never overwritten.
It reads only the registered genuine-MNQ samples; the quarantine and the holdout are untouched.

Usage:  python tools/phase_n_sensitivity.py
"""
from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
OUT = Path(os.environ.get("PHASE_N_SENS_OUT", HERE / "reports" / "phase_n" / "sensitivity_closed_bars"))
os.environ["PHASE_N_OUT"] = str(OUT)            # read by phase_n_runs at import time
sys.path.insert(0, str(HERE / "src"))

spec = importlib.util.spec_from_file_location("phase_n_runs", HERE / "tools" / "phase_n_runs.py")
runs = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runs)

from nasdaq_trader.data.cleaning import drop_closed_market_bars  # noqa: E402

_registered_load = runs.load
DROPPED: dict = {}


def load_without_closed_bars(key, purpose="RESEARCH"):
    df, prov = _registered_load(key, purpose)
    clean, dropped = drop_closed_market_bars(df)
    DROPPED[key] = dropped
    return clean, prov


def main():
    assert runs.OUT == OUT, runs.OUT
    runs.load = load_without_closed_bars          # split_frame looks the name up at call time
    runs.log("=== phase_n sensitivity (closed-market bars dropped) start; NOT a registered test")
    runs.stage_replicate()
    runs.dump("dropped_bars.json", {k: {"count": len(v), "bars": v} for k, v in DROPPED.items()})
    runs.log("=== phase_n sensitivity end")


if __name__ == "__main__":
    main()
