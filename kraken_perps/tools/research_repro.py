"""Phase Q3: run one complete 8-stage research cycle on real captured data and check it reproduces a published study.

Research only. It re-runs the frozen S2 rules (already REJECTED) in a NEW, empty state directory through all seven
workers, then compares every published figure with the new run. Nothing is tuned, no new hypothesis is created and the
unused CONFIRMATION window is not touched (the period is fixed to DISCOVERY, the window S2 already consumed).

Usage: python tools/research_repro.py --data <capture root used by S2> --state <new empty dir>
                                      --published <S2_RESULTS json> --out <comparison json>
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from kraken_perps.dept.department import KrakenDepartment  # noqa: E402

FIELDS = ("verdict", "active_days", "net_return_base", "net_return_stress", "sharpe_base", "p_raw", "p_holm",
          "max_drawdown", "fees", "funding", "max_leverage_used", "risk_approved")


def same(a, b) -> bool:
    if isinstance(a, float) or isinstance(b, float):
        return a is not None and b is not None and math.isclose(float(a), float(b), rel_tol=1e-9, abs_tol=1e-12)
    return a == b


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", required=True, type=Path)
    ap.add_argument("--state", required=True, type=Path)
    ap.add_argument("--published", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    a = ap.parse_args(argv)
    if a.state.exists() and any(a.state.iterdir()):
        raise SystemExit(f"{a.state} is not empty; use a new state directory")
    if a.out.exists():
        raise SystemExit(f"{a.out} exists; results are never overwritten")
    pub = json.loads(a.published.read_text(encoding="utf-8"))
    t0 = time.time()
    with KrakenDepartment(a.data, a.state) as dept:
        health = {w["name"]: w["health"] for w in dept.health()}
        r = dept.research_cycle(f"{pub['study_id']}_REPRO_Q3", period=pub["period"])
        led = dept.ledger
        stages = {}
        for name, tid in r.get("stages", {}).items():
            t = led.task(tid)
            stages[name] = {"task_id": tid, "state": t["state"], "worker": t["assigned_to"], "reviewer": t["reviewer"],
                            "attempts": t["attempts"], "result_sha256": t["result_sha256"],
                            "events": len(led.events(tid))}
        report = None
        if r.get("completed"):
            report = json.loads((a.state / r["report"]["report_json"]).read_text())
        messages = len(led.messages())
        stats = led.worker_stats()
    cmp, mismatches = {}, []
    if report:
        for test, p in pub["tests"].items():
            n = report["tests"].get(test, {})
            row = {f: {"published": p.get(f), "reproduced": n.get(f), "match": same(p.get(f), n.get(f))} for f in FIELDS}
            cmp[test] = row
            mismatches += [f"{test}.{f}" for f, v in row.items() if not v["match"]]
        for k in ("prereg_sha256",):
            pass                                           # differs by design: the study id is part of the file
    out = {"completed": bool(r.get("completed")), "stopped": r.get("stopped"), "state": r.get("state"),
           "error": r.get("error"), "workers_at_start": health, "stages": stages, "messages": messages,
           "worker_stats": stats, "audit_passed": None if not report else all(report["audit"].values()),
           "eligible_for_paper": None if not report else report["eligible_for_paper"],
           "comparison": cmp, "mismatches": mismatches, "reproduced": bool(report) and not mismatches,
           "runtime_s": round(time.time() - t0, 1), "published_report": a.published.name}
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(json.dumps(out, indent=1, default=str), encoding="utf-8")
    print(json.dumps({k: out[k] for k in ("completed", "stopped", "state", "error", "audit_passed", "reproduced",
                                          "mismatches", "runtime_s")}, indent=1, default=str))
    return 0 if out["reproduced"] else 1


if __name__ == "__main__":
    sys.exit(main())
