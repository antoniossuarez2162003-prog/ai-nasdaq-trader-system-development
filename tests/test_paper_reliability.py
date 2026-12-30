"""Paper trading + failure-mode tests (feed interruption, duplicates, crashes, corruption,
unexpected fills, kill switch, strategy faults)."""
import json
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from nasdaq_trader.backtest.engine import run_backtest
from nasdaq_trader.data.synthetic import make_bars
from nasdaq_trader.live.paper import PaperConfig, PaperTrader
from nasdaq_trader.risk.profiles import PROFILES
from nasdaq_trader.strategies.base import Signal, Strategy

RISK = replace(PROFILES["RESEARCH_1LOT"], max_trades_per_day=50)


class HourlyProbe(Strategy):
    """Deterministic test strategy: at every 5M close on the hour, alternate long/short, 12-pt stop."""
    name, version = "PROBE", "t"

    minute = 0

    def generate(self, df):
        out = []
        sel = df["close"][df.index.minute == self.minute]          # vectorised: called on every paper bar
        for t, c in sel.items():
            d = self.direction(df, t)
            out.append(Signal(self.name, self.version, t, d, float(c - d * 12), reward_risk=1.5, reference_price=float(c)))
        return out

    @staticmethod
    def direction(df, t):
        return 1 if t.hour % 2 == 0 else -1


class OffMinuteProbe(HourlyProbe):
    """Fires at minute 7: a 1-minute strategy whose signals are not on a 5-minute boundary."""
    name, minute = "PROBE7", 7


class LongMemoryProbe(OffMinuteProbe):
    """Direction depends on the first bar of the history it is given (stands in for a long EMA)."""
    name = "PROBE_MEM"

    @staticmethod
    def direction(df, t):
        return 1 if df["close"].loc[t] >= df["close"].iloc[0] else -1


class Exploding(Strategy):
    name = "BOOM"

    def generate(self, df):
        raise ZeroDivisionError("bug in strategy")


@pytest.fixture(scope="module")
def bars():
    return make_bars("2026-10-12 21:00", "2026-10-15 21:00", seed=11, vol_points=3.0)


def _feed(eng, df, upto=None):
    for t, r in (df if upto is None else df.iloc[:upto]).iterrows():
        eng.on_bar(t, r.open, r.high, r.low, r.close, r.volume)


def test_paper_matches_backtest(bars, tmp_path):
    eng = PaperTrader(HourlyProbe(), RISK, PaperConfig(str(tmp_path)))
    _feed(eng, bars)
    sigs = [s for s in HourlyProbe().generate(bars) if bars.index.get_loc(s.time) >= 299]
    bt = run_backtest(bars, sigs, RISK, end_policy="hold", journal_decisions=False)
    pt = pd.DataFrame([vars(x) for x in eng.trades])
    assert len(pt) == len(bt.trades) > 10
    for col in ("entry_time", "entry_price", "exit_time", "exit_price", "net_pnl"):
        assert (pt[col].to_numpy() == bt.trades[col].to_numpy()).all(), col
    assert eng.health()["journal_ok"]


def _paper_vs_backtest(strategy, bars, cfg, trade_from=None):
    eng = PaperTrader(strategy, RISK, cfg)
    _feed(eng, bars)
    first = pd.Timestamp(trade_from) if trade_from is not None else bars.index[299]
    sigs = [s for s in strategy.generate(bars) if s.time >= first]
    bt = run_backtest(bars, sigs, RISK, end_policy="hold", journal_decisions=False)
    return pd.DataFrame([vars(x) for x in eng.trades]), bt.trades


@pytest.mark.parametrize("strategy", [OffMinuteProbe(), LongMemoryProbe()])
def test_paper_matches_backtest_for_one_minute_and_long_memory_strategies(strategy, bars, tmp_path):
    pt, bt = _paper_vs_backtest(strategy, bars, PaperConfig(str(tmp_path)))
    assert len(pt) == len(bt) > 10
    for col in ("entry_time", "entry_price", "exit_time", "exit_price", "net_pnl"):
        assert (pt[col].to_numpy() == bt[col].to_numpy()).all(), col


def test_rolling_buffer_changes_long_memory_signals(bars, tmp_path):
    """Documents why the default keeps the whole history: a truncated frame changes what the strategy sees."""
    pt, bt = _paper_vs_backtest(LongMemoryProbe(), bars, PaperConfig(str(tmp_path), buffer_days=0.5))
    assert len(pt) != len(bt) or (pt["entry_time"].to_numpy() != bt["entry_time"].to_numpy()).any()


def test_history_before_trade_from_is_warm_up_only(bars, tmp_path):
    start = bars.index[1500]
    pt, bt = _paper_vs_backtest(OffMinuteProbe(), bars, PaperConfig(str(tmp_path), trade_from=start), trade_from=start)
    assert len(pt) == len(bt) > 5 and (pt["signal_time"] >= start).all()
    assert (pt["entry_time"].to_numpy() == bt["entry_time"].to_numpy()).all()


def test_feed_hygiene(bars, tmp_path):
    eng = PaperTrader(HourlyProbe(), RISK, PaperConfig(str(tmp_path)))
    r0 = bars.iloc[0]
    t0 = bars.index[0]
    assert eng.on_bar(t0, r0.open, r0.high, r0.low, r0.close, r0.volume) == "OK"
    assert eng.on_bar(t0, r0.open, r0.high, r0.low, r0.close, r0.volume) == "DUPLICATE"
    assert eng.on_bar(t0 - pd.Timedelta("1min"), 1, 1, 1, 1, 1) == "OUT_OF_ORDER"
    t1 = bars.index[1]
    assert eng.on_bar(t1, 100.0, 99.0, 101.0, 100.0, 5) == "OHLC_INCONSISTENT"
    assert eng.on_bar(t1, 100.1, 100.5, 100.0, 100.25, 5) == "OFF_TICK_GRID"
    assert eng.on_bar(t1, float("nan"), 1, 1, 1, 1) == "NON_FINITE"
    assert eng.on_bar(t1 + pd.Timedelta("30s"), 100, 100, 100, 100, 1) == "UNALIGNED_TIMESTAMP"
    assert eng.i == 0
    t_gap = bars.index[40]
    r = bars.iloc[40]
    eng.on_bar(t_gap, r.open, r.high, r.low, r.close, r.volume)
    assert any(e["kind"] == "FEED_GAP" for e in eng.events)


def test_stale_feed_blocks_new_entries(bars, tmp_path):
    eng = PaperTrader(HourlyProbe(), RISK, PaperConfig(str(tmp_path), stale_seconds=120))
    # feed until just before an hourly decision, then go silent
    k = next(i for i in range(400, len(bars)) if bars.index[i].minute == 0 and bars.index[i].weekday() < 4)
    _feed(eng, bars, k)
    assert eng.heartbeat(bars.index[k - 1] + pd.Timedelta("10min")) == "STALE"
    assert eng.health(bars.index[k - 1] + pd.Timedelta("10min"))["status"] in ("DEGRADED", "HALTED")
    # resuming the feed returns to LIVE
    r = bars.iloc[k]
    eng.on_bar(bars.index[k], r.open, r.high, r.low, r.close, r.volume)
    assert eng.feed_state == "LIVE"


def test_stale_state_rejects_signal(bars, tmp_path):
    eng = PaperTrader(HourlyProbe(), RISK, PaperConfig(str(tmp_path)))
    k = next(i for i in range(400, len(bars)) if bars.index[i].minute == 0)
    _feed(eng, bars, k + 1)
    eng._seen_signals.clear()
    eng.feed_state = "STALE"
    before = len(eng.broker.brackets)
    eng._decide(bars.index[k], float(bars.close.iloc[k]))
    d = [e for e in eng.events if e["kind"] == "DECISION"][-1]
    assert "FEED_STALE" in d["reasons"] and len(eng.broker.brackets) == before


def test_kill_switch_file_flattens_and_blocks(bars, tmp_path):
    eng = PaperTrader(HourlyProbe(), RISK, PaperConfig(str(tmp_path)))
    k = next(i for i in range(400, len(bars)) if bars.index[i].minute == 0)
    _feed(eng, bars, k + 3)
    assert eng.broker.net_position() != 0
    (tmp_path / "KILL_SWITCH").write_text("stop")
    _feed_from(eng, bars, k + 3, k + 70)
    assert eng.risk.state.emergency_stop and eng.broker.net_position() == 0
    assert all(not e.get("approved") for e in eng.events if e["kind"] == "DECISION" and e["time"] > bars.index[k + 3])


def _feed_from(eng, df, a, b):
    for t, r in df.iloc[a:b].iterrows():
        eng.on_bar(t, r.open, r.high, r.low, r.close, r.volume)


def test_unexpected_fill_triggers_emergency(bars, tmp_path):
    eng = PaperTrader(HourlyProbe(), RISK, PaperConfig(str(tmp_path)))
    _feed(eng, bars, 350)
    eng.broker.inject_external_fill(1, 3)
    _feed_from(eng, bars, 350, 352)
    assert eng.risk.state.emergency_stop and any(e["kind"] == "RECONCILIATION_MISMATCH" for e in eng.events)


def test_strategy_exception_is_contained(bars, tmp_path):
    eng = PaperTrader(Exploding(), RISK, PaperConfig(str(tmp_path)))
    _feed(eng, bars, 400)
    assert any(e["kind"] == "STRATEGY_ERROR" for e in eng.events) and eng.i == 399


def test_crash_recovery_is_deterministic(bars, tmp_path):
    ref = PaperTrader(HourlyProbe(), RISK, PaperConfig(str(tmp_path / "ref")))
    _feed(ref, bars)
    cfg = PaperConfig(str(tmp_path / "run"))
    eng = PaperTrader(HourlyProbe(), RISK, cfg)
    _feed(eng, bars, 1500)
    eng.checkpoint()
    _feed_from(eng, bars, 1500, 1520)
    del eng  # simulated crash after the checkpoint
    with open(tmp_path / "run" / "bars.log", "a") as fh:
        fh.write("2026-10-14T00:00:00+00:00,1")  # torn write
    eng2, rep = PaperTrader.recover(HourlyProbe(), RISK, cfg)
    assert rep["replayed_bars"] == 1520 and rep["consistent"]
    _feed_from(eng2, bars, 1520, len(bars))
    a, b = ref.snapshot(), eng2.snapshot()
    assert a == b
    assert eng2.journal.verify_chain()[0]


def test_corrupted_journal_refuses_resume(bars, tmp_path):
    cfg = PaperConfig(str(tmp_path))
    eng = PaperTrader(HourlyProbe(), RISK, cfg)
    _feed(eng, bars, 500)
    lines = (tmp_path / "journal.jsonl").read_text().splitlines()
    rec = json.loads(lines[3])
    rec["payload"]["tampered"] = True
    lines[3] = json.dumps(rec)
    (tmp_path / "journal.jsonl").write_text("\n".join(lines) + "\n")
    with pytest.raises(RuntimeError, match="JOURNAL_CHAIN_BROKEN"):
        PaperTrader.recover(HourlyProbe(), RISK, cfg)
    (tmp_path / "journal.jsonl").write_text("{not json\n")
    with pytest.raises(RuntimeError, match="JOURNAL_CORRUPT"):
        PaperTrader.recover(HourlyProbe(), RISK, cfg)


def test_live_mode_refused():
    from nasdaq_trader.execution.broker import TradovateAdapter
    from nasdaq_trader.security import LiveTradingDisabledError, assert_simulation_only
    with pytest.raises(LiveTradingDisabledError):
        assert_simulation_only("LIVE")
    with pytest.raises(LiveTradingDisabledError):
        TradovateAdapter()
    assert np.isfinite(1.0)
