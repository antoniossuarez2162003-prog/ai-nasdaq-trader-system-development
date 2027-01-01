"""Kraken department: ledger lifecycle, workers, risk engine, emergency stop, research loop, paper engine."""
import dataclasses
import json
import math
import random
import sqlite3

import pytest

from kraken_perps.contracts import spec_from_instruments
from kraken_perps.dept import risk
from kraken_perps.dept.data import Dataset, merge_funding
from kraken_perps.dept.department import KrakenDepartment
from kraken_perps.dept.estop import EmergencyStop
from kraken_perps.dept.ledger import (APPROVED, ASSIGNED, BLOCKED, COMPLETED, FAILED, QUEUED, REJECTED, RUNNING,
                                      UNDER_REVIEW, Ledger, LedgerError)
from kraken_perps.fees import FeeSchedule
from kraken_perps.market_data import Candle, DataError, FundingRate
from kraken_perps.research import s2
from kraken_perps.research.s1 import _ms

H, D = 3_600_000, 86_400_000


class Clock:
    def __init__(self, t=1_800_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


# ------------------------------------------------------------------------------------------------ ledger
@pytest.fixture
def led():
    clk = Clock()
    lg = Ledger(":memory:", "kraken", clk)
    lg.register_worker("w-data", "market_data", ["validate_data"])
    lg.register_worker("w-audit", "audit", ["audit"])
    lg.register_worker("w-sup", "supervisor", ["publish"])
    lg.clk = clk
    return lg


def submit(lg, key="k1", payload=None, **kw):
    return lg.submit("validate_data", payload or {"a": 1}, idempotency_key=key, owner_role="market_data",
                     reviewer_role="audit", created_by="w-sup", **kw)


def test_full_lifecycle_and_events(led):
    t = submit(led)
    assert led.task(t)["state"] == QUEUED
    led.assign(t, "w-data", "w-sup")
    assert led.task(t)["state"] == ASSIGNED
    led.start(t, "w-data")
    assert led.task(t)["state"] == RUNNING
    led.complete(t, "w-data", {"ok": True})
    assert led.task(t)["state"] == COMPLETED
    led.request_review(t, "w-sup")
    assert led.task(t)["state"] == UNDER_REVIEW
    assert led.review(t, "w-audit", True, {"why": "checked"}) == APPROVED
    kinds = [(e["detail"].get("frm"), e["detail"].get("to")) for e in led.events(t) if e["kind"] == "state"]
    assert kinds == [(QUEUED, ASSIGNED), (ASSIGNED, RUNNING), (RUNNING, COMPLETED), (COMPLETED, UNDER_REVIEW),
                     (UNDER_REVIEW, APPROVED)]


def test_duplicate_submission_returns_same_task_and_conflict_raises(led):
    a = submit(led)
    assert submit(led) == a
    with pytest.raises(LedgerError, match="different payload"):
        submit(led, payload={"a": 2})
    assert sum(1 for _ in led.tasks()) == 1


def test_wrong_role_and_unassigned_worker_refused(led):
    t = submit(led)
    with pytest.raises(LedgerError, match="role"):
        led.assign(t, "w-audit", "w-sup")
    led.assign(t, "w-data", "w-sup")
    led.register_worker("w-data2", "market_data", ["validate_data"])
    with pytest.raises(LedgerError, match="assigned to"):
        led.start(t, "w-data2")


def test_worker_cannot_review_own_output_or_wrong_reviewer_role(led):
    led.register_worker("w-audit-data", "market_data", ["validate_data"])
    t = submit(led)
    led.assign(t, "w-data", "w-sup")
    led.start(t, "w-data")
    led.complete(t, "w-data", {})
    led.request_review(t, "w-sup")
    with pytest.raises(LedgerError, match="designated reviewer"):
        led.review(t, "w-data", True, {})
    with pytest.raises(LedgerError, match="designated reviewer"):
        led.review(t, "w-sup", True, {})
    assert led.review(t, "w-audit", False, {"why": "no"}) == REJECTED
    with pytest.raises(LedgerError, match="invalid transition|not UNDER_REVIEW"):
        led.review(t, "w-audit", True, {})


def test_owner_and_reviewer_role_must_differ(led):
    with pytest.raises(LedgerError):
        led.submit("validate_data", {}, idempotency_key="x", owner_role="audit", reviewer_role="audit",
                   created_by="w-sup")


def test_dependency_must_be_approved_before_assignment(led):
    a = submit(led, "a")
    b = submit(led, "b", depends_on=(a,))
    with pytest.raises(LedgerError, match="not APPROVED"):
        led.assign(b, "w-data", "w-sup")


def test_lease_expiry_retries_then_fails(led):
    t = submit(led, max_attempts=2, timeout_s=10)
    for expected in (QUEUED, FAILED):
        led.assign(t, "w-data", "w-sup")
        led.start(t, "w-data")
        led.clk.t += 11
        assert led.recover_expired() == [(t, expected)]
    assert led.task(t)["attempts"] == 2


def test_late_result_after_lease_expiry_rejected(led):
    t = submit(led, timeout_s=5)
    led.assign(t, "w-data", "w-sup")
    led.start(t, "w-data")
    led.clk.t += 6
    with pytest.raises(LedgerError, match="lease"):
        led.complete(t, "w-data", {})


def test_fail_retry_block(led):
    t = submit(led, max_attempts=3)
    led.assign(t, "w-data", "w-sup")
    led.start(t, "w-data")
    assert led.fail(t, "w-data", "transient") == QUEUED
    led.assign(t, "w-data", "w-sup")
    led.start(t, "w-data")
    assert led.fail(t, "w-data", "needs owner", block=True) == BLOCKED
    led.requeue_blocked(t, "owner")
    led.assign(t, "w-data", "w-sup")
    led.start(t, "w-data")
    assert led.fail(t, "w-data", "bad input", retryable=False) == FAILED


def test_events_and_messages_append_only(tmp_path):
    lg = Ledger(tmp_path / "l.sqlite", "kraken")
    lg.register_worker("w", "market_data", ["validate_data"])
    m = lg.send("w", "*", "note", {"x": 1})
    assert lg.messages()[0]["body_sha256"] == m["body_sha256"] and len(m["id"]) == 36
    con = sqlite3.connect(tmp_path / "l.sqlite")
    for sql in ("UPDATE events SET kind='x'", "DELETE FROM events", "DELETE FROM messages"):
        with pytest.raises(sqlite3.DatabaseError, match="append-only"):
            con.execute(sql)
    con.close()


def test_message_sender_must_be_registered(led):
    with pytest.raises(LedgerError):
        led.send("ghost", "*", "x", {})


# -------------------------------------------------------------------------------------------------- risk
@pytest.fixture
def spec(instruments_payload):
    return spec_from_instruments(instruments_payload, "PF_XBTUSD")


def prop(**kw):
    p = {"symbol": "PF_XBTUSD", "target_qty": 0.1, "price": 100.0, "equity": 100.0, "current_qty": 0.0}
    p.update(kw)
    return p


def test_policy_is_one_x_and_frozen():
    assert risk.POLICY.max_leverage == 1.0 and risk.LEVERAGE_CEILING == 1.0
    assert (risk.POLICY.daily_loss_limit, risk.POLICY.max_drawdown_limit) == (0.02, 0.10)
    with pytest.raises(dataclasses.FrozenInstanceError):
        risk.POLICY.max_leverage = 5
    with pytest.raises(ValueError):
        risk.KrakenRiskPolicy(max_leverage=2.0)


def test_proposal_leverage_and_overrides(spec):
    assert risk.review_proposal(prop(target_qty=1.0), spec).approved            # exactly 1x
    d = risk.review_proposal(prop(target_qty=1.1), spec)
    assert not d.approved and "exceeds the 1.0x policy" in d.reasons[0]
    d = risk.review_proposal(prop(target_qty=0.5, override_limits=True), spec)
    assert not d.approved and any("override" in r for r in d.reasons)
    assert not risk.review_proposal(prop(symbol="PF_DOGEUSD"), spec).approved
    assert not risk.review_proposal(prop(target_qty=float("nan")), spec).approved


def test_emergency_stop_allows_only_reductions(spec):
    assert not risk.review_proposal(prop(target_qty=0.5), spec, emergency_stop=True).approved
    assert risk.review_proposal(prop(target_qty=0.2, current_qty=0.5), spec, emergency_stop=True).approved
    assert risk.review_proposal(prop(target_qty=0.0, current_qty=0.5), spec, emergency_stop=True).approved


def test_backtest_review():
    ok = {"max_leverage_used": 0.9, "max_drawdown": 0.1, "liquidations": 0, "missing_funding_hours": 0}
    assert risk.review_backtest(ok).approved
    assert not risk.review_backtest(ok | {"max_leverage_used": 1.5}).approved
    assert not risk.review_backtest(ok | {"liquidations": 1}).approved
    assert not risk.review_backtest(ok | {"missing_funding_hours": 3}).approved


# ------------------------------------------------------------------------------------------------- estop
def test_estop_file_and_jarvis_fail_closed(tmp_path):
    es = EmergencyStop(tmp_path)
    assert not es.is_engaged()
    es.engage("tester", "drill")
    assert es.is_engaged() and es.status()["department_stop"]["reason"] == "drill"
    jdb = tmp_path / "jarvis.db"
    con = sqlite3.connect(jdb)
    con.execute("CREATE TABLE emergency_stop (singleton INTEGER, engaged INTEGER, reason TEXT, changed_at TEXT,"
                " changed_by TEXT)")
    con.execute("INSERT INTO emergency_stop VALUES (1, 0, NULL, 't', 'owner')")
    con.commit()
    es2 = EmergencyStop(tmp_path / "other", jdb)
    assert not es2.is_engaged()
    con.execute("UPDATE emergency_stop SET engaged=1, reason='owner drill'")
    con.commit()
    con.close()
    assert es2.is_engaged()
    assert EmergencyStop(tmp_path / "x", tmp_path / "missing.db").is_engaged()      # unreadable -> engaged


# ------------------------------------------------------------------------------------- sim additions
def bars(prices, vol=1.0):
    return [Candle(i * H, o, h, lo, c, vol) for i, (o, h, lo, c) in enumerate(prices)]


def test_partial_fills_respect_participation(spec):
    from kraken_perps.sim import LimitOrder, RiskLimits, Simulator
    cs = bars([(100, 100, 100, 100)] + [(100, 100, 95, 98)] * 3, vol=10.0)
    strat = lambda h, p, e: LimitOrder(5.0, 97.0, expire_bars=3) if len(h) == 1 else None  # noqa: E731
    res = Simulator(spec, cs, "1h", FeeSchedule.flat(0.001, 0.0002),
                    limits=RiskLimits(max_leverage=10, daily_loss_limit=1, max_drawdown_limit=1),
                    initial_equity=10_000, max_participation=0.2).run(strat)
    assert [f.qty for f in res.fills] == [2.0, 2.0, 1.0]
    assert [f.reason for f in res.fills] == ["LIMIT_MAKER_PARTIAL", "LIMIT_MAKER_PARTIAL", "LIMIT_MAKER"]
    assert res.metrics["partial_fills"] == 2 and res.metrics["open_qty"] == 5.0


def test_spread_added_to_taker_price_and_leverage_tracked(spec):
    from kraken_perps.sim import RiskLimits, Simulator
    cs = bars([(100, 100, 100, 100)] * 3)
    res = Simulator(spec, cs, "1h", FeeSchedule.flat(0.0), limits=RiskLimits(10, 1, 1), initial_equity=1_000,
                    slippage_ticks=1, half_spread_ticks=2).run(lambda h, p, e: 5.0)
    assert res.fills[0].price == 103.0
    assert math.isclose(res.metrics["max_leverage_used"], 5 * 103 / 1000)      # equity at the fill price


def test_emergency_stop_flattens(spec):
    from kraken_perps.sim import RiskLimits, Simulator
    cs = bars([(100, 100, 100, 100)] * 5)
    flag = {"on": False}

    def strat(h, p, e):
        if len(h) == 2:
            flag["on"] = True
        return 1.0
    res = Simulator(spec, cs, "1h", FeeSchedule.flat(0.0), limits=RiskLimits(10, 1, 1),
                    stop_check=lambda: flag["on"]).run(strat)
    assert res.metrics["kill_reason"] == "EMERGENCY_STOP" and res.metrics["open_qty"] == 0
    assert [f.reason for f in res.fills] == ["MARKET", "KILL_FLATTEN"]


# ------------------------------------------------------------------------------------------------ data
def test_merge_funding_conflict_raises():
    a = FundingRate(1, 0.1, 1.0)
    assert merge_funding([[a], [a]]) == [a]
    with pytest.raises(DataError):
        merge_funding([[a], [FundingRate(1, 0.2, 1.0)]])


# ------------------------------------------------------------------------------------------ S2 signals
def synthetic_funding(start, end, seed, spikes):
    rng = random.Random(seed)
    out = []
    for t in range(start, end, H):
        day = (t - start) // D
        v = 1e-5 + rng.gauss(0, 3e-6)
        if day in spikes:
            v = spikes[day]
        out.append(FundingRate(t, v, v * 100))
    return out


def test_s2_signal_is_prefix_invariant():
    start, end = _ms("2025-12-01"), _ms("2026-03-01")
    f = synthetic_funding(start, end, 1, {d: 2e-4 for d in range(50, 53)})
    full = s2.FundingIndex(f)
    for t in range(start + 35 * D, end, D):
        trunc = s2.FundingIndex([x for x in f if x.time_ms < t])
        assert s2.signal("S2_FZ_FADE", full, t) == s2.signal("S2_FZ_FADE", trunc, t)
    assert s2.signal("S2_FZ_FADE", full, start + 51 * D) == -1
    assert s2.signal("S2_FZ_FOLLOW", full, start + 51 * D) == +1


def test_s2_guard():
    from kraken_perps.research.s1 import StudyGuardError
    with pytest.raises(StudyGuardError):
        s2.guard("FORWARD")


# ---------------------------------------------------------------------------------- department pipeline
def synthetic_dataset(spec, symbol, seed):
    start, end = _ms("2025-12-01"), _ms("2026-08-02")
    rng = random.Random(seed)
    px, cs = 100.0, []
    for i, t in enumerate(range(start, end, H)):
        o = px
        px = max(1.0, px * math.exp(rng.gauss(0, 0.004)))
        cs.append(Candle(t, o, max(o, px) + 0.5, min(o, px) - 0.5, px, 50.0))
    spikes = {d: (3e-4 if d % 2 else -2e-4) for d in range(40, 240, 9)}
    f = synthetic_funding(start, end, seed, spikes)
    sp = dataclasses.replace(spec, symbol=symbol)
    return Dataset(symbol, "1h", cs, f, sp, FeeSchedule.flat(0.0005, 0.0002), fingerprint=f"fp-{symbol}")


@pytest.fixture
def dept(tmp_path, spec):
    (tmp_path / "data").mkdir()
    dep = KrakenDepartment(tmp_path / "data", tmp_path / "state", clock=Clock(1_830_000_000.0))
    for i, sym in enumerate(("PF_XBTUSD", "PF_ETHUSD")):
        dep.ctx._cache[(sym, "1h")] = synthetic_dataset(spec, sym, i + 7)
    yield dep
    dep.shutdown()


def test_seven_workers_registered(dept):
    roles = sorted(w["role"] for w in dept.ledger.workers())
    assert roles == sorted(["market_data", "funding", "strategy", "backtest", "risk", "audit", "supervisor"])
    # workers are online only because each passed its health checks in this run
    assert all(h["health"] == "ONLINE_IDLE" and h["health_checks_passed"] for h in dept.health())


def test_research_loop_end_to_end(dept):
    r = dept.research_cycle("TEST_STUDY")
    assert r.get("completed"), r
    assert dept.ledger.counts()[APPROVED] == 8 and sum(dept.ledger.counts().values()) == 8
    rep = json.loads((dept.ctx.state_dir / r["report"]["report_json"]).read_text())
    assert all(rep["audit"].values()) and len(rep["tests"]) == 4
    assert all(t["verdict"] in ("REJECTED", "INSUFFICIENT_DATA", "ADVANCE_TO_CONFIRMATION")
               for t in rep["tests"].values())
    reviewers = {dept.ledger.task(t)["task_type"]: dept.ledger.task(t)["reviewer"] for t in r["stages"].values()}
    assert reviewers["audit"] == "kraken-supervisor" and reviewers["backtest"] == "kraken-audit"
    assert all(rv != dept.ledger.task(t)["assigned_to"] for t in r["stages"].values()
               for rv in [dept.ledger.task(t)["reviewer"]])
    # re-running reuses approved stages and writes nothing new
    again = dept.research_cycle("TEST_STUDY")
    assert again["stages"] == r["stages"] and sum(dept.ledger.counts().values()) == 8
    # 3 contract messages per stage, minus the 3 the supervisor no longer sends to itself (publish assignment,
    # audit review request and result)
    assert len(dept.ledger.messages()) == 21
    assert {h["health"] for h in dept.health()} == {"ONLINE_IDLE"}


def test_preregistration_is_write_once_and_tamper_detected(dept):
    r = dept.research_cycle("TAMPER", stop_after="preregister")
    path = dept.ctx.state_dir / dept.ledger.task(r["stages"]["preregister"])["result"]["path"]
    path.write_text(path.read_text().replace('"min_active_days": 10', '"min_active_days": 1'))
    out = dept.research_cycle("TAMPER")
    assert out["stopped"] == "TAMPER:backtest" and out["state"] == FAILED
    assert "changed after registration" in out["error"]


def test_stage_cannot_be_skipped(dept):
    r = dept.research_cycle("SKIP", stop_after="preregister")
    led = dept.ledger
    t = led.submit("risk_review", {"backtest_task": r["stages"]["preregister"]}, idempotency_key="SKIP:rogue",
                   owner_role="risk", reviewer_role="audit", created_by="kraken-supervisor",
                   depends_on=(led.submit("backtest", {"prereg_task": r["stages"]["preregister"]},
                                          idempotency_key="SKIP:backtest", owner_role="backtest",
                                          reviewer_role="audit", created_by="kraken-supervisor",
                                          depends_on=(r["stages"]["preregister"],)),))
    with pytest.raises(LedgerError, match="not APPROVED"):
        led.assign(t, "kraken-risk", "kraken-supervisor")


def test_emergency_stop_blocks_research(dept):
    dept.estop.engage("test", "drill")
    out = dept.research_cycle("ESTOP")
    assert out["stopped"] == "ESTOP:analyse_funding" and out["state"] == BLOCKED


def test_data_gap_in_window_blocks(dept):
    ds = dept.ctx._cache[("PF_XBTUSD", "1h")]
    ds.gaps = [(_ms("2026-03-01"), _ms("2026-03-01") + 5 * H)]
    out = dept.research_cycle("GAP")
    assert out["stopped"] == "GAP:validate_data" and out["state"] == BLOCKED


def at_data_end(dept):
    """Put the department clock one hour after the synthetic data ends, so the feed is fresh for the daily job."""
    dept.ctx.clock.t = _ms("2026-08-02") / 1000 + 3600


def test_paper_books(dept, tmp_path):
    at_data_end(dept)
    books = [{"id": "BENCH_XBT", "kind": "benchmark_long", "symbol": "PF_XBTUSD", "start_utc": "2026-07-01",
              "fraction": 0.5}]
    out = dept.daily(books, day="2026-08-02")
    t = dept.ledger.task(out["paper_update"])
    assert t["state"] == APPROVED
    b = t["result"]["books"][0]
    assert b["label"].startswith("BENCHMARK") and b["max_leverage_used"] <= 1.0 and b["liquidations"] == 0
    snap = dept.ctx.state_dir / b["snapshot"]
    assert snap.exists()
    with pytest.raises(FileExistsError):
        open(snap, "x")
    bad = [{"id": "H", "kind": "hypothesis", "hypothesis_id": "S2_FZ_FADE:PF_XBTUSD", "rule": "S2_FZ_FADE",
            "symbol": "PF_XBTUSD", "start_utc": "2026-07-01"}]
    out2 = dept.daily(bad, day="2026-08-03")
    assert out2["paper_update"]["stopped"] == FAILED and "not eligible" in out2["paper_update"]["error"]


def test_status_contract_reports_only_real_state(dept, tmp_path):
    from kraken_perps.dept.status import build_status
    at_data_end(dept)
    st = build_status(dept, tmp_path / "data")
    assert st["schema"] == "trading_status/v1" and st["paper"] is None and st["funding"] is None
    assert st["capture"]["days_captured"] == 0 and st["capture"]["usb_verified_days"] is None
    assert len(st["workers"]) == 7 and all(w["health"] == "ONLINE_IDLE" and w["resident"] is False
                                           for w in st["workers"])
    dept.daily([{"id": "B", "kind": "benchmark_long", "symbol": "PF_ETHUSD", "start_utc": "2026-07-01",
                 "fraction": 0.5}], day="2026-08-02")
    st = build_status(dept, tmp_path / "data")
    assert st["paper"][0]["label"].startswith("BENCHMARK") and st["tasks"]["completed"] == 3
    assert set(st["funding"]) == {"PF_XBTUSD", "PF_ETHUSD"}
    assert st["risk"]["policy"]["max_leverage"] == 1.0
    health = {w["name"]: w["health"] for w in st["workers"]}
    # every worker that acted in the daily job (including the reviewer and the supervisor) shows a heartbeat;
    # the research-only workers that did not act stay NEVER_RAN
    assert set(health.values()) == {"ONLINE_IDLE"}
    stats = {w["name"]: w for w in st["workers"]}
    # activity history: the workers that acted in the daily job show completed tasks or reviews
    for name in ("kraken-market-data", "kraken-funding", "kraken-backtest"):
        assert stats[name]["completed"] == 1, name
    assert stats["kraken-audit"]["reviews"] == 3 and stats["kraken-strategy"]["completed"] == 0
    dept.shutdown()
    st = build_status(dept, tmp_path / "data")
    assert {w["health"] for w in st["workers"]} == {"OFFLINE"} and not any(w["online"] for w in st["workers"])
    json.dumps(st)


def test_stale_feed_blocks_daily_job_and_paper_books_do_not_update(dept):
    # the fixture clock is 2027-12-31; the synthetic feed ends 2026-08-02, far beyond the 48 h limit
    out = dept.daily([{"id": "B", "kind": "benchmark_long", "symbol": "PF_ETHUSD", "start_utc": "2026-07-01",
                       "fraction": 0.5}], day="2027-12-31")
    assert out["validate_data"]["stopped"] == BLOCKED and "feed stale" in out["validate_data"]["error"]
    assert "paper_update" not in out
    assert any(m["kind"] == "error_report" for m in dept.ledger.messages())
    assert any(m["kind"] == "escalation" for m in dept.ledger.messages())
