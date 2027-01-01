"""Regression tests for the two JARVIS V2 defects (root causes in research/breakdown.py)."""
import numpy as np
import pandas as pd
import pytest

from nasdaq_trader.data.synthetic import make_bars
from nasdaq_trader.research.breakdown import (breakdown, h19_window_diagnostics, to_trading_day,
                                              vol_regime_labels)
from nasdaq_trader.research.eventstudy import BASE, evaluate_events
from nasdaq_trader.research.hypotheses import Ctx
from nasdaq_trader.research.hypotheses_jv2 import h18_mtf_confluence, h19_daily_trend_regime


@pytest.fixture(scope="module")
def synth():
    return make_bars("2026-09-01", "2026-10-30", seed=21, vol_points=5.0)


def _old_label(x, d):
    """The frozen lookup in tools/jv2_mnq_runs.py (reproduced here to pin the defect)."""
    r = x.day.loc[d] if d in x.day.index else None
    return "UNKNOWN" if r is None or not np.isfinite(r["prev_rv"]) or not np.isfinite(r["rv_med20"]) else "OK"


def test_defect_b_integer_trading_dates_missed_the_day_table(synth):
    x = Ctx(synth)
    tr = evaluate_events(synth, h18_mtf_confluence(x), BASE)
    assert len(tr) > 20 and np.issubdtype(tr["tdate"].dtype, np.integer)
    assert {_old_label(x, d) for d in tr["tdate"]} == {"UNKNOWN"}            # the defect, reproduced
    labels = vol_regime_labels(x, tr["tdate"])
    assert {"HIGH", "LOW"} <= set(labels)                                    # fixed: real regimes
    # days before 10 prior sessions exist are legitimately UNKNOWN, and only those
    for d, lab in zip(tr["tdate"], labels):
        r = x.day.loc[to_trading_day(d)]
        assert (lab == "UNKNOWN") == (not np.isfinite(r["rv_med20"]) or not np.isfinite(r["prev_rv"]))


def test_defect_b_label_is_causal(synth):
    """The label for a date depends only on data before that date."""
    x_full = Ctx(synth)
    cut = pd.Timestamp("2026-10-15 21:00", tz="UTC")
    x_part = Ctx(synth[synth.index <= cut])
    days = [d for d in x_part.day.index if d < pd.Timestamp("2026-10-15")]
    assert vol_regime_labels(x_full, days) == vol_regime_labels(x_part, days)


def test_defect_b_breakdown_has_no_all_unknown(synth):
    x = Ctx(synth)
    out = breakdown(evaluate_events(synth, h18_mtf_confluence(x), BASE), x)
    assert set(out["vol"]) - {"UNKNOWN"}


def _with_partial_sessions(df, every=5):
    """Remove the RTH bars of every ``every``-th trading date, keeping its overnight bars: the date stays in the
    calendar without a full session, like the 17 such dates in the 2025 file."""
    x = Ctx(df)
    drop = set()
    for k, d in enumerate(x.days):
        if k % every == 2:
            p = x.day_pos[d]
            m = x.mod[p]
            drop.update(p[(m >= 570) & (m < 960)].tolist())
    keep = np.ones(len(df), bool)
    keep[list(drop)] = False
    return df[keep]


def test_defect_a_partial_session_dates_starve_frozen_h19(synth):
    clean = Ctx(synth)
    assert len(h19_daily_trend_regime(clean)) > 0
    assert h19_window_diagnostics(clean)["dates_with_20_day_mean"] > 0
    holed = Ctx(_with_partial_sessions(synth))
    diag = h19_window_diagnostics(holed)
    assert len(diag["partial_dates"]) >= 8 and diag["dates_with_20_day_mean"] == 0
    assert len(h19_daily_trend_regime(holed)) == 0       # frozen H19 unchanged: zero events, as in the 2025 run
