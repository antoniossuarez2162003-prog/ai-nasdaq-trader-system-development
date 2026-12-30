import pytest

from kraken_perps.contracts import spec_from_instruments
from kraken_perps.market_data import Candle, FundingRate
from kraken_perps.fees import FeeSchedule
from kraken_perps.sim import RiskLimits, Simulator, flat, hold

H = 3_600_000
FEES = FeeSchedule.flat(0.001)
ZERO = FeeSchedule.flat(0.0)


def bars(prices, start=0):
    """Hourly candles; each tuple is (open, high, low, close)."""
    return [Candle(start + i * H, o, h, lo, c, 1.0) for i, (o, h, lo, c) in enumerate(prices)]


@pytest.fixture
def spec(instruments_payload):
    return spec_from_instruments(instruments_payload, "PF_XBTUSD")


def test_order_fills_at_next_open_with_slippage_and_fee(spec):
    cs = bars([(100, 101, 99, 100), (110, 111, 109, 110), (120, 121, 119, 120)])
    res = Simulator(spec, cs, "1h", fees=FEES, initial_equity=1000, slippage_ticks=1).run(hold(1.0))
    f = res.fills[0]
    assert f.time_ms == H and f.price == 111 and f.fee == pytest.approx(0.111)   # bar 1 open 110 + 1 tick
    assert res.metrics["final_equity"] == pytest.approx(1000 - 0.111 + (120 - 111))


def test_strategy_cannot_see_future_bars(spec):
    seen = []

    def spy(history, pos, eq):
        seen.append((len(history), history[-1].time_ms))
        with pytest.raises(IndexError):
            history[len(history)]
        return None

    cs = bars([(100, 101, 99, 100)] * 4)
    Simulator(spec, cs, "1h", fees=FEES).run(spy)
    assert seen == [(1, 0), (2, H), (3, 2 * H), (4, 3 * H)]


def test_funding_long_pays_positive_rate_and_missing_hours_reported(spec):
    cs = bars([(100, 101, 99, 100)] * 4)
    funding = [FundingRate(2 * H, 0.001, 0.1)]            # only one record; hour 3 is missing
    res = Simulator(spec, cs, "1h", funding=funding, fees=ZERO, initial_equity=1000,
                    slippage_ticks=0).run(hold(2.0))
    # position opened at 1h open; funding at 2h on 2 contracts * 100 * 0.001
    assert res.metrics["funding"] == pytest.approx(-0.2)
    assert res.metrics["missing_funding_hours"] == 1
    assert any(e.kind == "FUNDING_DATA_MISSING" for e in res.events)


def test_short_receives_positive_funding(spec):
    cs = bars([(100, 101, 99, 100)] * 3)
    res = Simulator(spec, cs, "1h", funding=[FundingRate(2 * H, 0.001, 0.1)], fees=ZERO,
                    slippage_ticks=0).run(hold(-2.0))
    assert res.metrics["funding"] == pytest.approx(0.2)


def test_leverage_cap_rejects_oversized_order(spec):
    cs = bars([(100, 101, 99, 100)] * 3)
    lim = RiskLimits(max_leverage=5, daily_loss_limit=1, max_drawdown_limit=1)
    res = Simulator(spec, cs, "1h", fees=FEES, limits=lim, initial_equity=1000).run(hold(60.0))
    assert res.metrics["fills"] == 0 and res.metrics["rejected"] >= 1     # 60*101 = 6x > 5x
    ok = Simulator(spec, cs, "1h", fees=FEES, limits=lim, initial_equity=1000).run(hold(40.0))
    assert ok.metrics["fills"] == 1 and ok.metrics["rejected"] == 0


def test_contract_cap_beats_looser_user_limit(spec):
    cs = bars([(100, 101, 99, 100)] * 3)
    res = Simulator(spec, cs, "1h", fees=FEES, limits=RiskLimits(max_leverage=50), initial_equity=100).run(hold(15.0))
    assert res.metrics["fills"] == 0 and "cap 10.00x" in res.events[0].detail


def test_liquidation_on_adverse_extreme(spec):
    # 9x long (90 contracts at 100, equity 1000); 10% initial / 5% maintenance; bar 2 trades down to 90
    cs = bars([(100, 100, 100, 100), (100, 100, 100, 100), (100, 100, 90, 95), (95, 95, 95, 95)])
    res = Simulator(spec, cs, "1h", fees=ZERO, limits=RiskLimits(max_leverage=10,
                    daily_loss_limit=1, max_drawdown_limit=1), initial_equity=1000, slippage_ticks=0).run(hold(90.0))
    liq = [f for f in res.fills if f.reason == "LIQUIDATION"]
    assert len(liq) == 1 and liq[0].price == 90 and res.metrics["open_qty"] == 0
    assert res.metrics["final_equity"] == pytest.approx(1000 - 90 * 10)
    assert res.metrics["kill_reason"] == "LIQUIDATED"


def test_daily_loss_kill_switch_flattens_next_open_and_blocks_new_risk(spec):
    cs = bars([(100, 100, 100, 100), (100, 100, 100, 100), (100, 100, 96, 96), (97, 97, 97, 97),
               (97, 97, 97, 97), (97, 97, 97, 97)])
    calls = []

    def strat(history, pos, eq):
        calls.append(len(history))
        return 10.0

    res = Simulator(spec, cs, "1h", fees=ZERO, limits=RiskLimits(daily_loss_limit=0.03),
                    initial_equity=1000, slippage_ticks=0).run(strat)
    assert res.metrics["killed"] and "DAILY_LOSS" in res.metrics["kill_reason"]
    flat_fill = [f for f in res.fills if f.reason == "KILL_FLATTEN"][0]
    assert flat_fill.time_ms == 3 * H and flat_fill.price == 97 and res.metrics["open_qty"] == 0
    assert calls == [1, 2]                     # strategy not consulted after the kill


def test_flat_run_is_neutral_and_deterministic(spec):
    cs = bars([(100, 105, 95, 101), (101, 106, 96, 99)] * 10)
    a = Simulator(spec, cs, "1h", fees=FEES, funding=[FundingRate(i * H, 1e-4, 0.01) for i in range(20)]).run(flat)
    assert a.metrics["final_equity"] == 1000 and a.metrics["fills"] == 0
    r1 = Simulator(spec, cs, "1h", fees=FEES).run(hold(1.0)).metrics
    r2 = Simulator(spec, cs, "1h", fees=FEES).run(hold(1.0)).metrics
    assert r1 == r2


def test_flip_realizes_pnl_and_resets_entry(spec):
    cs = bars([(100, 100, 100, 100), (100, 100, 100, 100), (110, 110, 110, 110), (110, 110, 110, 110)])
    targets = iter([1.0, -1.0, -1.0, -1.0])
    res = Simulator(spec, cs, "1h", fees=ZERO, slippage_ticks=0).run(lambda h, p, e: next(targets))
    flip = res.fills[1]
    assert flip.qty == -2.0 and flip.realized_pnl == pytest.approx(10) and res.metrics["open_qty"] == -1.0
    assert res.metrics["final_equity"] == pytest.approx(1010)


def test_unsorted_candles_refused(spec):
    with pytest.raises(ValueError):
        Simulator(spec, list(reversed(bars([(1, 1, 1, 1)] * 3))), "1h", fees=FEES)
