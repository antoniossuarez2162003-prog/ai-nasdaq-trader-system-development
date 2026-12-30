import numpy as np
import pandas as pd
import pytest

from nasdaq_trader.data.synthetic import make_bars
from nasdaq_trader.research import bracket
from nasdaq_trader.research.eventstudy import (BASE, STRESS, BarArrays, evaluate_events, random_time_null,
                                               summarize)
from nasdaq_trader.research.hypotheses import REGISTRY, Ctx


def _bars(prices, start="2026-10-06 13:31", freq="1min"):
    idx = pd.date_range(start, periods=len(prices), freq=freq, tz="UTC")
    p = np.asarray(prices, float)
    return pd.DataFrame({"open": p, "high": p + 1, "low": p - 1, "close": p, "volume": 100.0}, index=idx)


def test_cost_points():
    assert BASE.points == pytest.approx(1.5)      # $2 commission = 1 pt, plus 2 ticks
    assert STRESS.points == pytest.approx(2.5)    # $3 commission = 1.5 pt, plus 4 ticks


def test_entry_next_open_exit_last_bar_before_target_and_no_overlap():
    df = _bars(np.arange(100, 160))
    df["open"] = df["close"] - 0.5
    ev = pd.DataFrame({"time": [df.index[5], df.index[7], df.index[30]], "direction": [1, 1, -1]})
    ev["exit_time"] = ev["time"] + pd.Timedelta(minutes=10)
    tr = evaluate_events(df, ev)
    assert len(tr) == 2                                  # the second event overlaps the first and is skipped
    t0 = tr.iloc[0]
    assert t0["entry_time"] == df.index[6] and t0["entry"] == df["open"].iat[6]
    assert t0["exit_time"] == df.index[15] and t0["exit"] == df["close"].iat[15]
    assert t0["gross_pts"] == pytest.approx(df["close"].iat[15] - df["open"].iat[6])
    assert t0["net_pts"] == pytest.approx(t0["gross_pts"] - 1.5)
    assert tr.iloc[1]["direction"] == -1


def test_exit_truncated_at_trading_day_end_unless_cross_day_allowed():
    # 16:50-17:00 ET bars, then the next session from 18:00 ET (EDT: 20:50 UTC .. 21:00, 22:01 ..)
    a = pd.date_range("2026-10-06 20:51", periods=10, freq="1min", tz="UTC")
    b = pd.date_range("2026-10-06 22:01", periods=30, freq="1min", tz="UTC")
    idx = a.append(b)
    p = np.arange(len(idx), dtype=float) + 100
    df = pd.DataFrame({"open": p, "high": p, "low": p, "close": p, "volume": 1.0}, index=idx)
    ev = pd.DataFrame({"time": [idx[2]], "direction": [1], "exit_time": [idx[2] + pd.Timedelta(minutes=120)]})
    same_day = evaluate_events(df, ev)
    assert same_day.iloc[0]["exit_time"] == idx[9]
    cross = evaluate_events(df, ev, allow_cross_day=True)
    assert cross.iloc[0]["exit_time"] == idx[-1]
    stale = pd.DataFrame({"time": [idx[9]], "direction": [1], "exit_time": [idx[9] + pd.Timedelta(minutes=30)]})
    assert evaluate_events(df, stale, allow_cross_day=True).empty     # next bar is 61 minutes later


def _fake_trades(x, days):
    return pd.DataFrame({"net_pts": x, "gross_pts": x + 1.5, "direction": 1, "tdate": days})


def test_day_block_bootstrap_detects_clear_edge_and_not_noise():
    rng = np.random.default_rng(1)
    days = np.repeat(np.arange(60), 3)
    s_pos = summarize(_fake_trades(rng.normal(3, 5, 180), days))
    s_null = summarize(_fake_trades(rng.normal(0, 5, 180), days))
    assert s_pos["p_boot_one_sided"] < 0.01 and s_pos["ci95_mean_pts"][0] > 0
    assert s_null["p_boot_one_sided"] > 0.05
    assert s_pos["mde_pts_80pct_power"] == pytest.approx(2.486 * s_pos["sd_pts"] / np.sqrt(180), rel=1e-3)


def test_random_time_null_rejects_planted_timing_and_accepts_random_timing():
    df = make_bars("2026-10-05 00:00", "2026-10-24 00:00", seed=3)
    b = BarArrays(df)
    rng = np.random.default_rng(0)
    rth = np.nonzero((b.mod >= 600) & (b.mod < 900))[0]
    cand = rng.choice(rth, 400, replace=False)
    fwd = np.array([df["close"].iat[min(i + 30, len(df) - 1)] - df["open"].iat[i + 1] for i in cand])
    def ev_for(idx):
        return pd.DataFrame({"time": df.index[idx], "direction": 1,
                             "exit_time": df.index[idx] + pd.Timedelta(minutes=30)})
    rand_tr = evaluate_events(df, ev_for(np.sort(cand[:120])), b=b)
    planted = np.sort(cand[np.argsort(fwd)[-120:]])          # uses the future: must look "too good"
    good_tr = evaluate_events(df, ev_for(planted), b=b)
    p_rand = random_time_null(df, rand_tr, runs=500, b=b)["p_null_one_sided"]
    p_good = random_time_null(df, good_tr, runs=500, b=b)["p_null_one_sided"]
    assert p_good < 0.01
    assert p_rand > 0.01


def test_bracket_stop_first_gap_and_trade_through():
    o = np.array([100, 100, 100, 100.0])
    h = np.array([101, 103, 104, 110.0])
    l = np.array([99, 95, 99, 99.0])
    c = o.copy()
    # bar 1 touches both the stop (96) and the target (102): stop first, filled 1 tick worse
    pos, px, why, net, ep = bracket.simulate(o, h, l, c, 0, 1, 96.0, 102.0, 3)
    assert (pos, why, px, ep) == (1, "STOP", 95.75, 100.25)
    assert net == pytest.approx((95.75 - 100.25) * 2 - 2)
    # target needs a trade-through of 1 tick: high 102.0 is not enough, 102.25 is
    h2 = np.array([101, 102.0, 102.25, 103])
    l2 = np.array([99.5, 99.5, 99.5, 99.5])
    pos, px, why, _, _ = bracket.simulate(o, h2, l2, c, 0, 1, 90.0, 102.0, 3)
    assert (pos, why, px) == (2, "TARGET", 102.0)
    # gap through the stop fills at the open
    o3 = np.array([100, 90, 90, 90.0])
    pos, px, why, _, _ = bracket.simulate(o3, o3 + 1, o3 - 1, o3, 0, 1, 96.0, 110.0, 3)
    assert (pos, why, px) == (1, "STOP", 89.75)
    assert bracket.round_target(100.25, 96.0, 3.0, 1) == pytest.approx(113.0)


@pytest.fixture(scope="module")
def synth():
    return make_bars("2026-08-24 22:00", "2026-10-24 00:00", seed=11, vol_points=6.0)


@pytest.mark.parametrize("hyp", REGISTRY, ids=[h.hid for h in REGISTRY])
def test_detectors_are_prefix_invariant(synth, hyp):
    full = hyp.detector(Ctx(synth))
    assert set(full.columns) >= {"time", "direction", "exit_time"}
    assert set(full["direction"].unique()) <= {-1, 1}
    for cut in ("2026-10-08 15:47", "2026-10-21 18:03"):
        part = synth[synth.index <= pd.Timestamp(cut, tz="UTC")]
        ev = hyp.detector(Ctx(part))
        ref = full[full["time"] <= part.index[-1]]
        pd.testing.assert_frame_equal(ev[["time", "direction"]].reset_index(drop=True),
                                      ref[["time", "direction"]].reset_index(drop=True))
