import pytest

from kraken_perps.contracts import spec_from_instruments
from kraken_perps.fees import APP_SCHEDULE, PRO_SCHEDULE, FeeError, fee_schedule_from_payload
from kraken_perps.market_data import Candle
from kraken_perps.sim import Simulator

H = 3_600_000


@pytest.fixture
def fee_payload():
    """Synthetic /feeschedules payload in the live format (fees in percent)."""
    return {"result": "success", "feeSchedules": [
        {"name": PRO_SCHEDULE, "tiers": [{"makerFee": 0.0175, "takerFee": 0.045, "usdVolume": 5_000_000.0},
                                         {"makerFee": 0.02, "takerFee": 0.05, "usdVolume": 0.0},
                                         {"makerFee": -0.005, "takerFee": 0.015, "usdVolume": 500_000_000.0}]},
        {"name": APP_SCHEDULE, "tiers": [{"makerFee": 0.25, "takerFee": 0.25, "usdVolume": 0.0}]}]}


def test_percent_converted_to_fraction_and_tiers_sorted(fee_payload):
    f = fee_schedule_from_payload(fee_payload)
    assert [t.volume for t in f.tiers] == [0, 5_000_000, 500_000_000]
    assert f.rate(0, maker=False) == pytest.approx(0.0005) and f.rate(0, maker=True) == pytest.approx(0.0002)
    assert f.rate(6_000_000, maker=False) == pytest.approx(0.00045)
    assert f.rate(1e9, maker=True) == pytest.approx(-0.00005)          # rebate
    app = fee_schedule_from_payload(fee_payload, APP_SCHEDULE)
    assert app.rate(0, maker=True) == app.rate(0, maker=False) == pytest.approx(0.0025)


def test_unknown_or_implausible_schedule_refused(fee_payload):
    with pytest.raises(FeeError, match="available"):
        fee_schedule_from_payload(fee_payload, "Nope")
    fee_payload["feeSchedules"][1]["tiers"][0]["takerFee"] = 25    # 25% would be a unit error
    with pytest.raises(FeeError, match="implausible"):
        fee_schedule_from_payload(fee_payload, APP_SCHEDULE)
    with pytest.raises(FeeError):
        fee_schedule_from_payload({"result": "error"})


def test_volume_tier_follows_trailing_30_days(fee_payload, instruments_payload):
    spec = spec_from_instruments(instruments_payload, "PF_XBTUSD")
    cs = [Candle(i * H, 100, 100, 100, 100, 1) for i in range(4)]
    low = Simulator(spec, cs, "1h", fees=fee_schedule_from_payload(fee_payload), slippage_ticks=0).run(lambda h, p, e: 1.0)
    high = Simulator(spec, cs, "1h", fees=fee_schedule_from_payload(fee_payload, prior_30d_volume=6_000_000),
                     slippage_ticks=0).run(lambda h, p, e: 1.0)
    assert low.fills[0].fee == pytest.approx(100 * 0.0005)
    assert high.fills[0].fee == pytest.approx(100 * 0.00045)


def test_simulator_requires_a_fee_schedule(instruments_payload):
    spec = spec_from_instruments(instruments_payload, "PF_XBTUSD")
    with pytest.raises(TypeError):
        Simulator(spec, [Candle(0, 1, 1, 1, 1, 1)], "1h")
