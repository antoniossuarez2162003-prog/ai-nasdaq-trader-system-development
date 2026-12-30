import time

import pandas as pd
import pytest

from legacy_reference import legacy_ema_v5, legacy_ict
from nasdaq_trader.data.synthetic import make_bars
from nasdaq_trader.strategies.ema_v5 import EmaV5
from nasdaq_trader.strategies.ict_mtf import IctMtf


@pytest.fixture(scope="module")
def trend_bars():
    # long enough for 1H EMA200 warm-up; mild drift so both trend states occur
    return make_bars("2026-09-13 21:00", "2026-10-24 00:00", seed=21, vol_points=3.0)


@pytest.mark.parametrize("variant,hf", [("V5", None), ("V5B", "B"), ("V5C", "C")])
def test_v5_faithful_matches_original_exactly(trend_bars, variant, hf):
    ref = legacy_ema_v5.generate_signals(trend_bars, hour_filter=hf)
    new = EmaV5(variant, mode="faithful").generate(trend_bars)
    assert len(ref) > 5
    assert [(r["signal_time"], 1 if r["direction"] == "BUY" else -1, r["stop"]) for r in ref] == \
           [(s.time, s.direction, s.stop) for s in new]


def test_v5_faithful_has_lookahead_and_causal_does_not(trend_bars):
    """STRAT-01 evidence: faithful signals at time t change when bar t+1 is unknown."""
    faithful = EmaV5("V5", mode="faithful")
    causal = EmaV5("V5", mode="causal")
    full_f = faithful.generate(trend_bars)
    violations = 0
    for s in full_f[:40]:
        cut = trend_bars.index.get_loc(s.time) + 1  # data ends exactly at the signal bar
        part = faithful.generate(trend_bars.iloc[:cut])
        if s.time not in {p.time for p in part}:
            violations += 1
    assert violations > 0
    full_c = causal.generate(trend_bars)
    for s in full_c[:40]:
        cut = trend_bars.index.get_loc(s.time) + 1
        part = causal.generate(trend_bars.iloc[:cut])
        assert (s.time, s.direction, s.stop) in {(p.time, p.direction, p.stop) for p in part}


def test_ict_faithful_legacytf_matches_original_loop():
    bars = make_bars("2026-09-14 21:00", "2026-09-19 00:00", seed=8, vol_points=3.0)
    t0 = time.time()
    ref = legacy_ict.signals(bars)
    new = IctMtf(tf_mode="legacy", mode="faithful").generate(bars)
    assert len(ref) >= 3, f"reference produced {len(ref)} signals ({time.time()-t0:.1f}s)"
    assert ref == [(s.time, s.direction, s.stop) for s in new]


def test_ict_causal_prefix_invariance():
    bars = make_bars("2026-09-14 21:00", "2026-09-26 00:00", seed=9, vol_points=3.0)
    strat = IctMtf(tf_mode="session", mode="causal")
    full = strat.generate(bars)
    assert len(full) > 0
    for s in full[:25]:
        cut = bars.index.get_loc(s.time) + 1
        part = strat.generate(bars.iloc[:cut])
        assert (s.time, s.direction, s.stop) in {(p.time, p.direction, p.stop) for p in part}


def test_ict_nyam_filter_subset():
    bars = make_bars("2026-09-14 21:00", "2026-09-26 00:00", seed=9, vol_points=3.0)
    allsig = IctMtf().generate(bars)
    ny = IctMtf(session="NY_AM").generate(bars)
    et = pd.DatetimeIndex([s.time for s in ny]) - pd.Timedelta(minutes=1)
    et = et.tz_convert("America/New_York")
    assert all((9 * 60 + 30) <= h * 60 + m < 12 * 60 for h, m in zip(et.hour, et.minute))
    assert len(ny) <= len(allsig)
