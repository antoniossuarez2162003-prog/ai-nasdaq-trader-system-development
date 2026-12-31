"""Shared JARVIS trading layer: contract, bridge, local advisors, Command Centre."""
import copy
import io
import json
import re
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from jarvis_trading import advisors, bridge, contract, dashboard

NOW = datetime(2026, 12, 31, 18, 0, tzinfo=timezone.utc)
PKG = Path(__file__).resolve().parent.parent


def kraken_doc(**over):
    d = {"schema": "trading_status/v1", "department": "kraken", "name": "KRAKEN PERPETUALS",
         "generated_utc": "2026-12-31T17:48:05+00:00",
         "mode": "SIMULATION ONLY - public market data, simulated fills, no exchange account",
         "engine": {"package": "kraken_perps", "simulation_only": True},
         "emergency_stop": {"engaged": False},
         "risk": {"policy": {"max_leverage": 1.0, "daily_loss_limit": 0.02, "max_drawdown_limit": 0.1,
                             "allowed_symbols": ["PF_XBTUSD"], "allow_liquidations": False}, "policy_sha256": "ab" * 32},
         "workers": [{"name": "kraken-audit", "role": "audit", "health": "NEVER_RAN", "last_heartbeat_utc": None,
                      "note": "runs only during scheduled jobs; not a resident process"},
                     {"name": "kraken-market-data", "role": "market_data", "health": "IDLE_RECENT",
                      "last_heartbeat_utc": "2026-12-31T17:48:05+00:00", "note": "x"}],
         "tasks": {"counts": {"QUEUED": 0, "APPROVED": 3}},
         "data": {"kind": "REAL public market data (Kraken Futures)", "symbols": {}, "issues": ["PF_XBTUSD: 4 breaks"]},
         "capture": {"days_captured": 15, "usb_verified_days": 15},
         "funding": {"PF_XBTUSD": {"latest_annualised": 0.158, "latest_utc": "2026-12-31T01:00+00:00",
                                   "z_at_next_decision": None}},
         "paper": [{"id": "BENCH_XBT", "label": "BENCHMARK (not a strategy)", "equity": 9797.31,
                    "return_since_start": -0.0203, "max_drawdown": 0.0265, "fees": 4.9, "funding": 0.21,
                    "max_leverage_used": 0.5, "killed": True, "kill_reason": "DAILY_LOSS_LIMIT 2.0%",
                    "equity_daily": [[1797465600000 + i * 86400000, 9797.31 + i] for i in range(5)]}],
         "research": [{"study_id": "S2", "verdicts": {"A": "REJECTED", "B": "REJECTED"}, "audit_passed": True}]}
    d.update(over)
    return d


def nasdaq_doc():
    return {"schema": "trading_status/v1", "department": "nasdaq", "name": "AI NASDAQ TRADER",
            "generated_utc": "2026-12-31T17:59:00+00:00", "mode": "RESEARCH AND SIMULATION ONLY",
            "engine": {"package": "nasdaq_trader", "simulation_only": True},
            "emergency_stop": {"engaged": None, "note": "per process; none running"}, "workers": [],
            "workers_note": "MNQ has no resident worker processes",
            "data": {"kind": "REAL historical MNQ 1-minute exports", "datasets": [],
                     "holdout": {"start_utc": "2026-11-22", "end_utc": "2026-12-19", "locked": True, "guard": "g"},
                     "forward_feed": {"connected": False, "note": "needs export"}},
            "paper": None, "paper_note": "no MNQ paper session", "research": [
                {"study_id": "JV2", "verdicts": {"H15": "REJECTED"}, "review": "RUN ACCEPTED AS VALID EVIDENCE"}],
            "readiness": {"candidate_strategies": 0, "paper_approved": False, "live_approved": False,
                          "live_trading": "PROHIBITED"}}


# ------------------------------------------------------------------------------------------------ contract
def test_contract_accepts_valid_and_rejects_live_or_unlabelled():
    assert contract.problems(kraken_doc()) == []
    assert contract.problems(nasdaq_doc()) == []
    assert any("simulation_only" in p for p in contract.problems(kraken_doc(engine={"simulation_only": False})))
    assert any("SIMULATION or RESEARCH" in p for p in contract.problems(kraken_doc(mode="LIVE")))
    assert any("data.kind" in p for p in contract.problems(kraken_doc(data={})))
    assert any("unknown department" in p for p in contract.problems(kraken_doc(department="x")))
    assert any("timezone" in p for p in contract.problems(kraken_doc(generated_utc="2026-12-31T00:00:00")))
    with pytest.raises(contract.ContractError):
        contract.validate({"schema": "trading_status/v1"})


def test_worker_summary_counts_no_resident_processes():
    s = contract.worker_summary(kraken_doc())
    assert s["total"] == 2 and s["resident_processes"] == 0 and s["by_health"] == {"NEVER_RAN": 1, "IDLE_RECENT": 1}


# ------------------------------------------------------------------------------------------------ bridge
class FakeStore:
    """Same transition table and call signatures as jarvis.core.task_store.TaskStore (checked on the PC)."""
    ALLOWED = {"pending": {"ready", "blocked", "cancelled"}, "ready": {"running", "blocked", "cancelled"},
               "running": {"succeeded", "failed", "blocked", "quarantined", "cancelled"},
               "failed": {"pending", "quarantined", "blocked"}, "blocked": {"pending", "cancelled"},
               "quarantined": set(), "succeeded": set(), "cancelled": set()}

    def __init__(self):
        self.t, self.ev = {}, []

    def create_task(self, task_type, payload=None, *, priority=100, max_attempts=3, dependencies=None,
                    objective_id=None, assigned_agent=None, title=None):
        json.dumps(payload)
        i = str(uuid.uuid4())
        self.t[i] = {"id": i, "task_type": task_type, "payload": payload, "status": "pending", "title": title,
                     "objective_id": objective_id, "assigned_agent": assigned_agent, "claimed_by": None}
        return i

    def transition(self, i, target, *, result=None, reason=None):
        cur = self.t[i]["status"]
        if target not in self.ALLOWED[cur]:
            raise ValueError(f"invalid transition: {cur} -> {target}")
        self.t[i]["status"] = target
        self.ev.append((i, cur, target))

    def finish(self, i, *, result=None):
        self.transition(i, "succeeded", result=result)
        self.t[i]["result"] = result

    def get_task(self, i):
        return dict(self.t[i])

    def list_tasks(self, *, status=None, objective_id=None, limit=200):
        return [dict(v) for v in self.t.values() if (objective_id is None or v["objective_id"] == objective_id)][:limit]


def test_bridge_mirrors_once_and_is_idempotent():
    st = FakeStore()
    other = st.create_task("jarvis.other", {"x": 1}, objective_id="trading:kraken")   # not ours: never touched
    b = bridge.JarvisTaskBridge(st)
    tid, created = b.report(kraken_doc())
    assert created and st.t[tid]["status"] == "succeeded" and st.t[tid]["task_type"] == "trading.status_report"
    assert st.t[tid]["result"]["orders_placed"] == 0 and st.t[tid]["payload"]["advisory_only"] is True
    assert st.t[tid]["payload"]["paper"][0]["kind"] == "SIMULATED"
    again, created2 = b.report(kraken_doc())
    assert again == tid and not created2 and len(b.history("kraken")) == 1
    assert st.t[other]["status"] == "pending"
    tid2, c3 = b.report(kraken_doc(generated_utc="2027-01-01T03:47:00+00:00"))
    assert c3 and tid2 != tid


def test_bridge_refuses_invalid_docs_and_never_takes_over_claimed_tasks():
    st = FakeStore()
    with pytest.raises(contract.ContractError):
        bridge.JarvisTaskBridge(st).report(kraken_doc(engine={"simulation_only": False}))
    assert st.t == {}

    class Racing(FakeStore):
        def transition(self, i, target, **kw):
            super().transition(i, target, **kw)
            if target == "ready":
                self.t[i]["claimed_by"] = "jarvis-worker"   # a JARVIS worker grabbed it
    r = Racing()
    with pytest.raises(RuntimeError, match="taken over"):
        bridge.JarvisTaskBridge(r).report(kraken_doc())
    assert all(v["status"] == "ready" for v in r.t.values())


# ------------------------------------------------------------------------------------------------ advisors
class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_advisor_local_only_redacts_and_never_approves():
    seen = {}

    def opener(req, timeout):
        seen["url"], seen["body"] = req.full_url, json.loads(req.data)
        return _Resp(json.dumps({"response": " fine "}).encode())
    n = advisors.ollama_note("mail me at someone@example.com, file C:\\Users\\bob\\x.txt", opener=opener)
    assert n.status == "OK" and n.text == "fine" and n.is_approval is False
    assert seen["url"] == "http://127.0.0.1:11434/api/generate"
    assert "@example.com" not in seen["body"]["prompt"] and "bob" not in seen["body"]["prompt"]
    r = advisors.ollama_note("x", url="https://api.example.com", opener=opener)
    assert r.status == "REFUSED"
    with pytest.raises(advisors.ApprovalRefused):
        advisors.as_approval(n)
    assert advisors.compare(n, n) == {"both_ok": True, "identical_text": True, "approval": False,
                                      "needs_human_review": True}


def test_advisor_unreachable_is_reported_not_invented():
    def opener(req, timeout):
        raise OSError("connection refused")
    n = advisors.ollama_note("x", opener=opener)
    assert n.status == "UNAVAILABLE" and "unreachable" in n.text


def test_status_prompt_has_no_paths_or_secrets():
    p = advisors.status_prompt(kraken_doc())
    assert "SIMULATION-ONLY" in p and "BENCH_XBT" in p and "policy_sha256" not in p


# ------------------------------------------------------------------------------------------------ dashboard
def test_dashboard_shows_real_and_simulated_labels_and_no_fake_online():
    page = dashboard.render({"kraken": kraken_doc(), "nasdaq": nasdaq_doc()}, now=NOW)
    for s in ("Global overview", "AI NASDAQ TRADER", "KRAKEN PERPETUALS", "No live trading", "SIMULATED", "REAL",
              "0 resident", "not a resident process", "latched: DAILY_LOSS_LIMIT 2.0%", "PROHIBITED", "locked",
              "n/a (funding data stale)", "MNQ has no resident worker processes"):
        assert s in page, s
    assert not re.search(r"(?i)\bonline\b|\blive now\b|\bconnected to (kraken|broker)\b", page)
    assert "http://" not in page and "https://" not in page          # no external resources
    assert 'name="viewport"' in page


def test_dashboard_flags_stale_and_missing_and_engaged_stop():
    old = kraken_doc(generated_utc=(NOW - timedelta(hours=40)).isoformat(), emergency_stop={"engaged": True})
    page = dashboard.render({"kraken": old}, now=NOW, errors={"nasdaq": "status file not found: n.json"})
    assert "stale" in page.lower() and "EMERGENCY STOP ENGAGED" in page and "status file not found" in page


def test_dashboard_escapes_document_text():
    d = kraken_doc()
    d["data"]["issues"] = ["<script>alert(1)</script>"]
    page = dashboard.render({"kraken": d}, now=NOW)
    assert "<script>alert(1)</script>" not in page and "&lt;script&gt;" in page


def test_equity_chart_only_from_document_points():
    d = kraken_doc()
    page = dashboard.render({"kraken": d}, now=NOW)
    assert page.count('class="hit"') == 5
    d2 = copy.deepcopy(d)
    d2["paper"][0]["equity_daily"] = []
    assert "No simulated equity points yet" in dashboard.render({"kraken": d2}, now=NOW)


# ------------------------------------------------------------------------------------------------ isolation
def test_shared_layer_imports_no_department_and_no_order_paths():
    src = "\n".join(p.read_text() for p in (PKG / "src").rglob("*.py"))
    assert not re.search(r"^\s*(from|import)\s+(kraken_perps|nasdaq_trader|jarvis)\b", src, re.M)
    for w in ("authorize(", "place_order", "sendorder", "submit_order", "api_key", "apikey"):
        assert w not in src.lower(), w
