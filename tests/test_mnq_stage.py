"""tools/mnq_stage.py: the per-stage entry point the Research HQ NASDAQ workers run. Exit codes and result.json."""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

TOOL = Path(__file__).resolve().parent.parent / "tools" / "mnq_stage.py"


def run(*args, env=None):
    e = {k: v for k, v in os.environ.items() if k != "PHASE_N_ROOT"}
    return subprocess.run([sys.executable, str(TOOL), *args], capture_output=True, text=True, env={**e, **(env or {})})


def test_collect_reports_new_owner_exports_without_touching_them(tmp_path):
    inbox = tmp_path / "exports"
    inbox.mkdir()
    f = inbox / "MNQH27_1m.csv"
    f.write_bytes(b"ts,open\n")
    before = f.stat().st_mtime_ns
    p = run("collect", "--out", str(tmp_path / "o1"), "--inbox", str(inbox), "--known", str(tmp_path / "k.json"))
    assert p.returncode == 0
    r = json.loads((tmp_path / "o1" / "result.json").read_text())
    assert r["status"] == "OK" and r["result"]["new_files"][0]["sha256"] == hashlib.sha256(b"ts,open\n").hexdigest()
    assert "NOT used until validated" in r["result"]["note"]
    assert f.stat().st_mtime_ns == before and f.read_bytes() == b"ts,open\n"
    (tmp_path / "k.json").write_text(json.dumps({"MNQH27_1m.csv": r["result"]["new_files"][0]["sha256"]}))
    run("collect", "--out", str(tmp_path / "o2"), "--inbox", str(inbox), "--known", str(tmp_path / "k.json"))
    assert json.loads((tmp_path / "o2" / "result.json").read_text())["result"]["new_files"] == []


def test_collect_without_export_folder_is_ok_and_says_so(tmp_path):
    p = run("collect", "--out", str(tmp_path / "o"), "--inbox", str(tmp_path / "missing"))
    assert p.returncode == 0
    assert "no free MNQ feed" in json.loads((tmp_path / "o" / "result.json").read_text())["result"]["note"]


def test_data_stages_blocked_when_data_unavailable(tmp_path):
    for stage in ("validate", "context", "backtest"):
        p = run(stage, "--out", str(tmp_path / stage))
        assert p.returncode == 3, p.stdout + p.stderr
        r = json.loads((tmp_path / stage / "result.json").read_text())
        assert r["status"] == "BLOCKED" and "MNQ data unavailable" in r["reason"]
    p = run("validate", "--out", str(tmp_path / "v2"), env={"PHASE_N_ROOT": str(tmp_path / "nope")})
    assert p.returncode == 3


def test_review_rejects_missing_run(tmp_path):
    p = run("review", "--out", str(tmp_path / "r"), "--run", str(tmp_path / "norun"), "--registration", "60c138a")
    assert p.returncode == 2
    assert json.loads((tmp_path / "r" / "result.json").read_text())["status"] == "REJECTED"


def test_reproduce_names_crlf_checkout_as_the_cause(tmp_path, monkeypatch):
    # found in the first real PC run: a Windows clone with core.autocrlf=true changed four registered code hashes
    sys.path.insert(0, str(TOOL.parent))
    import mnq_research_cycle as mc
    repo = tmp_path / "repo"
    (repo / "tools").mkdir(parents=True)
    (repo / "tools" / "jv2_mnq_runs.py").write_bytes(b"x = 1\r\ny = 2\r\n")
    monkeypatch.setattr(mc, "HERE", repo)
    base = {"pass_rule": "r", "hypotheses": {"H15": {"verdict": "REJECTED (p)"}},
            "samples": {s: {"sha256": "same"} for s in mc.SAMPLES}}
    for d, code in (("pub", "lf"), ("new", "crlf")):
        (tmp_path / d).mkdir()
        (tmp_path / d / "jv2_results.json").write_text(json.dumps({**base, "code_sha256": {"tools/jv2_mnq_runs.py": code}}))
    r = mc.stage_reproduce(tmp_path / "new", tmp_path / "pub")
    assert r["_status"] == "FAILED"                              # still a mismatch: the check is not relaxed
    assert r["crlf_checkout"] == ["tools/jv2_mnq_runs.py"]
