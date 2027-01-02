"""NASDAQ (MNQ) research cycle: staged, logged, reproducible, reviewed by a separate process. Research only.

Usage (on the data machine):
  PHASE_N_ROOT=<original project root> python tools/mnq_research_cycle.py --out <new dir>
      --published-run <JV2 run dir> --registration <registration commit>

Stages. Each gets a UUID and a record in <out>/stages.jsonl with start and end time, status, input and output
SHA-256 and error. A stage that fails stops the cycle, and the cycle report says FAILED. Nothing passes silently.

  1 validate_data       load both samples through the holdout quarantine guard; check the index is monotonic,
                        duplicate-free and in UTC, no bar is in the locked holdout, and count partial sessions
  2 regime              prior-day volatility regime per trading date (corrected labels) and full-session counts
  3 structure_ict       setup intelligence at 10:00 ET on every RTH day: verdicts, liquidity sweeps, FVG and order
                        blocks (advisory context only; authorizes nothing)
  4 backtest            tools/jv2_mnq_runs.py in a subprocess: frozen H15-H19, BASE/STRESS/ZERO costs, random-time
                        null, Holm (the same code that produced the published run)
  5 reproduce           every statistic and every trade file must equal the published run
  6 independent_review  tools/jv2_mnq_review.py in a separate process; exit code 2 means REJECTED
  7 publish             cycle_report.json, written only if stages 5 and 6 passed

No strategy is tuned and no new hypothesis is created: H15-H19 are frozen and were REJECTED. The locked holdout is never
loaded (the loader's quarantine guard raises if it is requested).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE / "tools"))
sys.path.insert(0, str(HERE / "src"))

import pandas as pd  # noqa: E402

SAMPLES = ("N_SAMPLE_2025", "N_SAMPLE_2026")
HOLDOUT = (pd.Timestamp("2026-11-22", tz="UTC"), pd.Timestamp("2026-12-19", tz="UTC"))
IGNORE = {"seconds"}                       # wall-clock runtime differs between runs by nature


def sha_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha_obj(o) -> str:
    return sha_bytes(json.dumps(o, sort_keys=True, default=str).encode())


def now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class StageFailed(RuntimeError):
    pass


class Cycle:
    def __init__(self, out: Path):
        self.out, self.log = out, out / "stages.jsonl"
        self.records: list[dict] = []

    def stage(self, name: str, fn, inputs: dict):
        rec = {"id": str(uuid.uuid4()), "stage": name, "started_utc": now(), "inputs_sha256": sha_obj(inputs),
               "inputs": inputs}
        try:
            result = fn()
            rec.update(status=result.pop("_status", "OK"), outputs_sha256=sha_obj(result), outputs=result)
        except Exception as e:  # noqa: BLE001 - recorded, then the cycle stops
            rec.update(status="FAILED", error=f"{type(e).__name__}: {e}")
        rec["finished_utc"] = now()
        with open(self.log, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(rec, default=str) + "\n")
        self.records.append(rec)
        print(f"[{rec['status']}] {name} {rec['id']}", flush=True)
        if rec["status"] != "OK":
            raise StageFailed(f"{name}: {rec.get('error') or rec['status']}")
        return rec["outputs"]


def diff(a, b, path="") -> list[str]:
    if isinstance(a, dict) and isinstance(b, dict):
        out = []
        for k in sorted(set(a) | set(b)):
            if k in IGNORE:
                continue
            out += diff(a.get(k), b.get(k), f"{path}.{k}")
        return out
    if isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        return [d for i, (x, y) in enumerate(zip(a, b)) for d in diff(x, y, f"{path}[{i}]")]
    return [] if a == b else [path]


# ------------------------------------------------------------------------------------- stages (shared with mnq_stage.py)
def load_frames(pn, Ctx, h19_window_diagnostics) -> tuple[dict, dict]:
    """Stage 1: load both samples through the holdout quarantine guard and check them."""
    res, frames = {}, {}
    for s in SAMPLES:
        df, lo, hi, prov = pn.split_frame(s, warmup_days=40)
        idx = df.index
        checks = {"monotonic": bool(idx.is_monotonic_increasing), "no_duplicates": bool(not idx.has_duplicates),
                  "utc": str(idx.tz) == "UTC",
                  "no_bar_in_locked_holdout": bool(not ((idx >= HOLDOUT[0]) & (idx < HOLDOUT[1])).any())}
        x = Ctx(df)
        frames[s] = (df, lo, hi, x)
        diag = h19_window_diagnostics(x)
        res[s] = {"dataset_sha256": prov.sha256, "bars": len(df), "window": [str(lo), str(hi)],
                  "checks": checks, "trading_dates": diag["trading_dates"],
                  "partial_session_dates": len(diag["partial_dates"])}
        if not all(checks.values()):
            raise StageFailed(f"{s} failed data checks {checks}")
    return frames, res


def stage_regime(frames, vol_regime_labels) -> dict:
    res = {}
    for s, (df, lo, hi, x) in frames.items():
        days = [d for d in x.day.index if pd.Timestamp(lo).tz_localize(None).normalize() <= d
                < pd.Timestamp(hi).tz_localize(None).normalize()]
        res[s] = {"days": len(days), "full_rth_days": int(x.day.loc[days, "full_rth"].sum()),
                  "prior_day_vol_regime": dict(Counter(vol_regime_labels(x, days)))}
    return res


def stage_structure(frames, explain_at) -> dict:
    res = {}
    for s, (df, lo, hi, x) in frames.items():
        verdicts, regimes, sweeps, fvg, ob, reasons, n = Counter(), Counter(), 0, 0, 0, Counter(), 0
        for d in x.day.index:
            t = pd.Timestamp(d).tz_localize("America/New_York") + pd.Timedelta(hours=10)
            t = t.tz_convert("UTC")
            if not (lo <= t < hi) or not x.day.loc[d, "full_rth"]:
                continue
            r = explain_at(df, t)
            n += 1
            verdicts[r.verdict] += 1
            regimes[r.regime] += 1
            sweeps += int(bool(r.liquidity.get("swept_and_reclaimed")))
            fvg += int((r.fvg or {}).get("active", 0) > 0)
            ob += int(bool((r.order_block or {}).get("active")))
            reasons.update(r.no_trade)
            assert r.authorizes_trade is False
        res[s] = {"snapshots_10am_et": n, "verdicts": dict(verdicts), "regimes": dict(regimes),
                  "with_liquidity_sweep": sweeps, "with_active_fvg": fvg, "with_active_order_block": ob,
                  "no_trade_reasons": dict(reasons)}
    return res


def stage_backtest(out: Path, run_dir: Path) -> dict:
    env = {**os.environ, "PHASE_N_OUT": str(run_dir), "PYTHONIOENCODING": "utf-8"}
    p = subprocess.run([sys.executable, str(HERE / "tools" / "jv2_mnq_runs.py")], env=env, capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    (out / "backtest_console.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    if p.returncode != 0:
        raise StageFailed(f"jv2_mnq_runs.py exit {p.returncode}")
    return {"results_sha256": sha_bytes((run_dir / "jv2_results.json").read_bytes()),
            "trade_files": len(list(run_dir.glob("trades_*.csv")))}


def stage_reproduce(run_dir: Path, published_run: Path) -> dict:
    new = json.loads((run_dir / "jv2_results.json").read_text(encoding="utf-8"))
    old = json.loads((published_run / "jv2_results.json").read_text(encoding="utf-8"))
    mism = diff({k: old[k] for k in ("code_sha256", "pass_rule", "hypotheses")},
                {k: new[k] for k in ("code_sha256", "pass_rule", "hypotheses")})
    data = {s: (old["samples"][s]["sha256"], new["samples"][s]["sha256"]) for s in SAMPLES}
    mism += [f"samples.{s}.sha256" for s, (o, n) in data.items() if o != n]
    files = {}
    for f in sorted(published_run.glob("trades_*.csv")):
        o, n = sha_bytes(f.read_bytes()), sha_bytes((run_dir / f.name).read_bytes())
        files[f.name] = o == n
        if o != n:
            mism.append(f"file:{f.name}")
    verdicts = {h: v["verdict"].split(" ")[0] for h, v in new["hypotheses"].items()}
    # a code hash that differs only because the checkout converted LF to CRLF (git core.autocrlf on Windows) is
    # still a mismatch, but the reason is named so the fix (an LF checkout) is obvious
    crlf = sorted(k.split("code_sha256.", 1)[1] for k in mism if k.startswith(".code_sha256.")
                  and (HERE / k.split("code_sha256.", 1)[1]).is_file()
                  and b"\r\n" in (HERE / k.split("code_sha256.", 1)[1]).read_bytes())
    out = {"mismatches": mism[:50], "mismatch_count": len(mism), "trade_files_identical": sum(files.values()),
           "trade_files": len(files), "verdicts": verdicts}
    if crlf:
        out["crlf_checkout"] = crlf
    if mism:
        out["_status"] = "FAILED"
    return out


def stage_review(out: Path, run_dir: Path, registration: str) -> dict:
    p = subprocess.run([sys.executable, str(HERE / "tools" / "jv2_mnq_review.py"), str(run_dir), registration],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    (out / "review_console.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    rv = json.loads((run_dir / "independent_review.json").read_text(encoding="utf-8"))
    res = {"exit_code": p.returncode, "checks": {k: v.get("ok") for k, v in rv["checks"].items()},
           "review_sha256": sha_bytes((run_dir / "independent_review.json").read_bytes())}
    if p.returncode != 0:
        res["_status"] = "REJECTED"
    return res


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--published-run", required=True, type=Path)
    ap.add_argument("--registration", required=True)
    a = ap.parse_args(argv)
    if a.out.exists():
        raise SystemExit(f"{a.out} exists; results are never overwritten")
    a.out.mkdir(parents=True)
    os.environ["PHASE_N_OUT"] = str(a.out / "phase_n_scratch")  # phase_n_runs creates this on import; keep it in out
    import phase_n_runs as pn
    from nasdaq_trader.intelligence.setup import explain_at
    from nasdaq_trader.research.breakdown import h19_window_diagnostics, vol_regime_labels
    from nasdaq_trader.research.hypotheses import Ctx

    cyc, frames = Cycle(a.out), {}
    t0 = time.time()
    status, error = "COMPLETED", None
    run_dir = a.out / "run"
    try:
        def validate():
            f, res = load_frames(pn, Ctx, h19_window_diagnostics)
            frames.update(f)
            return res
        cyc.stage("validate_data", validate, {"samples": list(SAMPLES), "warmup_days": 40})
        cyc.stage("regime", lambda: stage_regime(frames, vol_regime_labels),
                  {"source": "Ctx day table (causal, shifted one day)"})
        cyc.stage("structure_ict", lambda: stage_structure(frames, explain_at),
                  {"time": "10:00 ET each full RTH day", "advisory_only": True})
        cyc.stage("backtest", lambda: stage_backtest(a.out, run_dir),
                  {"tool": "tools/jv2_mnq_runs.py", "hypotheses": "H15-H19 (frozen)"})
        cyc.stage("reproduce", lambda: stage_reproduce(run_dir, a.published_run),
                  {"published_run": a.published_run.name})
        cyc.stage("independent_review", lambda: stage_review(a.out, run_dir, a.registration),
                  {"reviewer": "tools/jv2_mnq_review.py (separate process)", "registration_commit": a.registration})

        def publish():
            rep = {"cycle": "MNQ research cycle (Phase Q4)", "published_utc": now(),
                   "stages": [{k: r[k] for k in ("id", "stage", "status", "started_utc", "finished_utc",
                                                 "outputs_sha256")} for r in cyc.records],
                   "statement": "Research only. H15-H19 remain REJECTED; nothing here authorizes paper or live trading."}
            (a.out / "cycle_report.json").write_text(json.dumps(rep, indent=1), encoding="utf-8")
            return {"report_sha256": sha_bytes((a.out / "cycle_report.json").read_bytes())}
        cyc.stage("publish", publish, {"requires": ["reproduce OK", "independent_review OK"]})
    except StageFailed as e:
        status, error = "FAILED", str(e)
    summary = {"status": status, "error": error, "stages": [(r["stage"], r["status"]) for r in cyc.records],
               "seconds": round(time.time() - t0, 1)}
    (a.out / "cycle_summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(json.dumps(summary, indent=1))
    return 0 if status == "COMPLETED" else 1


if __name__ == "__main__":
    sys.exit(main())
