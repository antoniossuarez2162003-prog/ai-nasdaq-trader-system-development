import datetime as dt

import pandas as pd
import pytest

from nasdaq_trader.contracts import MNQ
from nasdaq_trader.data import rollover, sessions, timeframes
from nasdaq_trader.data.loader import load_ninjatrader, parse_ninjatrader_lines, write_ninjatrader
from nasdaq_trader.data.validation import validate


def ts(s):
    return pd.Timestamp(s, tz="UTC")


# ---------------- sessions ----------------
def test_trading_date_rolls_at_18_et_both_seasons():
    # 22:01 UTC close = 18:00 ET open in EDT (summer) -> next date
    idx = pd.DatetimeIndex([ts("2026-09-14 22:01"), ts("2026-09-14 21:00"), ts("2026-11-16 23:01"), ts("2026-11-16 21:59")])
    d = sessions.trading_date(idx)
    assert str(d[0]) == "2026-09-15" and str(d[1]) == "2026-09-14"
    assert str(d[2]) == "2026-11-17" and str(d[3]) == "2026-11-16"


def test_session_labels_ny_am():
    idx = pd.DatetimeIndex([ts("2026-11-16 14:31"), ts("2026-11-16 08:00"), ts("2026-11-17 01:00")])
    lab = sessions.session_labels(idx)  # 09:30 ET open (EST), 03:00 ET, 20:00 ET
    assert list(lab) == ["NY_AM", "LONDON", "ASIA"]


def test_market_open_minute_rules():
    et = sessions.ET
    assert not sessions.is_market_open_minute(pd.Timestamp("2026-11-18 17:30", tz=et))  # halt
    assert sessions.is_market_open_minute(pd.Timestamp("2026-11-18 18:00", tz=et))
    assert not sessions.is_market_open_minute(pd.Timestamp("2026-11-21 12:00", tz=et))  # Saturday
    assert not sessions.is_market_open_minute(pd.Timestamp("2026-11-20 17:00", tz=et))  # Friday close
    assert sessions.is_market_open_minute(pd.Timestamp("2026-11-22 18:00", tz=et))  # Sunday open


def test_gap_classification_on_synthetic(bars_small):
    gaps = sessions.classify_gaps(bars_small.index)
    cats = {g.category for g in gaps}
    assert cats <= {"MAINTENANCE", "WEEKEND"}
    weekend = [g for g in gaps if g.category == "WEEKEND"]
    # DST weekend: Fri 2026-10-30 21:00 UTC close -> Sun 2026-11-01 23:01 UTC (50h01m)
    assert any(g.gap_minutes == 50 * 60 + 1 for g in weekend)


def test_gap_detects_missing_bars(bars_small):
    df = bars_small.drop(bars_small.index[500:530])
    gaps = sessions.classify_gaps(df.index)
    assert any(g.category == "MISSING_BARS" and g.missing_open_minutes == 30 for g in gaps)


# ---------------- timeframes ----------------
def test_session_4h_schedule_is_anchored_in_et(bars_small):
    h4 = timeframes.resample(bars_small, "4h")
    et_close_hours = sorted(set(h4.index.tz_convert(sessions.ET).hour))
    assert et_close_hours == [2, 6, 10, 14, 17, 22]
    assert set(h4.loc[h4.index.tz_convert(sessions.ET).hour == 17, "expected"]) == {180}
    assert h4["complete"].all()


def test_resample_values_match_manual(bars_small):
    m5 = timeframes.resample(bars_small, "5min")
    t = m5.index[100]
    window = bars_small[(bars_small.index > t - pd.Timedelta(minutes=5)) & (bars_small.index <= t)]
    row = m5.loc[t]
    assert row["open"] == window["open"].iloc[0] and row["close"] == window["close"].iloc[-1]
    assert row["high"] == window["high"].max() and row["low"] == window["low"].min()
    assert row["n_bars"] == 5


@pytest.mark.parametrize("tf", ["5min", "1h", "4h", "1D"])
def test_resample_prefix_invariance(bars_small, tf):
    full = timeframes.resample(bars_small, tf)
    for cut in (1000, 3333, 7000, 11111):
        part = timeframes.resample(bars_small.iloc[:cut], tf)
        assert (part.index <= bars_small.index[cut - 1]).all()
        common = full.loc[part.index]
        pd.testing.assert_frame_equal(part, common, check_freq=False)


def test_align_to_never_uses_future(bars_small):
    h1 = timeframes.resample(bars_small, "1h")
    al = timeframes.align_to(bars_small.index, h1, ["close"], prefix="h1_")
    ok = al["h1_htf_time"].dropna()
    assert (ok.dt.tz_convert(None).to_numpy() <= ok.index.tz_convert(None).to_numpy()).all()
    # value at a bar equals the latest completed hourly close
    t = bars_small.index[2000]
    last = h1[h1.index <= t].iloc[-1]
    assert al.loc[t, "h1_close"] == last["close"]


def _legacy_resample_reference(df, timeframe):
    # verbatim logic of original timeframes.resample_timeframe
    expected = {"5min": 5, "1h": 60, "4h": 240}
    options = {"label": "right", "closed": "right"}
    if timeframe == "4h":
        options["offset"] = "3h"
    grouped = df.resample(timeframe, **options)
    candles = grouped.agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
    counts = grouped["close"].count()
    valid = counts == expected[timeframe]
    if timeframe == "4h":
        valid |= (candles.index.hour == 23) & (counts == 180)
    return candles.loc[valid]


@pytest.mark.parametrize("tf", ["5min", "1h", "4h"])
def test_legacy_mode_replicates_original(bars_small, tf):
    pd.testing.assert_frame_equal(timeframes.resample(bars_small, tf, mode="legacy"),
                                  _legacy_resample_reference(bars_small, tf))


def test_legacy_4h_merges_sessions_in_summer():
    # Documents finding DATA-02: in EDT the legacy 4H candle labelled 23:00 UTC mixes
    # 19:00-21:00 UTC (prior trading day) with 22:00-23:00 UTC (new session).
    from nasdaq_trader.data.synthetic import make_bars
    df = make_bars("2026-09-14 12:00", "2026-09-16 00:00", seed=1)
    leg = timeframes.resample(df, "4h", mode="legacy")
    t = ts("2026-09-15 23:00")
    assert t in leg.index
    contrib = df[(df.index > t - pd.Timedelta(hours=4)) & (df.index <= t)]
    tdates = set(map(str, sessions.trading_date(contrib.index)))
    assert len(tdates) == 2


# ---------------- loader / validation ----------------
SAMPLE = """20260913 220100;29489.5;29489.5;29297.25;29392;1794
20260913 220200;29391.25;29396;29361.25;29373.75;1043
20260913 220300;29372.25;29394.5;29365;29373.5;1239
"""


def test_parse_and_roundtrip(tmp_path):
    df = parse_ninjatrader_lines(SAMPLE.splitlines())
    assert len(df) == 3 and df.index[0] == ts("2026-09-13 22:01")
    p = tmp_path / "x.txt"
    write_ninjatrader(df, p)
    df2, prov = load_ninjatrader(p)
    pd.testing.assert_frame_equal(df, df2)
    assert len(prov.sha256) == 64 and prov.rows == 3


def test_parse_rejects_malformed():
    with pytest.raises(ValueError):
        parse_ninjatrader_lines(["20260913 220100;1;2;3;4"])
    with pytest.raises(ValueError):
        parse_ninjatrader_lines(["2026XX13 220100;1;2;0.5;1;5"])
    with pytest.raises(ValueError):
        parse_ninjatrader_lines(["20260913 220100;1;2;abc;1;5"])


def test_validation_clean_synthetic(bars_small):
    rep = validate(bars_small, MNQ)
    assert rep.passed, rep.errors


def test_validation_catches_errors(bars_small):
    df = bars_small.iloc[:300].copy()
    df = pd.concat([df, df.iloc[[5]]])  # duplicate + unsorted
    df.iloc[10, df.columns.get_loc("high")] = df.iloc[10]["low"] - 1  # OHLC violation
    df.iloc[11, df.columns.get_loc("close")] += 0.1  # off-grid
    df.iloc[12, df.columns.get_loc("volume")] = -1
    rep = validate(df, MNQ)
    text = " ".join(rep.errors)
    for needle in ("duplicate", "sorted", "high/low", "tick grid", "negative volume"):
        assert needle in text


def test_validation_flags_outlier(bars_small):
    df = bars_small.copy()
    i = 3000
    df.iloc[i, df.columns.get_loc("high")] = df.iloc[i]["high"] + 600
    rep = validate(df, MNQ)
    assert any(o["timestamp"] == str(df.index[i]) for o in rep.outliers)
    assert rep.passed  # outliers are warnings, never silently removed


# ---------------- rollover ----------------
def test_third_friday_and_roll():
    assert rollover.third_friday(2026, 12) == dt.date(2026, 12, 18)
    assert rollover.third_friday(2025, 9) == dt.date(2025, 9, 19)
    c = rollover.parse_contract("MNQZ26")
    assert c.code == "MNQZ26" and c.roll_date == dt.date(2026, 12, 10)
    assert c.previous().code == "MNQU26" and c.next().code == "MNQH27"
    assert rollover.front_contract(dt.date(2026, 9, 9)).code == "MNQU26"
    assert rollover.front_contract(dt.date(2026, 9, 10)).code == "MNQZ26"


def test_front_month_report_flags_pre_roll_bars():
    from nasdaq_trader.data.synthetic import make_bars
    df = make_bars("2026-09-08 22:00", "2026-09-12 00:00", seed=2)
    rep = rollover.front_month_report(df.index, rollover.parse_contract("MNQZ26"))
    assert rep["bars_before_front"] > 0 and rep["front_fraction"] < 1


def test_back_adjust_removes_roll_gap():
    from nasdaq_trader.data.synthetic import make_bars
    a = make_bars("2026-09-01 22:00", "2026-09-12 00:00", seed=5)
    b = a.copy()
    b[["open", "high", "low", "close"]] += 150.0  # next contract trades at a premium
    cont = rollover.back_adjust([(rollover.parse_contract("MNQU26"), a), (rollover.parse_contract("MNQZ26"), b)])
    assert set(cont["contract"]) == {"MNQU26", "MNQZ26"}
    jumps = cont["close"].diff().abs()
    assert jumps.max() < 150  # the artificial 150-point roll gap is gone
    assert cont.index.is_monotonic_increasing and not cont.index.duplicated().any()


def test_writer_roundtrip_exact(tmp_path):
    from nasdaq_trader.data.loader import load_ninjatrader, write_ninjatrader
    from nasdaq_trader.data.synthetic import make_bars
    df = make_bars("2026-10-05 22:00", "2026-10-07 00:00", seed=2, start_price=20031.25)
    f = tmp_path / "x.txt"
    write_ninjatrader(df, f)
    back, _ = load_ninjatrader(f, kind="SYNTHETIC")
    assert (back[["open", "high", "low", "close"]].to_numpy() == df[["open", "high", "low", "close"]].to_numpy()).all()


def test_restore_tick_precision_recovers_one_decimal_rounding():
    import numpy as np
    import pandas as pd
    import pytest

    from nasdaq_trader.data.loader import restore_tick_precision

    true = pd.DataFrame({"open": [25625.25, 25567.75, 25600.0], "high": [25626.5, 25568.25, 25600.5],
                         "low": [25625.0, 25567.5, 25599.75], "close": [25625.75, 25568.0, 25600.25]})
    printed = true.round(1)                      # what a 1-decimal source shows (x.25 -> x.2, x.75 -> x.8)
    fixed, rep = restore_tick_precision(printed)
    assert np.array_equal(fixed.to_numpy(), true.to_numpy())
    assert rep["corrected"] > 0 and rep["max_correction_points"] <= 0.05 + 1e-9

    bad = true.copy()
    bad.loc[0, "close"] = 25625.13                # genuinely off grid: must not be "repaired"
    with pytest.raises(ValueError):
        restore_tick_precision(bad)


def test_portable_path_hides_user_and_machine_locations(tmp_path):
    from pathlib import Path

    from nasdaq_trader.data.loader import portable_path
    root = tmp_path / "proj"
    (root / "OOS_DATA").mkdir(parents=True)
    f = root / "OOS_DATA" / "MNQ_SEP25.txt"
    f.write_text("x")
    assert portable_path(f, root=root) == "<PROJECT_ROOT>/OOS_DATA/MNQ_SEP25.txt"
    assert portable_path(Path.home() / "Downloads" / "a.csv", root=root) == "<USER_HOME>/Downloads/a.csv"
    other = portable_path("/mnt/usb/some/dir/b.csv", root=root)
    assert other == "<EXTERNAL>/b.csv"
    for out in (portable_path(f, root=root), other):
        assert str(tmp_path) not in out and str(Path.home()) not in out
