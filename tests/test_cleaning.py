import numpy as np
import pandas as pd

from nasdaq_trader.data.cleaning import closed_market_mask, drop_closed_market_bars
from nasdaq_trader.research.hypotheses import Ctx


def _week(start="2026-10-05 22:01", days=8):
    # 1-minute bars Sunday evening .. following Monday, Globex hours only (EDT: open 22:00 UTC, break 21:00-22:00)
    idx = pd.date_range(start, periods=days * 1440, freq="1min", tz="UTC")
    idx = idx[~closed_market_mask(idx)]
    p = 20000 + np.cumsum(np.random.default_rng(0).normal(0, 1, len(idx)))
    return pd.DataFrame({"open": p, "high": p + 1, "low": p - 1, "close": p, "volume": 10.0}, index=idx)


def test_mask_flags_weekend_and_daily_break_only():
    idx = pd.DatetimeIndex(["2026-10-10 16:00", "2026-10-11 16:00", "2026-10-11 22:01",
                            "2026-10-12 21:30", "2026-10-12 14:00"], tz="UTC")   # Sat, Sun, Sun 18:00 ET, break, Mon
    assert closed_market_mask(idx).tolist() == [True, True, False, True, False]


def test_stray_sunday_print_breaks_monday_previous_day_and_cleaning_restores_it():
    df = _week("2026-10-04 22:01", days=8)          # Sun 10-04 evening .. Mon 10-12
    stray = df.iloc[[0]].copy()
    stray.index = pd.DatetimeIndex(["2026-10-11 16:00"], tz="UTC")   # Sunday 12:00 ET, Globex closed
    dirty = pd.concat([df, stray]).sort_index()
    monday = np.datetime64("2026-10-12")
    assert not Ctx(dirty).day.loc[monday, "prev_full"]               # the defect the review found
    clean, dropped = drop_closed_market_bars(dirty)
    assert len(dropped) == 1 and dropped[0].startswith("2026-10-11 16:00")
    assert Ctx(clean).day.loc[monday, "prev_full"]
    assert Ctx(clean).day.loc[monday, "prev_rth_close"] == Ctx(df).day.loc[monday, "prev_rth_close"]
