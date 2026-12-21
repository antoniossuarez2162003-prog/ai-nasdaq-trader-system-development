import dataclasses

import numpy as np
import pandas as pd
import pytest

from legacy_reference import legacy_ema_exec as legacy
from nasdaq_trader.backtest.engine import run_backtest
from nasdaq_trader.execution.orders import AuthorizedOrder, OrderIntent, OrderType
from nasdaq_trader.execution.sim_broker import CostModel, FillModel, SimBroker
from nasdaq_trader.journal import Journal
from nasdaq_trader.risk.engine import RiskConfig, RiskEngine
from nasdaq_trader.risk.profiles import PROFILES
from nasdaq_trader.strategies.base import Signal

T0 = pd.Timestamp("2026-11-17 15:00", tz="UTC")


def cfg(**kw):
    base = dict(name="T", account_balance=10_000, risk_per_trade_usd=100, max_contracts=1, daily_loss_limit_usd=300,
                weekly_loss_limit_usd=600, max_drawdown_usd=1000, max_consecutive_losses=3, max_trades_per_day=5)
    base.update(kw)
    return RiskConfig(**base)


def intent(direction=1, stop=19990.0, ref=20000.0, rr=3.0, typ=OrderType.MARKET, entry=None, n=None, tid="x"):
    return OrderIntent(intent_id=tid, strategy="S", strategy_version="1", signal_time=T0, direction=direction,
                       entry_type=typ, stop_price=stop, entry_price=entry, reward_risk=rr, reference_price=ref,
                       contracts_requested=n)


def bars(rows, start=T0):
    idx = pd.date_range(start + pd.Timedelta(minutes=1), periods=len(rows), freq="1min")
    return pd.DataFrame(rows, columns=["open", "high", "low", "close", "volume"], index=idx)


# ------------------------------------------------------------------ risk engine
def test_position_sizing_includes_costs():
    r = RiskEngine(cfg(max_contracts=10))
    d = r.authorize(intent(stop=19990.0), T0)  # 10 pts * $2 + $2 comm + 1 tick*2*$0.5 = $23
    assert d.approved and d.risk_per_contract_usd == pytest.approx(23.0) and d.contracts == 4


@pytest.mark.parametrize("stop,reason", [(20010.0, "STOP_ON_WRONG_SIDE"), (20000.0, "STOP_ON_WRONG_SIDE"), (19999.5, "STOP_TOO_TIGHT"),
                                         (19900.0, "STOP_TOO_WIDE"), (19990.1, "STOP_OFF_TICK_GRID")])
def test_stop_validation(stop, reason):
    d = RiskEngine(cfg()).authorize(intent(stop=stop), T0)
    assert not d.approved and reason in d.reasons and d.order is None


def test_daily_weekly_drawdown_limits():
    r = RiskEngine(cfg())
    r.authorize(intent(), T0)
    r.on_trade_closed(-301, T0)
    d = r.authorize(intent(), T0)
    assert "DAILY_LOSS_LIMIT" in d.reasons
    r2 = RiskEngine(cfg(daily_loss_limit_usd=10_000, weekly_loss_limit_usd=500))
    r2.on_trade_closed(-250, T0)
    r2.on_trade_closed(-251, T0 + pd.Timedelta(days=1))
    assert "WEEKLY_LOSS_LIMIT" in r2.authorize(intent(), T0 + pd.Timedelta(days=1, hours=1)).reasons
    r3 = RiskEngine(cfg(daily_loss_limit_usd=1e6, weekly_loss_limit_usd=1e6, max_drawdown_usd=200))
    r3.on_trade_closed(-200, T0)
    assert "MAX_DRAWDOWN" in r3.authorize(intent(), T0).reasons


def test_trailing_drawdown():
    r = RiskEngine(cfg(daily_loss_limit_usd=1e6, weekly_loss_limit_usd=1e6, max_drawdown_usd=300, trailing_drawdown=True))
    r.on_trade_closed(+500, T0)
    r.on_trade_closed(-300, T0)
    assert "MAX_DRAWDOWN" in r.authorize(intent(), T0).reasons


def test_daily_budget_caps_size():
    r = RiskEngine(cfg(max_contracts=10, risk_per_trade_usd=1000, daily_loss_limit_usd=300))
    r.on_trade_closed(-250, T0)
    d = r.authorize(intent(), T0)
    assert d.approved and d.contracts * d.risk_per_contract_usd <= 50 + 1e-9


def test_consecutive_losses_and_trade_count():
    r = RiskEngine(cfg(max_consecutive_losses=2, daily_loss_limit_usd=1e6))
    for _ in range(2):
        r.on_trade_closed(-10, T0)
    assert "MAX_CONSECUTIVE_LOSSES" in r.authorize(intent(), T0).reasons
    r2 = RiskEngine(cfg(max_trades_per_day=1))
    r2.on_position_opened(1, T0)
    r2.on_trade_closed(5, T0)
    assert "MAX_TRADES_PER_DAY" in r2.authorize(intent(), T0).reasons


def test_martingale_prohibited():
    r = RiskEngine(cfg(max_contracts=10, risk_per_trade_usd=1000, daily_loss_limit_usd=1e6, weekly_loss_limit_usd=1e6,
                       max_drawdown_usd=1e6, max_consecutive_losses=10))
    d1 = r.authorize(intent(n=2), T0)
    r.on_position_opened(d1.contracts, T0)
    r.on_trade_closed(-100, T0)
    d2 = r.authorize(intent(n=10), T0)
    assert d2.approved and d2.contracts <= d1.contracts


def test_emergency_stop_blocks_and_needs_confirmation():
    r = RiskEngine(cfg())
    r.engage_emergency_stop("test")
    assert "EMERGENCY_STOP_ACTIVE" in r.authorize(intent(), T0).reasons
    with pytest.raises(PermissionError):
        r.reset_emergency_stop("yes")
    r.reset_emergency_stop("I CONFIRM RESET")
    assert r.authorize(intent(), T0).approved


def test_news_blackout_policy():
    r = RiskEngine(cfg())
    assert "NEWS_BLACKOUT" in r.authorize(intent(), T0, news_blackout=(True, "CPI")).reasons
    assert RiskEngine(cfg(news_policy="IGNORE")).authorize(intent(), T0, news_blackout=(True, "CPI")).approved


def test_config_is_immutable():
    c = cfg()
    with pytest.raises(dataclasses.FrozenInstanceError):
        c.daily_loss_limit_usd = 1e9


def test_profiles_valid():
    for p in PROFILES.values():
        assert p.max_contracts >= 1


# ------------------------------------------------- authorization -> execution gate
def test_rejected_or_forged_orders_never_reach_execution():
    r = RiskEngine(cfg())
    b = SimBroker(r)
    rejected = r.authorize(intent(stop=20010.0), T0)
    assert rejected.order is None
    assert b.submit_bracket(rejected.order, T0, 0) == (None, "NOT_AN_AUTHORIZED_ORDER")
    forged = AuthorizedOrder(intent(), 1, "fake", T0, 100.0, "00" * 32)
    assert b.submit_bracket(forged, T0, 0)[1] == "BAD_SIGNATURE"
    good = r.authorize(intent(), T0).order
    tampered = dataclasses.replace(good, contracts=50)
    assert b.submit_bracket(tampered, T0, 0)[1] == "BAD_SIGNATURE"
    other = RiskEngine(cfg()).authorize(intent(), T0).order  # signed by a different engine
    assert b.submit_bracket(other, T0, 0)[1] in ("BAD_SIGNATURE", "UNKNOWN_AUTHORIZATION")
    assert not b.orders  # nothing reached the order book


def test_replay_and_expiry():
    r = RiskEngine(cfg())
    b1, b2 = SimBroker(r), SimBroker(r)
    o = r.authorize(intent(), T0).order
    bid, why = b1.submit_bracket(o, T0, 0)
    assert bid and why == "ACCEPTED"
    assert b1.submit_bracket(o, T0, 0) == (bid, "DUPLICATE_IGNORED")  # duplicate message
    assert b2.submit_bracket(o, T0, 0)[1] == "AUTHORIZATION_ALREADY_USED"  # replay elsewhere
    late = r.authorize(intent(tid="y"), T0).order
    assert SimBroker(r).submit_bracket(late, T0 + pd.Timedelta(minutes=10), 0)[1] == "AUTHORIZATION_EXPIRED"


# ------------------------------------------------------------------- sim broker
def _submit(rows, it, costs=None, fills=None, c=None):
    r = RiskEngine(c or cfg(max_contracts=5, risk_per_trade_usd=10_000, max_stop_points=500))
    br = SimBroker(r, costs=costs or CostModel(commission_per_side=1.0), fills=fills or FillModel())
    d = r.authorize(it, T0)
    assert d.approved, d.reasons
    br.submit_bracket(d.order, T0, -1)
    df = bars(rows)
    evs = []
    for i, (t, row) in enumerate(df.iterrows()):
        evs += br.on_bar(i, t, row.open, row.high, row.low, row.close, row.volume)
    return br, evs


def test_market_entry_target_with_costs():
    rows = [(20000, 20005, 19998, 20004, 100), (20004, 20033, 20003, 20030, 100)]
    br, _ = _submit(rows, intent(stop=19990.0, rr=3.0), fills=FillModel(limit_through_ticks=1))
    t = br.closed[0]
    assert t.entry_price == 20000.25            # open + 1 tick slippage
    assert t.target_price == 20031.0           # 20000.25 + 3 * 10.25, on the tick grid
    assert t.exit_reason == "TARGET"
    assert t.contracts == 5 and t.net_pnl == pytest.approx((t.exit_price - 20000.25) * 2 * 5 - 2 * 1.0 * 5)


def test_target_needs_trade_through_unless_legacy():
    # entry 20000.25, stop 19990 -> 3R target 20031.0 exactly; bar high touches 20031.0 only
    rows = [(20000, 20031.0, 19995, 20020, 100), (20020, 20025, 19985, 19986, 100)]
    br, _ = _submit(rows, intent(stop=19990.0, rr=3.0))
    assert br.closed[0].exit_reason == "STOP"
    br2, _ = _submit(rows, intent(stop=19990.0, rr=3.0), costs=CostModel.legacy(), fills=FillModel.legacy())
    assert br2.closed[0].exit_reason == "TARGET"


def test_stop_gap_fills_at_worse_open():
    rows = [(20000, 20002, 19998, 20001, 100), (19980, 19985, 19975, 19982, 100)]
    br, _ = _submit(rows, intent(stop=19990.0))
    assert br.closed[0].exit_price == 19980 - 0.25


def test_same_bar_stop_and_target_assumes_stop():
    rows = [(20000, 20100, 19900, 20000, 100)]
    br, _ = _submit(rows, intent(stop=19990.0, rr=1.0))
    assert br.closed[0].exit_reason == "STOP"


def test_limit_entry_touch_does_not_fill():
    rows = [(20010, 20012, 20000, 20005, 100), (20005, 20008, 20001, 20006, 100)]
    br, _ = _submit(rows, intent(typ=OrderType.LIMIT, entry=20000.0, stop=19990.0))
    assert not br.closed and br.brackets and all(b.position == 0 for b in br.brackets.values())
    rows2 = [(20010, 20012, 19999.75, 20005, 100)]
    br2, _ = _submit(rows2, intent(typ=OrderType.LIMIT, entry=20000.0, stop=19990.0))
    assert list(br2.brackets.values())[0].entry_qty_filled == 5  # traded through by 1 tick -> filled


def test_stop_entry_triggers_and_slips():
    rows = [(20000, 20012, 19999, 20011, 100)]
    br, _ = _submit(rows, intent(typ=OrderType.STOP, entry=20010.0, stop=20000.0, ref=20000.0))
    b = list(br.brackets.values())[0]
    assert b.avg_entry == 20010.25


def test_partial_fills_and_expiry():
    it = intent(n=5)
    rows = [(20000, 20001, 19999, 20000, 20), (20000, 20001, 19999, 20000, 20)]
    br, _ = _submit(rows, dataclasses.replace(it, expiry_bars=1), fills=FillModel(participation=0.1))
    b = list(br.brackets.values())[0]
    assert b.entry_qty_filled == 2 and b.position == 2  # 10% of 20 contracts volume, then expired
    assert br.orders[b.entry_order_id].status.value == "EXPIRED"


def test_latency_two_bars():
    rows = [(20000, 20001, 19999, 20000, 100), (20003, 20004, 20002, 20003, 100)]
    br, _ = _submit(rows, dataclasses.replace(intent(), expiry_bars=5), fills=FillModel(latency_bars=2))
    assert list(br.brackets.values())[0].avg_entry == 20003.25


def test_random_rejection_seeded():
    r = RiskEngine(cfg())
    br = SimBroker(r, fills=FillModel(reject_prob=1.0))
    assert br.submit_bracket(r.authorize(intent(), T0).order, T0, 0)[1] == "SIM_RANDOM_REJECT"


def test_flatten_and_reconcile():
    rows = [(20000, 20001, 19999, 20000, 100), (20000, 20001, 19999, 20000, 100), (20000, 20001, 19999, 20000, 100)]
    r = RiskEngine(cfg())
    br = SimBroker(r)
    br.submit_bracket(r.authorize(intent(), T0).order, T0, -1)
    df = bars(rows)
    row = df.iloc[0]
    br.on_bar(0, df.index[0], row.open, row.high, row.low, row.close, row.volume)
    assert br.net_position() == 1 and br.reconcile(1)["ok"]
    br.flatten_all(0, "EMERGENCY")
    row = df.iloc[1]
    evs = br.on_bar(1, df.index[1], row.open, row.high, row.low, row.close, row.volume)
    assert br.net_position() == 0 and br.closed[0].exit_reason == "EMERGENCY"
    assert any(getattr(e, "role", "") == "FLATTEN" for e in evs)
    br.inject_external_fill(+1, 1)
    assert not br.reconcile(0)["ok"]


# ------------------------------------------------------------------- backtester
def _sig(t, d, stop, rr=3.0):
    return Signal("S", "1", t, d, stop, reward_risk=rr)


def test_backtest_end_to_end_and_journal_integrity():
    rows = [(20000, 20001, 19999, 20000, 50)] * 3 + [(20000, 20040, 19999, 20035, 50)] + [(20035, 20036, 20030, 20031, 50)] * 3
    df = bars(rows)
    sigs = [_sig(df.index[1], 1, 19990.0), _sig(df.index[2], 1, 19990.0)]  # second is blocked: position pending
    res = run_backtest(df, sigs, PROFILES["RESEARCH_1LOT"], costs=CostModel(commission_per_side=0.5))
    assert len(res.trades) == 1 and res.trades.iloc[0]["exit_reason"] == "TARGET"
    assert res.decisions["reasons"].iloc[1] == "POSITION_OR_PENDING_ORDER"
    assert res.equity.iloc[-1] == pytest.approx(10_000 + res.trades["net_pnl"].sum())
    ok, _ = res.journal.verify_chain()
    assert ok
    res.journal.records[3]["payload"]["net_pnl"] = 1e9  # tamper
    assert not res.journal.verify_chain()[0]


def test_backtest_no_signals_and_end_of_data():
    df = bars([(20000, 20001, 19999, 20000, 50)] * 5)
    res = run_backtest(df, [], PROFILES["RESEARCH_1LOT"])
    assert res.trades.empty and (res.equity == 10_000).all()
    res2 = run_backtest(df, [_sig(df.index[0], 1, 19990.0)], PROFILES["RESEARCH_1LOT"])
    assert res2.trades.iloc[0]["exit_reason"] == "END_OF_DATA"


def test_backtest_rejects_unknown_signal_time():
    df = bars([(20000, 20001, 19999, 20000, 50)] * 3)
    with pytest.raises(ValueError):
        run_backtest(df, [_sig(df.index[0] + pd.Timedelta(seconds=30), 1, 19990.0)], PROFILES["RESEARCH_1LOT"])


def test_execution_parity_with_original_backtester(bars_small):
    """Same signals through the original exit logic and through SimBroker (legacy cost/fill models)."""
    df = bars_small.iloc[:6000]
    rng = np.random.default_rng(1)
    picks = np.sort(rng.choice(np.arange(50, len(df) - 2), 120, replace=False))
    sigs, legacy_sigs = [], []
    for i in picks:
        d = 1 if rng.random() < 0.5 else -1
        ref = float(df["open"].iloc[i + 1])
        stop = ref - d * float(rng.integers(8, 60)) * 0.25
        sigs.append(Signal("S", "1", df.index[i], d, stop, reward_risk=2.0))
        legacy_sigs.append({"entry_candle": i + 1, "entry": ref, "stop": stop, "direction": "BUY" if d > 0 else "SELL"})
    ref_trades = legacy.run_one_rr(df, legacy_sigs, 2.0)
    res = run_backtest(df, sigs, PROFILES["RESEARCH_1LOT"], costs=CostModel.legacy(), fills=FillModel.legacy(),
                       journal_decisions=False)
    new = res.trades
    assert len(new) == len(ref_trades) > 20
    for a, b in zip(ref_trades, new.itertuples()):
        assert a["entry_time"] == b.entry_time and a["exit_time"] == b.exit_time
        assert a["exit_reason"] == b.exit_reason
        assert a["net_pnl"] == pytest.approx(b.net_pnl)


def test_journal_persistence_roundtrip(tmp_path):
    j = Journal(tmp_path / "j.jsonl")
    j.append("A", {"x": 1})
    j.append("B", {"y": np.float64(2.5)})
    j2 = Journal(tmp_path / "j.jsonl")
    assert len(j2.records) == 2 and j2.verify_chain()[0]
    j2.append("C", {})
    assert Journal(tmp_path / "j.jsonl").verify_chain()[0]


def test_slippage_is_signed_and_improvement_does_not_halt():
    """A limit buy that gaps open 5 points BELOW the limit is a price improvement, not adverse slippage."""
    from nasdaq_trader.execution.orders import Fill
    rows = [(19995, 19998, 19990, 19996, 100), (19996, 19999, 19994, 19997, 100)]
    br, evs = _submit(rows, intent(typ=OrderType.LIMIT, entry=20000.0, stop=19980.0))
    entry = [e for e in evs if isinstance(e, Fill) and e.role == "ENTRY"][0]
    assert entry.price == 19995 and entry.slippage_points == -5.0
    br.verifier.on_fill_slippage(entry.slippage_points / 0.25, T0)
    assert not br.verifier.state.emergency_stop
    rows = [(20000, 20005, 19998, 20004, 100), (20004, 20006, 20003, 20005, 100)]
    _, evs = _submit(rows, intent(stop=19990.0, rr=3.0))
    m = [e for e in evs if isinstance(e, Fill) and e.role == "ENTRY"][0]
    assert m.slippage_points == 0.25  # 1 tick adverse on a market buy


@pytest.mark.parametrize("journal_decisions", [True, False])
def test_backtest_on_empty_window_returns_empty_result(journal_decisions):
    """A walk-forward fold can contain no bars (weekend/holiday); that must give zero trades, not a crash."""
    empty = bars([])
    res = run_backtest(empty, [], cfg(), journal_decisions=journal_decisions)
    assert len(res.trades) == 0 and len(res.equity) == 0 and len(res.decisions) == 0
