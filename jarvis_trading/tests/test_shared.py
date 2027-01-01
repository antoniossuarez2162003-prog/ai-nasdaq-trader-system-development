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
              "n/a (not computable from the captured funding)", "MNQ has no resident worker processes"):
        assert s in page, s
    assert "0 online" in page                             # counted from reported health only
    assert not re.search(r"(?i)online, (idle|busy)|\blive now\b|\bconnected to (kraken|broker)\b", page)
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


# ------------------------------------------------------------------------------------------------ Phase Q
def phase_q_kraken():
    w = lambda n, h, **k: {"name": n, "role": n.split("-", 1)[1], "health": h, "resident": False,  # noqa: E731
                           "last_started_utc": "2027-01-01T03:47:01+00:00", "last_stopped_utc": None,
                           "last_health_check_utc": "2027-01-01T03:47:01+00:00", "health_checks_passed": True,
                           "completed": 2, "failed": 0, "reviews": 0, "last_error": None, **k}
    row = lambda t, st, **k: {"id": t + "-id", "type": t, "state": st, "worker": "kraken-backtest",  # noqa: E731
                              "reviewer": "kraken-audit", "attempts": 1, "updated_utc": "2027-01-01T03:48:00+00:00",
                              "error": None, "review_reason": None, **k}
    return kraken_doc(
        workers=[w("kraken-audit", "ONLINE_IDLE"), w("kraken-backtest", "ONLINE_BUSY"),
                 w("kraken-funding", "OFFLINE", last_stopped_utc="2027-01-01T03:48:09+00:00"),
                 w("kraken-risk", "UNHEALTHY", health_checks_passed=False),
                 w("kraken-strategy", "CRASHED"), w("kraken-supervisor", "NEVER_RAN")],
        tasks={"counts": {"QUEUED": 1, "APPROVED": 3, "REJECTED": 1, "BLOCKED": 1}, "completed": 3,
               "queue": [row("paper_update", "QUEUED")], "review_queue": [row("backtest", "UNDER_REVIEW")],
               "failed_assignments": [row("validate_data", "BLOCKED", error="stale feed: 61.0 h old")],
               "rejected_reviews": [row("risk_review", "REJECTED", review_reason="leverage above policy")],
               "escalations": [{"task_id": "x", "task_type": "validate_data", "state": "BLOCKED",
                                "reason": "stale feed: 61.0 h old", "at_utc": "2027-01-01T03:48:05+00:00"}]})


def test_dashboard_distinguishes_every_worker_state_and_task_queue():
    doc = phase_q_kraken()
    page = dashboard.render({"kraken": doc, "nasdaq": nasdaq_doc()}, now=NOW + timedelta(hours=10))
    for s in ("online, idle", "online, busy", "offline (not running)", "failed health check",
              "crashed (heartbeat lost)", "never ran", "Pending and running (1)", "Review queue (1)",
              "Failed or blocked assignments (1)", "Rejected reviews (1)", "leverage above policy",
              "Escalations to the owner (1)", "stale feed: 61.0 h old", "All registered workers (6)",
              "Failed assignments and rejected reviews (2)", "6 registered · 2 online · 2 failed", "failing",
              "2 worker(s) unhealthy or crashed", "<td>2</td>"):
        assert s in page, s
    s = contract.worker_summary(doc)
    assert (s["online"], s["failed"], s["resident_processes"]) == (2, 2, 0)


def test_department_health_levels_follow_the_document():
    assert contract.department_health(kraken_doc(data={"kind": "REAL", "issues": []}), NOW)[0] == "good"
    assert contract.department_health(kraken_doc(), NOW)[0] == "warning"                 # data issue reported
    assert contract.department_health(kraken_doc(emergency_stop={"engaged": True}), NOW)[0] == "critical"
    assert contract.department_health(phase_q_kraken(), NOW)[0] == "critical"
    old = kraken_doc(data={"kind": "REAL", "issues": []}, generated_utc=(NOW - timedelta(hours=30)).isoformat())
    assert contract.department_health(old, NOW) == ("warning", ["status older than 26 h"])
    feed = kraken_doc(data={"kind": "REAL", "issues": [], "symbols": {"PF_XBTUSD": {"data_age_hours": 755.6}}})
    assert contract.department_health(feed, NOW) == ("warning", ["PF_XBTUSD market data 755.6 h old (limit 48 h)"])


def test_nasdaq_view_shows_research_cycle_and_failed_stage():
    d = nasdaq_doc()
    d["research_cycle"] = {"status": "FAILED", "error": "reproduce: FAILED", "stages": [
        {"id": "a" * 36, "stage": "validate_data", "status": "OK", "started_utc": "s", "finished_utc": "f"},
        {"id": "b" * 36, "stage": "reproduce", "status": "FAILED", "started_utc": "s", "finished_utc": "f"}]}
    page = dashboard.render({"nasdaq": d}, now=NOW)
    for s in ("Research cycle (staged, independently reviewed)", "validate_data", "reproduce: FAILED",
              "last research cycle FAILED", "Risk engine"):
        assert s in page, s
    assert "No research cycle has been recorded" in dashboard.render({"nasdaq": nasdaq_doc()}, now=NOW)


def test_failed_last_job_is_shown_and_lowers_health():
    d = kraken_doc(data={"kind": "REAL", "issues": []},
                   last_job={"run_id": "r1", "exit_code": 1, "error": "LedgerError: x", "finished_utc": NOW.isoformat()})
    assert contract.department_health(d, NOW) == ("warning", ["last job exit 1: LedgerError: x"])
    page = dashboard.render({"kraken": d}, now=NOW)
    assert "exit 1" in page and "LedgerError: x" in page
    ok = kraken_doc(last_job={"run_id": "r2", "exit_code": 0, "error": None, "finished_utc": NOW.isoformat()})
    assert "completed (exit 0)" in dashboard.render({"kraken": ok}, now=NOW)


def test_funding_z_shows_value_or_the_departments_reason():
    d = kraken_doc(funding={"PF_XBTUSD": {"latest_annualised": 0.1, "latest_utc": "2027-01-01T01:00:00+00:00",
                                          "z_decision_utc": "2027-01-01T00:00:00+00:00", "z_at_last_decision": 1.234,
                                          "z_note": None},
                            "PF_ETHUSD": {"latest_annualised": 0.1, "latest_utc": "2027-01-01T01:00:00+00:00",
                                          "z_decision_utc": "2027-01-01T00:00:00+00:00", "z_at_last_decision": None,
                                          "z_note": "30-day baseline has a day with fewer than 20 funding records"}})
    page = dashboard.render({"kraken": d}, now=NOW)
    assert "1.23" in page and "n/a (30-day baseline has a day with fewer than 20 funding records)" in page
    assert "funding data stale" not in page
