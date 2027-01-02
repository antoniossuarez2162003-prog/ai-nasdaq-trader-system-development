"""Test environment for the Research HQ: stub department tools with the same command lines and outputs as the real
ones (daily_capture.py, dept_daily.py, research_repro.py, mnq_stage.py, mnq_status.py). Faults are injected through
files in ``<root>/faults`` so a test can change them between runs. The real tools run on the PC (see the Phase R
report); these stubs exercise the HQ's own behaviour: scheduling, leases, retries, review, recovery."""
from __future__ import annotations

import hashlib
import json
import sys
from datetime import date, timedelta
from pathlib import Path

HQ_TOOLS = Path(__file__).resolve().parent.parent / "tools"

COMMON = r'''
import argparse, json, os, sys, time, sqlite3, hashlib
from pathlib import Path
FAULTS = Path(os.environ["HQ_TEST_FAULTS"])
def fault(name):
    f = FAULTS / name
    return f.read_text().strip() if f.exists() else None
def take(name):
    """counted fault: returns True while the counter in the file is > 0 and decrements it."""
    v = fault(name)
    if v is None or int(v) <= 0:
        return False
    (FAULTS / name).write_text(str(int(v) - 1))
    return True
def record(name):
    with open(FAULTS / "calls.log", "a") as f:
        f.write(name + "\n")
'''

CAPTURE = COMMON + r'''
ap = argparse.ArgumentParser(); ap.add_argument("--root"); ap.add_argument("--mirror"); a = ap.parse_args()
record("daily_capture" + (" mirror" if a.mirror else ""))
if take("capture_fail"):
    print("day 2027-01-01: request failed: URLError timed out"); print("end: failures=2 requests=10"); sys.exit(1)
print("end: failures=0 requests=10")
'''

DEPT_DAILY = COMMON + r'''
ap = argparse.ArgumentParser()
for k in ("--data", "--state", "--status-out", "--mirror", "--jarvis-db"): ap.add_argument(k)
a = ap.parse_args()
record("dept_daily")
st = Path(a.state); st.mkdir(parents=True, exist_ok=True)
con = sqlite3.connect(st / "ledger.sqlite")
# same column types as kraken_perps/dept/ledger.py: event times are REAL epoch seconds
con.execute("CREATE TABLE IF NOT EXISTS events(seq INTEGER PRIMARY KEY AUTOINCREMENT, at REAL NOT NULL, task_id TEXT,"
            " actor TEXT, kind TEXT, detail_json TEXT)")
con.execute("INSERT INTO events(at, task_id, actor, kind, detail_json) VALUES(?, 't-k1', 'kraken-market-data', 'state',"
            " ?)", (time.time(), json.dumps({"to": "COMPLETED"}))); con.commit(); con.close()
blocked = fault("daily_blocked"); failed = take("daily_fail")
if blocked:
    print("validate_data: {'stopped': 'BLOCKED', 'error': 'captured data is stale (52 h)'}")
if failed:
    print("FAILED: RuntimeError: simulated crash in the department job")
rc = 1 if (blocked or failed) else 0
names = ["kraken-supervisor", "kraken-market-data", "kraken-funding", "kraken-strategy", "kraken-risk",
         "kraken-backtest", "kraken-audit"]
doc = {"schema": "trading_status/v1", "department": "kraken", "name": "KRAKEN PERPETUALS",
       "generated_utc": "2027-01-01T01:47:08+00:00", "mode": "RESEARCH AND PAPER SIMULATION ONLY",
       "engine": {"package": "kraken_perps", "simulation_only": True}, "emergency_stop": {"engaged": False},
       "workers": [{"name": n, "role": n.split("-", 1)[1], "health": "OFFLINE", "online": False,
                    "last_started_utc": "2027-01-01T01:47:01+00:00", "last_stopped_utc": "2027-01-01T01:47:07+00:00",
                    "completed": 1, "failed": 0, "reviews": 0, "last_error": None} for n in names],
       "data": {"kind": "REAL public market data"}, "research": [],
       "tasks": {"counts": {"APPROVED": 6} if rc == 0 else {"APPROVED": 2, "BLOCKED": 1}},
       "paper": [{"id": "B1", "label": "benchmark", "equity": 10000.0, "killed": False, "kill_reason": None}],
       "funding": {"PF_XBTUSD": {"latest_annualised": 0.05, "z_at_last_decision": None, "z_note": "n/a"}},
       "last_job": {"run_id": "r", "exit_code": rc, "error": None, "finished_utc": "2027-01-01T01:47:08+00:00"}}
Path(a.status_out).parent.mkdir(parents=True, exist_ok=True)
Path(a.status_out).write_text(json.dumps(doc))
sys.exit(rc)
'''

REPRO = COMMON + r'''
ap = argparse.ArgumentParser()
for k in ("--data", "--state", "--published", "--out"): ap.add_argument(k)
a = ap.parse_args()
record("research_repro")
bad = fault("repro_mismatch")
if fault("repro_no_candles"):            # what the real tool writes when the data folder lacks the study period
    Path(a.out).write_text(json.dumps({"completed": False, "stopped": "S2_REPRO_Q3:backtest", "state": "FAILED",
                                       "error": "ValueError: no candles", "reproduced": False, "mismatches": []}))
    sys.exit(1)
out = {"completed": True, "reproduced": not bad, "mismatches": ["S2:PF_ETHUSD.sharpe_base"] if bad else [],
       "audit_passed": True, "eligible_for_paper": [],
       "comparison": {"S2_FZ_FADE:PF_ETHUSD": {"verdict": {"published": "REJECTED", "reproduced": "REJECTED",
                                                           "match": True}}}}
Path(a.out).write_text(json.dumps(out)); sys.exit(1 if bad else 0)
'''

MNQ_STAGE = COMMON + r'''
ap = argparse.ArgumentParser(); ap.add_argument("stage")
for k in ("--out", "--published-run", "--run", "--registration", "--inbox", "--known"): ap.add_argument(k)
a = ap.parse_args(); out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
record("mnq_stage " + a.stage)
def w(status, reason, result, rc):
    (out / "result.json").write_text(json.dumps({"status": status, "reason": reason, "result": result})); sys.exit(rc)
if a.stage in ("validate", "context", "backtest") and fault("mnq_missing"):
    w("BLOCKED", "PHASE_N_ROOT is not set or not readable: MNQ data unavailable", {}, 3)
if a.stage == "validate":
    w("OK", None, {s: {"checks": {"monotonic": True, "utc": True, "no_bar_in_locked_holdout": True}}
                   for s in ("MNQU25", "MNQZ26")}, 0)
if a.stage == "context":
    w("OK", None, {"regime": {"MNQU25": {}}, "structure_ict": {"MNQU25": {}}, "advisory_only": True}, 0)
if a.stage == "collect":
    w("OK", None, {"new_files": [], "note": "no new owner export"}, 0)
if a.stage == "backtest":
    s = fault("backtest_sleep")
    if s: time.sleep(float(s))
    rd = out / "run"; rd.mkdir(exist_ok=True); (rd / "jv2_results.json").write_text("{}")
    w("OK", None, {"backtest": {}, "reproduce": {"mismatch_count": 0, "verdicts": {"H15": "REJECTED"}},
                   "run_dir": str(rd)}, 0)
if a.stage == "review":
    if fault("review_reject"):
        w("REJECTED", "independent review rejected the run", {"checks": {"trades_match": False}}, 2)
    w("OK", None, {"checks": {"trades_match": True, "verdicts_match": True}}, 0)
'''

MNQ_STATUS = COMMON + r'''
ap = argparse.ArgumentParser()
for k in ("--root", "--jv2-run", "--cycle", "--out"): ap.add_argument(k)
a = ap.parse_args(); record("mnq_status")
doc = {"schema": "trading_status/v1", "department": "nasdaq", "name": "AI NASDAQ TRADER",
       "generated_utc": "2027-01-01T02:00:00+00:00", "mode": "RESEARCH ONLY",
       "engine": {"package": "nasdaq_trader", "simulation_only": True}, "emergency_stop": {"engaged": False},
       "workers": [], "data": {"kind": "REAL exact-contract MNQ exports"}, "research": [],
       "readiness": {"live_trading": "PROHIBITED"}}
Path(a.out).parent.mkdir(parents=True, exist_ok=True); Path(a.out).write_text(json.dumps(doc))
'''


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def write_capture_day(capture: Path, day: str, corrupt: bool = False, done: bool = True) -> None:
    d = capture / "data" / day / "run1"
    d.mkdir(parents=True, exist_ok=True)
    body = json.dumps({"day": day, "candles": [1, 2, 3]}).encode()
    (d / "part1.json").write_bytes(body)
    m = json.dumps({"parts": [{"file": "part1.json", "bytes": len(body), "sha256": sha(body)}]}).encode()
    (d / "manifest.json").write_bytes(m)
    if corrupt:
        (d / "part1.json").write_bytes(body.replace(b"3", b"4"))
    if done:
        (capture / "data" / day / "DONE.json").write_text(json.dumps({"runs": {"run1": sha(m)}}))


def make_env(root: Path, *, days_back=(1,), mirror=True, timing=None) -> dict:
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    faults = root / "faults"
    faults.mkdir(exist_ok=True)
    kd = root / "kraken_perps"
    (kd / "tools").mkdir(parents=True, exist_ok=True)
    for name, code in (("daily_capture.py", CAPTURE), ("dept_daily.py", DEPT_DAILY), ("research_repro.py", REPRO)):
        (kd / "tools" / name).write_text(code)
    nq = root / "nasdaq_repo"
    (nq / "tools").mkdir(parents=True, exist_ok=True)
    (nq / "src").mkdir(exist_ok=True)
    (nq / "tools" / "mnq_stage.py").write_text(MNQ_STAGE)
    (nq / "tools" / "mnq_status.py").write_text(MNQ_STATUS)
    pub = root / "jv2_published"
    pub.mkdir(exist_ok=True)
    (pub / "jv2_results.json").write_text("{}")
    cap = root / "capture"
    for k in days_back:
        write_capture_day(cap, (date.today() - timedelta(days=k)).isoformat())
    mir = root / "usb_mirror"
    if mirror:
        mir.mkdir(exist_ok=True)
    (root / "S2_RESULTS.json").write_text("{}")
    cfg = {
        "state_dir": str(root / "hq_state"),
        "status_out": str(root / "status" / "hq_status.json"),
        "command_centre_out": str(root / "status" / "research_hq.html"),
        "timing": timing or {"hb_interval": 0.2, "lease_s": 2.0, "hb_timeout": 1.5, "poll": 0.05, "role_grace_s": 20.0},
        "kraken": {"python": sys.executable, "kraken_dir": str(kd), "capture_root": str(cap), "mirror": str(mir),
                   "dept_state": str(root / "kraken_dept_state"), "status_out": str(root / "status" / "kraken.json"),
                   "study_data": str(cap), "published_s2": str(root / "S2_RESULTS.json"), "max_age_h": 48},
        "nasdaq": {"python": sys.executable, "repo": str(nq), "phase_n_root": str(root), "published_run": str(pub),
                   "registration": "60c138a", "status_out": str(root / "status" / "nasdaq.json"),
                   "health_import": "print('ok')"},
        "scheduled_status": {"KrakenPerpsDeptDaily": str(root / "status" / "kraken.json")},
    }
    (root / "hq_config.json").write_text(json.dumps(cfg, indent=1))
    return {"root": root, "cfg": cfg, "config": root / "hq_config.json", "faults": faults,
            "env": {"HQ_TEST_FAULTS": str(faults)}}


def calls(env) -> list[str]:
    f = env["faults"] / "calls.log"
    return f.read_text().splitlines() if f.exists() else []
