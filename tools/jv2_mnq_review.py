"""Independent, deterministic review of a JARVIS V2 MNQ run (Phase K). It can REJECT the run; it cannot approve a
strategy. It never reads the locked holdout.

Usage:  python tools/jv2_mnq_review.py <run_dir> <registration_commit>

Checks:
  1. registration commit time < results file time;
  2. the code and plan hashes recorded in the results equal the files at the registration commit;
  3. every trade decision and exit lies inside its sample window and none touches the locked holdout;
  4. n, mean net (BASE and STRESS) recomputed from the trade files match the results;
  5. each verdict follows the pre-registered rule from the recorded statistics;
  6. no CANDIDATE verdict exists without passing in both samples and Holm.
Writes <run_dir>/independent_review.json (write-once).
"""
from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pandas as pd

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "src"))
from nasdaq_trader.data.registry import phase_n_split  # noqa: E402

HOLDOUT = (pd.Timestamp("2026-11-22", tz="UTC"), pd.Timestamp("2026-12-19", tz="UTC"))
BASE_PTS, STRESS_PTS = 1.5, 2.5


def git(*a) -> str:
    return subprocess.run(["git", "-C", str(HERE), *a], capture_output=True, check=True).stdout.decode()


def main(run_dir: str, commit: str) -> int:
    run = Path(run_dir)
    out = run / "independent_review.json"
    if out.exists():
        raise SystemExit("review already written (write-once)")
    res = json.loads((run / "jv2_results.json").read_text(encoding="utf-8"))
    checks: dict[str, dict] = {}

    reg_time = pd.Timestamp(git("show", "-s", "--format=%cI", commit).strip()).tz_convert("UTC")
    res_time = pd.Timestamp((run / "jv2_results.json").stat().st_mtime, unit="s", tz="UTC")
    checks["registered_before_run"] = {"ok": bool(reg_time < res_time), "registration": str(reg_time),
                                       "results_written": str(res_time)}

    bad = {}
    for f, h in res["code_sha256"].items():
        blob = subprocess.run(["git", "-C", str(HERE), "show", f"{commit}:{f}"], capture_output=True, check=True).stdout
        if hashlib.sha256(blob).hexdigest() != h:
            bad[f] = "differs from registration commit"
    checks["code_hashes_match_registration"] = {"ok": not bad, "mismatches": bad}

    win_bad, recompute_bad, verdict_bad = [], [], []
    for hid, v in res["hypotheses"].items():
        passes = []
        for s in ("N_SAMPLE_2025", "N_SAMPLE_2026"):
            sp = phase_n_split(s)
            a, b = pd.Timestamp(sp.start_utc), pd.Timestamp(sp.end_utc)
            tr = pd.read_csv(run / f"trades_{s}_{hid}.csv")
            if len(tr):
                t = pd.to_datetime(tr["time"], utc=True)
                x = pd.to_datetime(tr["exit_time"], utc=True)
                if not ((t >= a) & (t < b)).all() or ((x >= HOLDOUT[0]) & (x < HOLDOUT[1])).any() or \
                        ((t >= HOLDOUT[0]) & (t < HOLDOUT[1])).any():
                    win_bad.append(f"{hid}/{s}")
                gross = tr["gross_pts"].astype(float)
                m_base, m_str = float((gross - BASE_PTS).mean()), float((gross - STRESS_PTS).mean())
            else:
                m_base = m_str = None
            st = v[s]
            n_ok = len(tr) == st["base"].get("n", 0)
            mb, ms = st["base"].get("mean_pts"), st["stress"].get("mean_pts")
            close = (m_base is None and mb is None) or (m_base is not None and mb is not None and abs(m_base - mb) < 1e-4)
            close_s = (m_str is None and ms is None) or (m_str is not None and ms is not None and abs(m_str - ms) < 1e-4)
            if not (n_ok and close and close_s):
                recompute_bad.append(f"{hid}/{s}")
            rule = (st["base"].get("n", 0) >= 20 and (mb or -1) > 0 and (ms or -1) > 0
                    and (st["base"].get("p_boot_one_sided") or 1) < 0.05 and (st["null"].get("p_null_one_sided") or 1) < 0.05)
            if rule != st["passes"]:
                verdict_bad.append(f"{hid}/{s} pass flag")
            passes.append(rule and (st.get("p_boot_holm_within_sample") or 1) < 0.05)
        expect = "CANDIDATE" if all(passes) else "REJECTED"
        if not v["verdict"].startswith(expect):
            verdict_bad.append(f"{hid} verdict")
    checks["trades_inside_windows_no_holdout"] = {"ok": not win_bad, "violations": win_bad}
    checks["statistics_recomputed"] = {"ok": not recompute_bad, "mismatches": recompute_bad}
    checks["verdicts_follow_rule"] = {"ok": not verdict_bad, "mismatches": verdict_bad}
    checks["no_unearned_candidate"] = {"ok": all(not v["verdict"].startswith("CANDIDATE") or
                                                 (v["N_SAMPLE_2025"]["passes"] and v["N_SAMPLE_2026"]["passes"])
                                                 for v in res["hypotheses"].values())}
    ok = all(c["ok"] for c in checks.values())
    review = {"reviewer": "tools/jv2_mnq_review.py (deterministic; not the detector author's run tool)",
              "registration_commit": commit, "results_sha256": hashlib.sha256((run / "jv2_results.json").read_bytes()).hexdigest(),
              "checks": checks, "review_outcome": "RUN ACCEPTED AS VALID EVIDENCE" if ok else "RUN REJECTED",
              "strategy_approval": "none (a review never approves a strategy)",
              "verdicts": {k: v["verdict"] for k, v in res["hypotheses"].items()}}
    with open(out, "x", encoding="utf-8") as fh:
        json.dump(review, fh, indent=1)
    print(json.dumps({k: c["ok"] for k, c in checks.items()}), review["review_outcome"])
    return 0 if ok else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2]))
