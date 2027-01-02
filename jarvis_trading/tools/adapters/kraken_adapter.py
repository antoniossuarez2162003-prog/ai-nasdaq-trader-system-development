"""HQ adapter for the Kraken department (standard library only; run with the Kraken department's own Python).

  kraken_adapter.py integrity --capture <root> [--mirror <dir>] --max-age-h 48 --out <dir>
  kraken_adapter.py collect   --kraken <kraken_perps dir> --capture <root> [--mirror <dir>] --out <dir>
  kraken_adapter.py daily     --kraken <dir> --capture <root> --state <dir> --status-out <json> [--mirror] [--jarvis-db]
                              --out <dir>
  kraken_adapter.py repro     --kraken <dir> --capture <root> --data <study data root> --published <json> --out <dir>

It calls the department's own tools unchanged and translates their outcome for the HQ: writes <out>/result.json and
exits 0 (OK), 3 (BLOCKED: data missing, stale or corrupt), 75 (TRANSIENT, for example a network interruption; the HQ
retries) or 1 (FAILED). Public market data only: no keys, no account, no order endpoints.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def write(out: Path, status: str, reason, result: dict) -> int:
    (out / "result.json").write_text(json.dumps({"status": status, "reason": reason, "result": result}, indent=1),
                                     encoding="utf-8")
    print(status, reason or "")
    return {"OK": 0, "BLOCKED": 3, "TRANSIENT": 75}.get(status, 1)


def integrity(a) -> int:
    data = a.capture / "data"
    if not data.is_dir():
        return write(a.out, "BLOCKED", f"capture folder missing: {data.name}", {})
    days, problems, incomplete = {}, [], []
    for day in sorted(p for p in data.iterdir() if p.is_dir()):
        done = day / "DONE.json"
        if not done.exists():
            incomplete.append(day.name)
            continue
        dj = json.loads(done.read_text())
        parts = bad = 0
        for run in sorted(p for p in day.iterdir() if p.is_dir()):
            m = run / "manifest.json"
            if not m.exists():
                continue
            if run.name in dj.get("runs", {}) and dj["runs"][run.name] != sha(m):
                problems.append(f"{day.name}/{run.name}: manifest differs from DONE.json")
            for part in json.loads(m.read_text())["parts"]:
                parts += 1
                f = run / part["file"]
                if not f.exists() or f.stat().st_size != part["bytes"] or sha(f) != part["sha256"]:
                    bad += 1
                    problems.append(f"{day.name}/{run.name}/{part['file']}: hash or size mismatch")
        mir = None
        if a.mirror:
            md = a.mirror / "data" / day.name
            mir = (md / "MIRROR_VERIFIED.json").exists() if a.mirror.exists() else None
        days[day.name] = {"parts": parts, "bad_parts": bad, "mirror_verified": mir}
    if not days:
        return write(a.out, "BLOCKED", "no completed capture day", {"incomplete_days": incomplete})
    last = max(days)
    age_h = (datetime.now(timezone.utc) - datetime.fromisoformat(last).replace(tzinfo=timezone.utc)
             - timedelta(days=1)).total_seconds() / 3600
    res = {"days": len(days), "first_day": min(days), "last_day": last, "data_age_hours": round(age_h, 1),
           "parts": sum(d["parts"] for d in days.values()), "bad_parts": sum(d["bad_parts"] for d in days.values()),
           "incomplete_days": incomplete, "problems": problems[:50],
           "mirror": ("not reachable" if a.mirror and not a.mirror.exists() else
                      {"verified_days": sum(1 for d in days.values() if d["mirror_verified"])} if a.mirror else None)}
    if problems:
        return write(a.out, "BLOCKED", f"{len(problems)} integrity problem(s) in captured data", res)
    if age_h > a.max_age_h:
        return write(a.out, "BLOCKED", f"captured data is stale: last complete day {last} is {age_h:.0f} h old", res)
    return write(a.out, "OK", None, res)


def collect(a) -> int:
    cmd = [sys.executable, "-I", str(a.kraken / "tools" / "daily_capture.py"), "--root", str(a.capture)]
    if a.mirror and a.mirror.exists():
        cmd += ["--mirror", str(a.mirror)]
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    (a.out / "capture_console.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    m = re.search(r"end: failures=(\d+) requests=(\d+)", p.stdout)
    res = {"exit_code": p.returncode, "failures": int(m.group(1)) if m else None,
           "requests": int(m.group(2)) if m else None, "mirror_used": "--mirror" in cmd,
           "log_tail": (p.stdout + p.stderr).splitlines()[-6:]}
    if p.returncode == 0:
        return write(a.out, "OK", None, res)
    return write(a.out, "TRANSIENT", f"capture had {res['failures']} failed request(s) (network or endpoint); "
                                      "retried by the HQ", res)


def daily(a) -> int:
    cmd = [sys.executable, "-I", str(a.kraken / "tools" / "dept_daily.py"), "--data", str(a.capture / "data"),
           "--state", str(a.state), "--status-out", str(a.status_out)]
    if a.mirror:
        cmd += ["--mirror", str(a.mirror)]
    if a.jarvis_db:
        cmd += ["--jarvis-db", str(a.jarvis_db)]
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    (a.out / "dept_daily_console.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    stopped = re.findall(r"(\w+): \{'stopped': '(\w+)', 'error': ['\"](.*?)['\"]\}", p.stdout)
    st = json.loads(a.status_out.read_text(encoding="utf-8")) if a.status_out.exists() else {}
    res = {"exit_code": p.returncode, "last_job": st.get("last_job"), "status_sha256": sha(a.status_out)
           if a.status_out.exists() else None, "status_file": str(a.status_out),
           "stopped": [{"task": t, "state": s, "error": e} for t, s, e in stopped],
           "task_counts": (st.get("tasks") or {}).get("counts"),
           "paper": [{k: b.get(k) for k in ("id", "label", "equity", "killed", "kill_reason")}
                     for b in st.get("paper") or []],
           "funding": {s: {k: v.get(k) for k in ("latest_annualised", "z_at_last_decision", "z_note")}
                       for s, v in (st.get("funding") or {}).items()}}
    if p.returncode == 0 and (st.get("last_job") or {}).get("exit_code") == 0:
        return write(a.out, "OK", None, res)
    if stopped and all(s == "BLOCKED" for _, s, _ in stopped):
        return write(a.out, "BLOCKED", "; ".join(f"{t} BLOCKED: {e}" for t, _, e in stopped), res)
    why = "; ".join(f"{t} {s}: {e}" for t, s, e in stopped) or (p.stdout + p.stderr).strip()[-300:]
    return write(a.out, "FAILED", f"department daily job exit {p.returncode}: {why}", res)


def repro(a) -> int:
    state = a.out / "repro_state"
    cmp_file = a.out / "repro_comparison.json"
    cmd = [sys.executable, "-I", str(a.kraken / "tools" / "research_repro.py"), "--data", str(a.data or a.capture),
           "--state", str(state), "--published", str(a.published), "--out", str(cmp_file)]
    p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    (a.out / "repro_console.txt").write_text(p.stdout + p.stderr, encoding="utf-8")
    c = json.loads(cmp_file.read_text()) if cmp_file.exists() else {}
    res = {"exit_code": p.returncode, "reproduced": c.get("reproduced"), "mismatches": len(c.get("mismatches") or []),
           "audit_passed": c.get("audit_passed"), "eligible_for_paper": c.get("eligible_for_paper"),
           "comparison_file": str(cmp_file), "comparison_sha256": sha(cmp_file) if cmp_file.exists() else None,
           "verdicts": {k: (v.get("verdict") or {}).get("reproduced") for k, v in (c.get("comparison") or {}).items()}}
    if p.returncode == 0 and c.get("reproduced"):
        return write(a.out, "OK", None, res)
    if not c.get("completed") and "no candles" in str(c.get("error")):
        # the study data folder has no candles for the published study period: a missing input, not a result
        return write(a.out, "BLOCKED", f"study data {a.data or a.capture} has no candles for the published study "
                                       f"period (stopped at {c.get('stopped')})", res)
    return write(a.out, "FAILED", f"S2 reproduction failed (exit {p.returncode}, {res['mismatches']} mismatches)", res)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=("integrity", "collect", "daily", "repro"))
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--capture", required=True, type=Path)
    ap.add_argument("--kraken", type=Path)
    ap.add_argument("--mirror", type=Path)
    ap.add_argument("--state", type=Path)
    ap.add_argument("--status-out", type=Path)
    ap.add_argument("--jarvis-db", type=Path)
    ap.add_argument("--published", type=Path)
    ap.add_argument("--data", type=Path, help="repro: the data snapshot the published study used")
    ap.add_argument("--max-age-h", type=float, default=48.0)
    a = ap.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    return {"integrity": integrity, "collect": collect, "daily": daily, "repro": repro}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
