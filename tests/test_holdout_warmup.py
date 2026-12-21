"""Warm-up framing for the one-shot holdout: in-sample bars seed indicators, only the window is evaluated."""
import numpy as np
import pandas as pd
import pytest

from nasdaq_trader.research.holdout import warmup_frame

COLS = ["open", "high", "low", "close", "volume"]


def frame(start, periods, base, freq="1min"):
    idx = pd.date_range(start, periods=periods, freq=freq, tz="UTC", name="timestamp")
    c = base + np.arange(periods) * 0.25
    return pd.DataFrame({"open": c, "high": c + 1, "low": c - 1, "close": c, "volume": 10}, index=idx)[COLS]


START, END = pd.Timestamp("2026-11-22 23:00", tz="UTC"), pd.Timestamp("2026-11-23 01:00", tz="UTC")


def test_warmup_bars_precede_window_and_window_comes_only_from_eval_source():
    warm_src = frame("2026-11-22 20:00", 360, 20000.0)    # runs past START: those bars must not be used
    eval_src = frame("2026-11-22 22:00", 240, 30000.0)    # starts before START: those bars must not be used
    df, info = warmup_frame(warm_src, eval_src, START, END, warmup_days=1)
    warm, win = df[df.index < START], df[df.index >= START]
    assert (warm["close"] < 30000).all() and len(warm) == 180         # 20:00 -> 22:59 from warm_src only
    assert (win["close"] >= 30000).all() and len(win) == 120          # 23:00 -> 00:59 from eval_src only
    assert df.index.is_monotonic_increasing and not df.index.has_duplicates
    assert df.index.max() < END
    assert info["warm_bars"] == 180 and info["eval_bars"] == 120
    assert info["warm_last"] < START <= info["eval_first"]


def test_warmup_window_length_is_respected():
    warm_src = frame("2026-11-20 00:00", 4000, 20000.0)
    df, info = warmup_frame(warm_src, frame("2026-11-22 23:00", 120, 30000.0), START, END, warmup_days=1)
    assert info["warm_first"] >= START - pd.Timedelta(days=1)


def test_columns_must_match():
    eval_src = frame("2026-11-22 23:00", 120, 30000.0).drop(columns="volume")
    with pytest.raises(ValueError, match="columns"):
        warmup_frame(frame("2026-11-22 20:00", 180, 20000.0), eval_src, START, END, warmup_days=1)


def test_missing_warmup_is_an_error_not_a_silent_cold_start():
    with pytest.raises(ValueError, match="warm-up"):
        warmup_frame(frame("2026-11-10 00:00", 60, 20000.0), frame("2026-11-22 23:00", 120, 30000.0),
                     START, END, warmup_days=1)


def test_empty_window_is_an_error():
    with pytest.raises(ValueError, match="window"):
        warmup_frame(frame("2026-11-22 20:00", 180, 20000.0), frame("2026-11-24 00:00", 60, 30000.0),
                     START, END, warmup_days=1)
