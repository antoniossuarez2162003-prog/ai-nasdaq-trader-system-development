"""MNQ status document: real fields only, no fake workers or paper, holdout shown locked."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("mnq_status", ROOT / "tools" / "mnq_status.py")
ms = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ms)


def test_status_without_data_is_honest():
    d = ms.build(None, None)
    assert d["schema"] == "trading_status/v1" and d["department"] == "nasdaq"
    assert d["workers"] == [] and "no resident worker" in d["workers_note"]
    assert d["paper"] is None and d["readiness"]["live_trading"] == "PROHIBITED"
    assert d["data"]["holdout"]["locked"] is True
    assert all(x["present"] is False and x["sha256"] is None for x in d["data"]["datasets"])
    assert d["emergency_stop"]["engaged"] is None


def test_status_reads_jv2_run(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    (run / "jv2_results.json").write_text(json.dumps({"hypotheses": {
        "H15": {"verdict": "REJECTED - x"}, "H16": {"verdict": "CANDIDATE - y"}}}))
    (run / "independent_review.json").write_text(json.dumps({
        "review_outcome": "RUN ACCEPTED AS VALID EVIDENCE", "checks": {"a": {"ok": True}}}))
    d = ms.build(None, run)
    jv2 = d["research"][1]
    assert jv2["verdicts"] == {"H15": "REJECTED", "H16": "CANDIDATE"} and jv2["candidates"] == 1
    assert d["readiness"]["candidate_strategies"] == 1 and d["readiness"]["paper_approved"] is False
    assert d["audits"] == [{"study_id": "JV2_H15_H19", "passed": True}]


def test_status_reads_research_cycle_from_its_own_log(tmp_path):
    import sys
    sys.path.insert(0, str(ROOT / "tools"))
    import mnq_research_cycle as mc
    cyc = mc.Cycle(tmp_path)
    cyc.stage("validate_data", lambda: {"N_SAMPLE_2025": {"window": ["a", "b"], "checks": {"utc": True},
                                                           "partial_session_dates": 17}}, {})
    try:
        cyc.stage("reproduce", lambda: {"_status": "FAILED"}, {})
    except mc.StageFailed:
        pass
    (tmp_path / "cycle_summary.json").write_text(json.dumps({"status": "FAILED", "error": "reproduce: FAILED"}))
    d = ms.build(None, None, cycle=tmp_path)
    rc = d["research_cycle"]
    assert rc["status"] == "FAILED" and [s["stage"] for s in rc["stages"]] == ["validate_data", "reproduce"]
    assert rc["data_checked"]["N_SAMPLE_2025"]["partial_session_dates"] == 17
    assert ms.build(None, None, cycle=tmp_path / "nope")["research_cycle"]["status"] == "MISSING"
    assert ms.build(None, None)["research_cycle"] is None
