import math
import random

import pytest

from kraken_perps.contracts import spec_from_instruments
from kraken_perps.fees import FeeSchedule
from kraken_perps.market_data import Candle, FundingRate
from kraken_perps.research import s1
from kraken_perps.research.stats import block_bootstrap_p, daily_returns, holm, sharpe
from kraken_perps.sim import RiskLimits, Simulator

H, D = 3_600_000, 86_400_000


def candles(closes, start=0):
    return [Candle(start + i * H, c, c + 1, c - 1, c, 1.0) for i, c in enumerate(closes)]


def test_guard_refuses_excluded_and_holdout_data():
    with pytest.raises(s1.StudyGuardError):
        s1.guard_period("HOLDOUT")
    late = Candle(s1.FORBIDDEN_FROM, 1, 1, 1, 1, 1)
    early = Candle(s1.PERIODS["DISCOVERY"][0], 1, 1, 1, 1, 1)
    assert s1.slice_for([early, late], "CONFIRMATION") == [early]
    assert s1.slice_for([early, late], "DISCOVERY") == [early]


def test_signals_use_only_past_data():
    up = candles([100 + i for i in range(200)])
    assert s1.signal("H1_TSMOM", up, [], 0) == 1
    assert s1.signal("H2_REVERSAL", up, [], 0) == -1
    assert s1.signal("H1_TSMOM", up[:100], [], 0) is None          # not enough history
    gap = up[:50] + [Candle(c.time_ms + 5 * H, c.open, c.high, c.low, c.close, 1) for c in up[50:]]
    assert s1.signal("H1_TSMOM", gap, [], 0) is None               # exact 168h-back bar missing


def test_carry_uses_funding_known_at_decision_time_only():
    hist = candles([100] * 30)
    now = hist[-1].time_ms + H
    past = [FundingRate(now - k * H, 5e-5, 0) for k in range(24)]
    future = [FundingRate(now + k * H, -5e-5, 0) for k in range(1, 50)]
    assert s1.signal("H3_CARRY", hist, sorted(past + future, key=lambda f: f.time_ms), 0) == -1
    assert s1.signal("H3_CARRY", hist, past[:10], 0) is None


def test_donchian_breakout_and_hold():
    flat = [100.0] * 481
    assert s1.signal("H4_DONCHIAN", candles(flat + [105]), [], 0) == 1
    assert s1.signal("H4_DONCHIAN", candles(flat + [95]), [], 0) == -1
    assert s1.signal("H4_DONCHIAN", candles(flat + [100]), [], -1) == -1


def test_strategy_decides_only_at_midnight_and_sizes_about_1x(instruments_payload):
    spec = spec_from_instruments(instruments_payload, "PF_XBTUSD")
    cs = candles([100 + i * 0.1 for i in range(24 * 10)])
    st = {}
    strat = s1.make_strategy("H1_TSMOM", spec, [], 0, st, direction_fn=lambda h, d: 1)
    res = Simulator(spec, cs, "1h", FeeSchedule.flat(0), limits=RiskLimits(max_leverage=3)).run(strat)
    assert st["direction_changes"] == 1 and len(res.fills) == 1
    assert (res.fills[0].time_ms) % D == 0
    assert res.fills[0].qty == pytest.approx(spec.round_qty(1000 / cs[23].close))  # decided on the 23:00 bar


def test_daily_returns_and_closing_adjustment():
    curve = [(D, 100.0), (D + H, 101.0), (2 * D, 110.0), (3 * D, 99.0)]
    assert daily_returns(curve, D, 3 * D) == pytest.approx([0.1, -0.1])
    assert daily_returns(curve, D, 3 * D, final_adjust=-11)[-1] == pytest.approx(-0.2)


def test_bootstrap_detects_strong_signal_and_not_noise():
    rng = random.Random(1)
    strong = [0.01 + rng.gauss(0, 0.01) for _ in range(200)]
    noise = [rng.gauss(0, 0.01) for _ in range(200)]
    assert block_bootstrap_p(strong, n=2000) < 0.01
    assert block_bootstrap_p(noise, n=2000) > 0.05
    assert block_bootstrap_p(strong, n=500) == block_bootstrap_p(strong, n=500)   # seeded


def test_holm_and_sharpe():
    adj = holm({"a": 0.01, "b": 0.04, "c": 0.03, "d": float("nan")})
    assert adj == {"a": 0.04, "c": 0.09, "b": 0.09, "d": 1.0}
    assert math.isnan(sharpe([0.01]))
    assert sharpe([0.01, -0.01, 0.01, -0.01]) == pytest.approx(0.0)
