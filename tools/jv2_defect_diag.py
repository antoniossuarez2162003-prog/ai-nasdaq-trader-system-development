"""Phase Q: reproduce both JARVIS V2 defects on the real MNQ samples (run on the data machine). Read-only on inputs.

Usage:  PHASE_N_ROOT=<original project root> python tools/jv2_defect_diag.py <jv2 run dir> <new output dir>

Defect A (H19, zero trades in 2025): lists the trading dates without a full RTH session and counts the dates on which
the frozen H19 has its 20-day mean. Counts only: no returns are computed for any variant of H19.
Defect B (volatility breakdown all UNKNOWN): re-labels the preserved trade files of the original run with the corrected
lookup. The original ``jv2_results.json`` is never modified; the output directory must be new.
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "tools"))
sys.path.insert(0, str(HERE / "src"))

import os  # noqa: E402

import pandas as pd  # noqa: E402

from nasdaq_trader.research.breakdown import breakdown, h19_window_diagnostics  # noqa: E402
from nasdaq_trader.research.hypotheses import Ctx  # noqa: E402
from nasdaq_trader.research.hypotheses_jv2 import REGISTRY_JV2, h19_daily_trend_regime  # noqa: E402

SAMPLES = ("N_SAMPLE_2025", "N_SAMPLE_2026")


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main(run: Path, out: Path) -> int:
    if out.exists():
        raise SystemExit(f"{out} exists; results are never overwritten")
    os.environ["PHASE_N_OUT"] = str(out / "phase_n_scratch")   # phase_n_runs creates this on import; keep it in out
    import phase_n_runs as pn
    original = run / "jv2_results.json"
    before = sha(original)
    res = {"original_results_sha256": before, "samples": {}, "note": "diagnostic only; no decision uses this"}
    for s in SAMPLES:
        df, a, b, prov = pn.split_frame(s, warmup_days=40)    # same frame and quarantine guard as the official run
        x = Ctx(df)
        diag = h19_window_diagnostics(x)
        ev = h19_daily_trend_regime(x)
        ev = ev[(ev["time"] >= a) & (ev["time"] < b)] if len(ev) else ev
        diag["frozen_h19_events_in_window"] = int(len(ev))
        vb = {}
        for h in REGISTRY_JV2:
            f = run / f"trades_{s}_{h.hid}.csv"
            tr = pd.read_csv(f)
            vb[h.hid] = {"trades_file_sha256": sha(f), "n": int(len(tr)),
                         "vol": breakdown(tr, x).get("vol", {}) if len(tr) else {}}
        res["samples"][s] = {"dataset_sha256": prov.sha256, "h19": diag, "vol_breakdown_corrected": vb}
    if sha(original) != before:
        raise SystemExit("original results changed during the run - refusing to write")
    out.mkdir(parents=True, exist_ok=True)
    (out / "jv2_defect_diag.json").write_text(json.dumps(res, indent=1, default=str), encoding="utf-8")
    print(json.dumps({s: {"partial_dates": len(v["h19"]["partial_dates"]),
                          "dates_with_20_day_mean": v["h19"]["dates_with_20_day_mean"],
                          "frozen_h19_events": v["h19"]["frozen_h19_events_in_window"],
                          "vol_labels": sorted({k for h in v["vol_breakdown_corrected"].values() for k in h["vol"]})}
                      for s, v in res["samples"].items()}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2])))
