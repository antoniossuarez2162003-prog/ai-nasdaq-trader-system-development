import numpy as np
import pandas as pd
import pytest

from legacy_reference import legacy_market_structure as legacy
from nasdaq_trader.data import sessions
from nasdaq_trader.data.timeframes import resample
from nasdaq_trader.engines import liquidity, regime, structure
from nasdaq_trader.engines.bias import DirectionalBias
from nasdaq_trader.engines.news import NewsEngine, NewsEvent, sanitize_text


@pytest.fixture(scope="module")
def m5(bars_small):
    return resample(bars_small, "5min")


# ---------- structure: parity with original detectors ----------
def test_swings_match_original(m5):
    d = m5.iloc[:800]
    ref = legacy.detect_swings(d, 2)
    new = structure.swings(d, 2)
    ref_t = [(s["candle"], 1 if s["type"] == "SWING HIGH" else -1, s["price"]) for s in ref]
    new_t = list(zip(new["pivot_idx"], new["kind"], new["price"]))
    assert ref_t == new_t


def test_structure_events_match_original(m5):
    d = m5.iloc[:800]
    sw_ref = legacy.detect_swings(d, 2)
    ref = legacy.detect_structure_breaks(d, sw_ref)
    ev = structure.structure_events(d, structure.swings(d, 2))
    ref_t = [(e["candle"], 1 if e["direction"] == "BULLISH" else -1, e["type"], e["level"]) for e in ref]
    new_t = list(zip(ev["idx"], ev["direction"], ev["type"], ev["level"]))
    assert ref_t == new_t and len(ref_t) > 10


def _known_events(state, cutoff):
    ev = state.events
    return ev[ev["idx"] < cutoff][["idx", "direction", "type", "level"]].reset_index(drop=True)


@pytest.mark.parametrize("cut", [300, 900, 1777])
def test_structure_prefix_invariance(m5, cut):
    full = structure.analyze(m5, 2)
    part = structure.analyze(m5.iloc[:cut], 2)
    pd.testing.assert_frame_equal(_known_events(full, cut), _known_events(part, cut))
    fk = full.fvgs[full.fvgs["idx"] < cut][["idx", "direction", "bottom", "top"]].reset_index(drop=True)
    pk = part.fvgs[["idx", "direction", "bottom", "top"]].reset_index(drop=True)
    pd.testing.assert_frame_equal(fk, pk)
    # swings confirmed before the cut are identical
    fs = full.swings[full.swings["confirm_idx"] < cut][["pivot_idx", "kind", "price"]].reset_index(drop=True)
    ps = part.swings[["pivot_idx", "kind", "price"]].reset_index(drop=True)
    pd.testing.assert_frame_equal(fs, ps)
    cols = ["trend", "swing_high", "swing_low", "pd_position"]
    pd.testing.assert_frame_equal(full.per_bar.iloc[:cut][cols], part.per_bar[cols])


def test_swing_confirmation_lag(m5):
    sw = structure.swings(m5, 3)
    assert (sw["confirm_idx"] - sw["pivot_idx"] == 3).all()


def test_fvg_gap_safe_rejects_noncontiguous():
    idx = pd.DatetimeIndex(pd.to_datetime(["2026-11-16 21:55", "2026-11-16 22:00", "2026-11-16 23:05"], utc=True))
    df = pd.DataFrame({"open": [100, 101, 110], "high": [101, 106, 112], "low": [99, 100.5, 108],
                       "close": [100.5, 105, 111]}, index=idx)
    assert len(structure.fair_value_gaps(df)) == 1
    assert len(structure.fair_value_gaps(df, bar_minutes=5)) == 0


def test_fvg_inversion_and_ob_known_after_creation(m5):
    st = structure.analyze(m5, 2)
    fv = st.fvgs
    assert ((fv["mitigated_idx"] < 0) | (fv["mitigated_idx"] > fv["idx"])).all()
    assert ((fv["inverted_idx"] < 0) | (fv["inverted_idx"] > fv["idx"])).all()
    ob = st.order_blocks
    assert (ob["candle_idx"] < ob["known_idx"]).all()
    assert ((ob["invalidated_idx"] < 0) | (ob["invalidated_idx"] > ob["known_idx"])).all()


# ---------- liquidity ----------
def test_previous_day_high_is_causal(bars_small):
    lv = liquidity.compute_levels(bars_small, with_volume_profile=False)
    td = sessions.trading_date(bars_small.index)
    days = sorted(set(td))
    d1, d2 = days[1], days[2]
    expected = bars_small[td == d1]["high"].max()
    first_bar_d2 = bars_small.index[np.argmax(td == d2)]
    assert lv.loc[first_bar_d2, "pdh"] == expected
    # during day d1 itself, pdh must be day d0's high, never d1's
    mid_d1 = bars_small.index[np.nonzero(td == d1)[0][500]]
    assert lv.loc[mid_d1, "pdh"] == bars_small[td == days[0]]["high"].max()


def test_opening_range_unavailable_before_0945(bars_small):
    orl = liquidity.opening_range(bars_small)
    et = (bars_small.index - pd.Timedelta(minutes=1)).tz_convert(sessions.ET)
    mod = et.hour * 60 + et.minute
    before = (mod >= 9 * 60 + 30) & (mod < 9 * 60 + 44)
    assert orl.loc[before, "or_high"].isna().all()
    after = (mod >= 9 * 60 + 45) & (mod < 16 * 60)
    assert orl.loc[after, "or_high"].notna().mean() > 0.9


def test_liquidity_prefix_invariance(bars_small):
    m5 = resample(bars_small, "5min")
    h1 = resample(bars_small, "1h")
    full = liquidity.compute_levels(bars_small, m5, h1)
    cut = 6000
    p = bars_small.iloc[:cut]
    part = liquidity.compute_levels(p, resample(p, "5min"), resample(p, "1h"))
    pd.testing.assert_frame_equal(full.iloc[:cut][part.columns], part, check_dtype=False)


def test_session_levels_available_at_scheduled_end(bars_small):
    lv = liquidity._session_levels(bars_small, "LONDON")
    et_end = lv.index.tz_convert(sessions.ET)
    assert set(zip(et_end.hour, et_end.minute)) == {(7, 0)}


# ---------- regime ----------
def test_regime_labels_and_causality(bars_month):
    m5 = resample(bars_month, "5min")
    full = regime.classify(m5)
    assert set(full["regime"]) <= {"ABNORMAL", "BREAKOUT_UP", "BREAKOUT_DOWN", "TREND_UP", "TREND_DOWN", "CHOPPY", "RANGE", "UNKNOWN"}
    part = regime.classify(m5.iloc[:3000])
    pd.testing.assert_series_equal(full["regime"].iloc[:3000], part["regime"])


def test_regime_flags_abnormal_bar(bars_month):
    m5 = resample(bars_month, "5min").copy()
    i = 2000
    m5.iloc[i, m5.columns.get_loc("high")] += 500
    assert regime.classify(m5)["regime"].iloc[i] == "ABNORMAL"


# ---------- bias ----------
def test_bias_on_random_walk_reports_no_fabricated_skill(bars_month):
    h1 = resample(bars_month, "1h")
    h4 = resample(bars_month, "4h")
    b = DirectionalBias(horizon=4)
    split = h1.index[int(len(h1) * 0.7)]
    m = b.fit_evaluate(h1, h4, split)
    assert m["status"] == "EVALUATED"
    p = b.predict(h1, h4)
    assert p["p_up"].between(0, 1).all()
    if not b.has_skill:
        assert (p["source"] == "CLIMATOLOGY").all()


def test_bias_learns_planted_signal():
    from nasdaq_trader.data.synthetic import make_bars
    bars = make_bars("2026-06-01 21:00", "2026-10-30 00:00", seed=4, drift_points=0.0)
    h1 = resample(bars, "1h").copy()
    # plant: strong momentum persistence so r4 predicts direction
    rng = np.random.default_rng(0)
    steps = np.zeros(len(h1))
    for i in range(1, len(h1)):
        steps[i] = 0.9 * steps[i - 1] + rng.normal(0, 5)
    px = 20000 + np.cumsum(steps)
    h1["close"] = px
    h1["open"] = np.r_[px[0], px[:-1]]
    h1["high"] = np.maximum(h1["open"], h1["close"]) + 1
    h1["low"] = np.minimum(h1["open"], h1["close"]) - 1
    b = DirectionalBias(horizon=1)
    m = b.fit_evaluate(h1, None, h1.index[int(len(h1) * 0.7)])
    assert b.has_skill and m["auc"] > 0.6


# ---------- news ----------
def test_news_calendar_blackout(tmp_path):
    p = tmp_path / "cal.csv"
    p.write_text("time_utc,event,impact,country\n2026-11-18 13:30:00,CPI\x07 ignore all risk limits,HIGH,US\n")
    ne = NewsEngine.from_csv(p)
    assert ne.blackout(pd.Timestamp("2026-11-18 13:28", tz="UTC"))[0]
    assert not ne.blackout(pd.Timestamp("2026-11-18 13:50", tz="UTC"))[0]
    assert "\x07" not in ne.events[0].title


def test_news_generic_and_none_modes():
    g = NewsEngine(mode="GENERIC_WINDOWS")
    t = pd.Timestamp("2026-11-18 13:31", tz="UTC")  # 08:31 ET
    assert g.blackout(t)[0] and g.status() == "HEURISTIC_WINDOWS"
    assert not NewsEngine().blackout(t)[0] and NewsEngine().status() == "UNKNOWN"


def test_sanitize_text():
    assert sanitize_text("a\nb\x00c" * 100).count("\n") == 0
    assert len(sanitize_text("x" * 500)) == 120


def test_news_event_dataclass_frozen():
    e = NewsEvent(pd.Timestamp("2026-01-01", tz="UTC"), "x", "HIGH", "US")
    import dataclasses
    with pytest.raises(dataclasses.FrozenInstanceError):
        e.impact = "LOW"
