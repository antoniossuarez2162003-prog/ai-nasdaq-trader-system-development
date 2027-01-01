"""MNQ research cycle: stage logging, fail-stop behaviour and exact reproduction diff (no real data needed)."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import mnq_research_cycle as mc  # noqa: E402


def test_failed_or_rejected_stage_stops_the_cycle_and_is_logged(tmp_path):
    cyc = mc.Cycle(tmp_path)
    assert cyc.stage("a", lambda: {"x": 1}, {"i": 1}) == {"x": 1}
    with pytest.raises(mc.StageFailed):
        cyc.stage("b", lambda: 1 / 0, {})
    with pytest.raises(mc.StageFailed):
        cyc.stage("c", lambda: {"_status": "REJECTED", "why": "reviewer said no"}, {})
    recs = [json.loads(line) for line in (tmp_path / "stages.jsonl").read_text().splitlines()]
    assert [(r["stage"], r["status"]) for r in recs] == [("a", "OK"), ("b", "FAILED"), ("c", "REJECTED")]
    assert "ZeroDivisionError" in recs[1]["error"]
    assert len({r["id"] for r in recs}) == 3 and all(len(r["inputs_sha256"]) == 64 for r in recs)


def test_reproduction_diff_is_exact_but_ignores_runtime():
    a = {"hypotheses": {"H15": {"s": {"base": {"mean_pts": -0.94, "n": 221}}}}, "seconds": 17.3}
    b = json.loads(json.dumps(a))
    b["seconds"] = 20.1
    assert mc.diff(a, b) == []
    b["hypotheses"]["H15"]["s"]["base"]["mean_pts"] = -0.9400001
    assert mc.diff(a, b) == [".hypotheses.H15.s.base.mean_pts"]
