"""Descriptive trade breakdowns for event studies (never tests, never used to select or tune anything).

Defect B (found 2026-12-31, fixed here): ``tools/jv2_mnq_runs.py`` labelled every trade's prior-day volatility regime
``UNKNOWN``. ``evaluate_events`` stores a trade's trading date as an integer day number (days since 1970-01-01,
e.g. 20734), while ``Ctx.day`` is indexed by dates, so ``d in x.day.index`` was always False. The underlying
calculation is sound and causal: ``prev_rv`` (realised volatility of the previous full RTH session) against
``rv_med20`` (median of the 20 sessions before that, at least 10 required), both shifted by one day. Only the lookup
was wrong. ``tools/jv2_mnq_runs.py`` is left unchanged at its recorded hash so the JARVIS V2 run stays reproducible.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .hypotheses import Ctx


def to_trading_day(d) -> pd.Timestamp:
    """Normalise a trading date given as an integer day number, numpy datetime64 or Timestamp to a naive date."""
    if isinstance(d, (int, np.integer)):
        return pd.Timestamp(np.datetime64(int(d), "D"))
    t = pd.Timestamp(d)
    return (t.tz_localize(None) if t.tzinfo is not None else t).normalize()


def vol_regime_labels(x: Ctx, tdates) -> list[str]:
    """HIGH / LOW (prior-day realised vol above / at-or-below its prior 20-session median) or UNKNOWN with no data."""
    day = x.day
    out = []
    for d in tdates:
        key = to_trading_day(d)
        r = day.loc[key] if key in day.index else None
        if r is None or not np.isfinite(r["prev_rv"]) or not np.isfinite(r["rv_med20"]):
            out.append("UNKNOWN")
        else:
            out.append("HIGH" if r["prev_rv"] > r["rv_med20"] else "LOW")
    return out


def breakdown(trades: pd.DataFrame, x: Ctx) -> dict:
    """Net points by ET hour, weekday and prior-day volatility regime (corrected lookup)."""
    if not len(trades):
        return {}
    t = pd.DatetimeIndex(pd.to_datetime(trades["time"], utc=True)).tz_convert("America/New_York")
    df = trades.assign(hour=t.hour, weekday=t.day_name(), vol=vol_regime_labels(x, trades["tdate"]))
    out = {}
    for key in ("hour", "weekday", "vol"):
        g = df.groupby(key)["net_pts"]
        out[key] = {str(k): {"n": int(v.count()), "mean_pts": float(v.mean())} for k, v in g}
    return out


def h19_window_diagnostics(x: Ctx) -> dict:
    """Defect A: why H19 can have no eligible days. Counts only; computes no returns.

    H19 blanks closes on days without a full RTH session and needs 20 consecutive trading-date rows with no blank
    (``rolling(20, min_periods=20)``). Any trading date present in the data without a full session therefore removes
    itself and the next 19 rows from eligibility."""
    t = x.day
    closes = t["rth_close"].where(t["full_rth"])
    mean20 = closes.shift(1).rolling(20, min_periods=20).mean()
    partial = t.index[~t["full_rth"].astype(bool)]
    rows = []
    for d in partial:
        p = x.day_pos[d]
        et = pd.DatetimeIndex(x.idx[p]).tz_convert("America/New_York")
        rows.append({"trading_date": str(pd.Timestamp(d).date()), "weekday": pd.Timestamp(d).day_name(),
                     "bars": int(len(p)), "first_bar_et": str(et[0]), "last_bar_et": str(et[-1])})
    return {"trading_dates": int(len(t)), "full_rth_dates": int(t["full_rth"].sum()),
            "partial_dates": rows, "dates_with_20_day_mean": int(np.isfinite(mean20).sum())}
