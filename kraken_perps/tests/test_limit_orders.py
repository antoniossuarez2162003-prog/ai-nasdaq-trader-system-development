import dataclasses

import pytest

from kraken_perps.contracts import spec_from_instruments
from kraken_perps.fees import FeeSchedule
from kraken_perps.market_data import Candle
from kraken_perps.sim import Cancel, LimitOrder, MarketOrder, RiskLimits, Simulator

H = 3_600_000
FEES = FeeSchedule.flat(taker=0.001, maker=0.0002)
LOOSE = RiskLimits(max_leverage=10, daily_loss_limit=1, max_drawdown_limit=1)


def bars(prices):
    return [Candle(i * H, o, h, lo, c, 1.0) for i, (o, h, lo, c) in enumerate(prices)]


def script(*instrs):
    """Instruction i is returned at the close of bar i; afterwards None (keep working orders)."""
    def strat(history, pos, eq):
        i = len(history) - 1
        return instrs[i] if i < len(instrs) else None
    return strat


@pytest.fixture
def spec(instruments_payload):
    return spec_from_instruments(instruments_payload, "PF_XBTUSD")


def run(spec, cs, strat, fees=FEES, **kw):
    return Simulator(spec, cs, "1h", fees=fees, limits=kw.pop("limits", LOOSE), slippage_ticks=1, **kw).run(strat)


FLAT_BAR = (100, 100, 100, 100)


def test_resting_buy_fills_only_when_traded_through(spec):
    cs = bars([FLAT_BAR, (100, 100, 95, 98), (98, 99, 94, 97), FLAT_BAR])
    res = run(spec, cs, script(LimitOrder(1.0, 95, expire_bars=2)))
    assert len(res.fills) == 1
    f = res.fills[0]
    assert f.time_ms == 2 * H and f.price == 95 and f.liquidity == "maker" and f.fee == pytest.approx(95 * 0.0002)


def test_touch_only_expires(spec):
    cs = bars([FLAT_BAR, (100, 100, 95, 98), (98, 99, 95, 97), FLAT_BAR])
    res = run(spec, cs, script(LimitOrder(1.0, 95, expire_bars=2)))
    assert res.fills == [] and [e.kind for e in res.events] == ["LIMIT_EXPIRED"]


def test_sell_limit_and_passive_price_rounding(spec):
    cs = bars([FLAT_BAR, (100, 106, 100, 104), FLAT_BAR])
    res = run(spec, cs, script(LimitOrder(-1.0, 104.2)))            # sell rounds UP to 105
    assert res.fills[0].price == 105 and res.fills[0].qty == -1.0
    cs = bars([FLAT_BAR, (100, 100, 94, 96), FLAT_BAR])
    res = run(spec, cs, script(LimitOrder(1.0, 95.7)))              # buy rounds DOWN to 95
    assert res.fills[0].price == 95


def test_post_only_that_would_cross_is_rejected(spec):
    res = run(spec, bars([FLAT_BAR] * 3), script(LimitOrder(1.0, 100)))
    assert res.fills == [] and res.events[0].kind == "REJECTED" and "post-only" in res.events[0].detail


def test_marketable_non_post_only_takes_at_open_capped_at_limit(spec):
    res = run(spec, bars([FLAT_BAR, FLAT_BAR, FLAT_BAR]), script(LimitOrder(1.0, 101, post_only=False)))
    f = res.fills[0]
    assert f.price == 101 and f.liquidity == "taker" and f.reason == "LIMIT_TAKER"
    # open gapped above the limit: not marketable any more, so it rests and needs a trade-through
    res = run(spec, bars([FLAT_BAR, (103, 104, 102, 103), FLAT_BAR]), script(LimitOrder(1.0, 101, post_only=False)))
    assert res.fills == [] and res.events[-1].kind == "LIMIT_EXPIRED"


def test_cancel_and_replace(spec):
    cs = bars([FLAT_BAR, FLAT_BAR, (100, 100, 90, 95), FLAT_BAR])
    res = run(spec, cs, script(LimitOrder(1.0, 95, expire_bars=5), Cancel()))
    assert res.fills == [] and res.events[0].kind == "CANCELLED"
    res = run(spec, cs, script(LimitOrder(1.0, 95, expire_bars=5), LimitOrder(1.0, 92, expire_bars=5)))
    assert res.events[0].kind == "CANCELLED" and res.fills[0].price == 92


def test_market_instruction_replaces_working_limit(spec):
    cs = bars([FLAT_BAR, FLAT_BAR, (100, 100, 90, 95), FLAT_BAR])
    res = run(spec, cs, script(LimitOrder(1.0, 95, expire_bars=5), MarketOrder(2.0)))
    assert [f.reason for f in res.fills] == ["MARKET"] and res.fills[0].qty == 2.0


def test_maker_rebate_adds_cash(spec):
    rebate = FeeSchedule.flat(taker=0.0005, maker=-0.0001)
    cs = bars([FLAT_BAR, (100, 100, 94, 95), (95, 95, 95, 95)])
    res = run(spec, cs, script(LimitOrder(1.0, 95)), fees=rebate)
    assert res.fills[0].fee == pytest.approx(-0.0095)
    assert res.metrics["final_equity"] == pytest.approx(1000 + 0.0095)


def test_limit_fill_is_risk_checked(spec):
    cs = bars([FLAT_BAR, (100, 100, 94, 95), FLAT_BAR])
    res = run(spec, cs, script(LimitOrder(60.0, 95)), limits=RiskLimits(max_leverage=5, daily_loss_limit=1,
                                                                        max_drawdown_limit=1))
    assert res.fills == [] and res.events[0].kind == "REJECTED" and "leverage" in res.events[0].detail


def test_kill_switch_cancels_working_order(spec):
    # limit placed at bar 1's close; bar 2 trips the 3% daily loss; bar 3 would have filled the limit
    cs = bars([FLAT_BAR, FLAT_BAR, (100, 100, 96, 96), (96, 96, 80, 90)])
    res = run(spec, cs, script(MarketOrder(10.0), LimitOrder(20.0, 85, expire_bars=5)),
              limits=RiskLimits(max_leverage=5, daily_loss_limit=0.03))
    kinds = [e.kind for e in res.events]
    assert "KILL_SWITCH" in kinds and "CANCELLED" in kinds
    assert all(f.reason != "LIMIT_MAKER" for f in res.fills) and res.metrics["open_qty"] == 0


def test_post_only_contract_accepts_maker_but_not_taker(spec):
    po = dataclasses.replace(spec, post_only=True)
    cs = bars([FLAT_BAR, (100, 100, 94, 95), FLAT_BAR])
    assert run(po, cs, script(LimitOrder(1.0, 95))).fills[0].liquidity == "maker"
    res = run(po, cs, script(MarketOrder(1.0)))
    assert res.fills == [] and "post-only" in res.events[0].detail
