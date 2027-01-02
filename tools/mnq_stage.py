"""One MNQ research stage per process, for the JARVIS Research HQ NASDAQ workers. Research only.

  PHASE_N_ROOT=<root> python tools/mnq_stage.py validate  --out <dir>
  PHASE_N_ROOT=<root> python tools/mnq_stage.py context   --out <dir>
  PHASE_N_ROOT=<root> python tools/mnq_stage.py backtest  --out <dir> --published-run <JV2 run>
                      python tools/mnq_stage.py review    --out <dir> --run <backtest run dir> --registration <commit>
                      python tools/mnq_stage.py collect   --out <dir> --inbox <owner export folder> --known <json>

Each writes <out>/result.json {"status", "reason", "result"} and exits 0 (OK), 3 (BLOCKED: data missing, failing its
checks or unavailable), 2 (review REJECTED) or 1 (FAILED). The stage code is the same as the Phase Q cycle
(``mnq_research_cycle``): frozen H15-H19, holdout quarantine guard, nothing tuned.

``collect`` only looks for new files the owner has placed in the export folder (there is no free MNQ feed). It
never downloads anything, never moves or edits a file, and records the SHA-256 of what it finds.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "tools"))


def write(out: Path, status: str, reason: str | None, result: dict) -> int:
    (out / "result.json").write_text(json.dumps({"status": status, "reason": reason, "result": result}, indent=1,
                                                default=str), encoding="utf-8")
    print(status, reason or "")
    return {"OK": 0, "BLOCKED": 3, "REJECTED": 2}.get(status, 1)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("stage", choices=("validate", "context", "backtest", "review", "collect"))
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--published-run", type=Path)
    ap.add_argument("--run", type=Path)
    ap.add_argument("--registration")
    ap.add_argument("--inbox", type=Path)
    ap.add_argument("--known", type=Path)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)

    if a.stage == "collect":
        if a.inbox is None or not a.inbox.is_dir():
            return write(a.out, "OK", None, {"new_files": [], "note": "no owner export folder configured or present; "
                                                                      "no free MNQ feed exists, nothing to collect"})
        known = json.loads(a.known.read_text()) if a.known and a.known.exists() else {}
        new = []
        for f in sorted(a.inbox.glob("*")):
            if f.is_file():
                h = hashlib.sha256(f.read_bytes()).hexdigest()
                if known.get(f.name) != h:
                    new.append({"file": f.name, "sha256": h, "bytes": f.stat().st_size})
        note = ("new owner exports found; they are NOT used until validated and registered"
                if new else "no new owner export; nothing to collect (no free MNQ feed exists)")
        return write(a.out, "OK", None, {"new_files": new, "note": note})

    if a.stage == "review":
        import mnq_research_cycle as mc
        if not (a.run and (a.run / "jv2_results.json").exists()):
            return write(a.out, "REJECTED", "backtest run folder is missing its results", {})
        r = mc.stage_review(a.out, a.run, a.registration)
        st = r.pop("_status", "OK")
        return write(a.out, "OK" if st == "OK" else "REJECTED",
                     None if st == "OK" else "independent review rejected the run", r)

    if not os.environ.get("PHASE_N_ROOT") or not Path(os.environ["PHASE_N_ROOT"]).is_dir():
        return write(a.out, "BLOCKED", "PHASE_N_ROOT is not set or not readable: MNQ data unavailable", {})
    os.environ["PHASE_N_OUT"] = str(a.out / "phase_n_scratch")   # phase_n_runs creates this folder on import
    import mnq_research_cycle as mc
    try:
        import phase_n_runs as pn
        from nasdaq_trader.research.breakdown import h19_window_diagnostics, vol_regime_labels
        from nasdaq_trader.research.hypotheses import Ctx
        frames, validation = mc.load_frames(pn, Ctx, h19_window_diagnostics)
    except mc.StageFailed as e:
        return write(a.out, "BLOCKED", f"data failed its checks: {e}", {})
    except (FileNotFoundError, OSError) as e:
        return write(a.out, "BLOCKED", f"data missing or unreadable: {e}", {})

    if a.stage == "validate":
        return write(a.out, "OK", None, validation)
    if a.stage == "context":
        from nasdaq_trader.intelligence.setup import explain_at
        return write(a.out, "OK", None, {"regime": mc.stage_regime(frames, vol_regime_labels),
                                         "structure_ict": mc.stage_structure(frames, explain_at),
                                         "advisory_only": True})
    # backtest + exact reproduction of the published run
    run_dir = a.out / "run"
    bt = mc.stage_backtest(a.out, run_dir)
    rep = mc.stage_reproduce(run_dir, a.published_run)
    st = rep.pop("_status", "OK")
    res = {"backtest": bt, "reproduce": rep, "run_dir": str(run_dir)}
    why = f"{rep['mismatch_count']} mismatches with the published run"
    if rep.get("crlf_checkout"):
        why += (f"; {len(rep['crlf_checkout'])} source files have CRLF line endings (clone with"
                " core.autocrlf=false): " + ", ".join(rep["crlf_checkout"]))
    return write(a.out, "OK" if st == "OK" else "FAILED", None if st == "OK" else why, res)


if __name__ == "__main__":
    sys.exit(main())
