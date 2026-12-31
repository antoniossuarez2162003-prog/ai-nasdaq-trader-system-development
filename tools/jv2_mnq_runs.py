"""JARVIS V2 MNQ study: evaluate pre-registered H15-H19 with the unchanged Phase N method (run on the data machine).

Usage:  PHASE_N_ROOT=<original project root> PHASE_N_OUT=<new empty output dir> python tools/jv2_mnq_runs.py

Pre-registration: docs/nasdaq/NASDAQ_STRATEGY_RESEARCH_PLAN.md (committed before this tool first ran on real data).
Reuses tools/phase_n_runs.py for loading (quarantine guard included), the pass rule and the evaluator. Refuses to
write into an output directory that already has results.
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
OUT = Path(os.environ["PHASE_N_OUT"])
if (OUT / "jv2_results.json").exists():
    raise SystemExit(f"{OUT} already holds results; use a new output directory (results are never overwritten)")
OUT.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(HERE / "tools"))
sys.path.insert(0, str(HERE / "src"))

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

import phase_n_runs as pn  # noqa: E402
from nasdaq_trader.data.loader import portable_path, sha256_file  # noqa: E402
from nasdaq_trader.research.eventstudy import (BASE, STRESS, ZERO, BarArrays, evaluate_events,  # noqa: E402
                                               random_time_null, summarize)
from nasdaq_trader.research.hypotheses import Ctx  # noqa: E402
from nasdaq_trader.research.hypotheses_jv2 import REGISTRY_JV2  # noqa: E402
from nasdaq_trader.stats.inference import holm  # noqa: E402

SAMPLES = ("N_SAMPLE_2025", "N_SAMPLE_2026")


def breakdown(trades: pd.DataFrame, x: Ctx) -> dict:
    """Descriptive only (not tests): net points by ET hour, weekday and prior-day volatility regime."""
    if not len(trades):
        return {}
    t = pd.DatetimeIndex(trades["time"]).tz_convert("America/New_York")
    vol = []
    for d in trades["tdate"]:
        r = x.day.loc[d] if d in x.day.index else None
        vol.append("UNKNOWN" if r is None or not np.isfinite(r["prev_rv"]) or not np.isfinite(r["rv_med20"])
                   else ("HIGH" if r["prev_rv"] > r["rv_med20"] else "LOW"))
    df = trades.assign(hour=t.hour, weekday=t.day_name(), vol=vol)
    out = {}
    for key in ("hour", "weekday", "vol"):
        g = df.groupby(key)["net_pts"]
        out[key] = {str(k): {"n": int(v.count()), "mean_pts": float(v.mean())} for k, v in g}
    return out


def main() -> int:
    t0 = time.time()
    code = {f: sha256_file(HERE / f) for f in ("src/nasdaq_trader/research/hypotheses_jv2.py",
                                               "src/nasdaq_trader/research/eventstudy.py",
                                               "docs/nasdaq/NASDAQ_STRATEGY_RESEARCH_PLAN.md",
                                               "tools/jv2_mnq_runs.py")}
    res = {"code_sha256": code, "pass_rule": pn.PASS_RULE, "samples": {}, "hypotheses": {}}
    for sname in SAMPLES:
        df, a, b, prov = pn.split_frame(sname, warmup_days=40)
        x, ba = Ctx(df), BarArrays(df)
        res["samples"][sname] = {"dataset": portable_path(prov.path), "sha256": prov.sha256, "start": str(a),
                                 "end": str(b), "bars_in_frame": len(df)}
        for h in REGISTRY_JV2:
            ev = h.detector(x)
            ev = ev[(ev["time"] >= a) & (ev["time"] < b)] if len(ev) else ev
            tr = evaluate_events(df, ev, BASE, h.allow_cross_day, b=ba)
            tr_s = evaluate_events(df, ev, STRESS, h.allow_cross_day, b=ba)
            out = {"events": int(len(ev)), "base": summarize(tr), "stress": summarize(tr_s),
                   "zero_cost": summarize(evaluate_events(df, ev, ZERO, h.allow_cross_day, b=ba)),
                   "null": random_time_null(df, tr, BASE, runs=2000, allow_cross_day=h.allow_cross_day,
                                            window=(a, b), b=ba),
                   "breakdown": breakdown(tr, x)}
            ok, why = pn._passes(out["base"], out["stress"], out["null"])
            out["passes"], out["fail_reasons"] = ok, why
            res["hypotheses"].setdefault(h.hid, {"name": h.name})[sname] = out
            tr.to_csv(OUT / f"trades_{sname}_{h.hid}.csv", index=False)
            print(f"{sname} {h.hid} n={out['base'].get('n')} mean={out['base'].get('mean_pts')} "
                  f"p={out['base'].get('p_boot_one_sided')} pnull={out['null'].get('p_null_one_sided')} pass={ok}",
                  flush=True)
    for sname in SAMPLES:
        ks = list(res["hypotheses"])
        ps = [res["hypotheses"][k][sname]["base"].get("p_boot_one_sided", 1.0) or 1.0 for k in ks]
        for k, ph in zip(ks, holm(ps)):
            res["hypotheses"][k][sname]["p_boot_holm_within_sample"] = ph
    for v in res["hypotheses"].values():
        holm_ok = all((v[s].get("p_boot_holm_within_sample") or 1.0) < pn.PASS_RULE["alpha_boot"] for s in SAMPLES)
        v["holm_ok_both_samples"] = holm_ok
        both = v["N_SAMPLE_2025"]["passes"] and v["N_SAMPLE_2026"]["passes"] and holm_ok
        v["verdict"] = ("CANDIDATE - passed in both samples; samples are not pristine, so it needs a prospective "
                        "forward paper test before any further step" if both else
                        "REJECTED - did not pass the pre-registered rule in both samples")
    res["seconds"] = round(time.time() - t0, 1)
    import json
    (OUT / "jv2_results.json").write_text(json.dumps(pn._clean(res), indent=1, default=str), encoding="utf-8")
    print("wrote", OUT / "jv2_results.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
