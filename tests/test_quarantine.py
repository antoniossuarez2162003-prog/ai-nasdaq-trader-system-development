import pandas as pd
import pytest

from nasdaq_trader.data.registry import (PHASE_N_SPLITS, QUARANTINE_WINDOWS, QuarantineError, guard,
                                         quarantine_mask, split)


def _frame(start, periods):
    idx = pd.date_range(start, periods=periods, freq="1min", tz="UTC")
    return pd.DataFrame({"close": range(periods)}, index=idx)


def test_quarantine_covers_the_evaluated_holdout_exactly():
    h = split("HOLDOUT_NQ_PROXY")
    (_, a, b), = QUARANTINE_WINDOWS
    assert pd.Timestamp(a) <= pd.Timestamp(h.start_utc) and pd.Timestamp(b) >= pd.Timestamp(h.end_utc)


def test_guard_rejects_any_quarantined_bar_for_research():
    f = _frame("2026-11-21 23:58", 5)          # last 3 bars are inside the window
    assert quarantine_mask(f.index).sum() == 3
    with pytest.raises(QuarantineError):
        guard(f)
    with pytest.raises(QuarantineError):
        guard(_frame("2026-12-17 23:59", 1))


def test_guard_passes_clean_frames_and_exempt_integrity_work():
    assert guard(_frame("2026-11-21 00:00", 60)) is not None
    assert guard(_frame("2026-12-18 00:00", 60)) is not None
    assert guard(_frame("2026-12-01 00:00", 60), purpose="DATA_INTEGRITY") is not None
    with pytest.raises(ValueError):
        guard(_frame("2026-11-21 00:00", 1), purpose="OPTIMISE")


def test_phase_n_splits_never_touch_the_quarantine():
    for s in PHASE_N_SPLITS:
        f = pd.date_range(s.start_utc, s.end_utc, freq="1h", inclusive="left")
        assert quarantine_mask(f).sum() == 0
