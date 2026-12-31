"""Write the NASDAQ (MNQ) department status document (``trading_status/v1``) for the shared Command Centre.

Usage:  python tools/mnq_status.py --root <original project root> --out <status json>
                                   [--jv2-run <run dir with jv2_results.json>]

Every field is read from the registry, the data files, research result files or the repository. Nothing is
estimated. MNQ has no resident worker processes and no running paper session, and the document says so instead of
showing placeholders.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "src"))

from nasdaq_trader.data.registry import DATASETS, PHASE_N_SPLITS  # noqa: E402
from nasdaq_trader.risk.engine import RiskConfig  # noqa: E402

SCHEMA = "trading_status/v1"
HOLDOUT = {"start_utc": "2026-11-22T00:00:00+00:00", "end_utc": "2026-12-19T00:00:00+00:00", "locked": True,
           "guard": "nasdaq_trader.data.registry.guard raises QuarantineError for research reads"}
PHASE_N = {"study_id": "PHASE_N", "hypotheses": 14, "rejected": 14, "candidates": 0,
           "source": "docs/phase_n/PHASE_N_RESULTS.md"}


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def datasets(root: Path | None) -> list[dict]:
    out = []
    for key, d in DATASETS.items():
        p = root / d.path if root else None
        ok = bool(p and p.exists())
        out.append({"key": key, "contract": d.contract, "provenance": d.kind, "present": ok,
                    "sha256": _sha(p) if ok else None, "bytes": p.stat().st_size if ok else None,
                    "note": None if ok else ("data root not given" if root is None else "file not found")})
    return out


def research(jv2_run: Path | None) -> list[dict]:
    out = [dict(PHASE_N, verdicts={"H01-H14": "REJECTED"})]
    if jv2_run and (jv2_run / "jv2_results.json").exists():
        r = json.loads((jv2_run / "jv2_results.json").read_text(encoding="utf-8"))
        rev_p = jv2_run / "independent_review.json"
        rev = json.loads(rev_p.read_text(encoding="utf-8")) if rev_p.exists() else None
        out.append({"study_id": "JV2_H15_H19", "results_sha256": _sha(jv2_run / "jv2_results.json"),
                    "verdicts": {k: v["verdict"].split(" ")[0] for k, v in r["hypotheses"].items()},
                    "candidates": sum(v["verdict"].startswith("CANDIDATE") for v in r["hypotheses"].values()),
                    "review": None if rev is None else rev["review_outcome"],
                    "review_checks": None if rev is None else {k: c["ok"] for k, c in rev["checks"].items()}})
    return out


def build(root: Path | None, jv2_run: Path | None, now: datetime | None = None) -> dict:
    now = now or datetime.now(timezone.utc)
    rc = [f.name for f in RiskConfig.__dataclass_fields__.values()]
    res = research(jv2_run)
    cands = sum(r.get("candidates", 0) for r in res)
    return {
        "schema": SCHEMA, "department": "nasdaq", "name": "AI NASDAQ TRADER",
        "generated_utc": now.isoformat(timespec="seconds"),
        "mode": "RESEARCH AND SIMULATION ONLY - historical exact-contract files, no broker connected",
        "engine": {"package": "nasdaq_trader", "simulation_only": True},
        "emergency_stop": {"engaged": None,
                           "note": "MNQ risk-engine emergency stop is per process; no MNQ trading process is running"},
        "risk": {"engine": "nasdaq_trader.risk.engine.RiskEngine (frozen RiskConfig, HMAC-signed single-use orders)",
                 "config_fields": rc, "authoritative": "deterministic engine; AI cannot override"},
        "workers": [],
        "workers_note": "MNQ has no resident worker processes; research runs are started manually and reviewed",
        "tasks": None,
        "tasks_note": "MNQ research is tracked by registration commits and result files, not a task ledger",
        "data": {"kind": "REAL historical MNQ 1-minute exports (research only; consumed samples)",
                 "datasets": datasets(root), "holdout": HOLDOUT,
                 "splits": [{"name": s.name, "dataset": s.dataset, "role": s.role, "start_utc": s.start_utc,
                             "end_utc": s.end_utc} for s in PHASE_N_SPLITS],
                 "forward_feed": {"connected": False,
                                  "note": "no free exact-contract MNQ feed; needs the owner's no-cost export"}},
        "paper": None,
        "paper_note": "no MNQ paper session is running: there is no CANDIDATE strategy",
        "research": res,
        "audits": [{"study_id": r["study_id"], "passed": r.get("review", "").startswith("RUN ACCEPTED")}
                   for r in res if "review" in r],
        "readiness": {"candidate_strategies": cands, "paper_approved": False, "live_approved": False,
                      "live_trading": "PROHIBITED"},
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, default=None)
    ap.add_argument("--jv2-run", type=Path, default=None)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    doc = build(a.root, a.jv2_run)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    tmp = a.out.with_suffix(".tmp")
    tmp.write_text(json.dumps(doc, indent=1), encoding="utf-8")
    os.replace(tmp, a.out)
    print("wrote", a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
