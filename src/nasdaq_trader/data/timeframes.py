"""Causal multi-timeframe aggregation of 1-minute end-of-bar data.

Every higher-timeframe (HTF) candle is indexed by the UTC time at which it is
*complete* (its scheduled close). A 1-minute decision at time ``t`` may only use
HTF candles whose index is ``<= t``; ``align_to`` enforces this with a backward
as-of join. A bucket is emitted only once the input data has reached its
scheduled close, which makes aggregation prefix-invariant (appending future
bars never changes an already-emitted candle).

Two modes:
* ``session`` (default): buckets anchored at the 18:00 ET Globex open, so the
  4H schedule is 18-22, 22-02, 02-06, 06-10, 10-14, 14-17 ET in every season.
  Buckets never straddle the 17:00-18:00 ET maintenance halt.
* ``legacy``: exact replica of the original project's ``timeframes.resample_timeframe``
  (fixed UTC 4H offset; drops buckets whose bar count differs from nominal).
  Kept only for reproducing frozen baselines; see AUDIT_REPORT.md finding DATA-02.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .sessions import ET

TF_MINUTES = {"1min": 1, "5min": 5, "15min": 15, "30min": 30, "1h": 60, "4h": 240, "1D": 1380}
LEGACY_EXPECTED = {"5min": 5, "1h": 60, "4h": 240}


def _agg(frame: pd.DataFrame, keys) -> pd.DataFrame:
    g = frame.groupby(keys, sort=True)
    out = pd.DataFrame({
        "open": g["open"].first(),
        "high": g["high"].max(),
        "low": g["low"].min(),
        "close": g["close"].last(),
        "volume": g["volume"].sum() if "volume" in frame.columns else 0.0,
        "n_bars": g["close"].count(),
    })
    return out


def resample_session(df: pd.DataFrame, tf: str) -> pd.DataFrame:
    """Session-anchored aggregation. Index = UTC bucket close. Adds n_bars/expected/complete."""
    if tf not in TF_MINUTES or tf == "1min":
        raise ValueError(f"unsupported timeframe {tf}")
    if df.empty:
        return pd.DataFrame(columns=["open", "high", "low", "close", "volume", "n_bars", "expected", "complete"])
    size = TF_MINUTES[tf]
    open_wall = (df.index - pd.Timedelta(minutes=1)).tz_convert(ET).tz_localize(None)
    # Trading-day start (18:00 ET wall clock of the previous evening)
    day_start = (open_wall + pd.Timedelta(hours=6)).normalize() - pd.Timedelta(hours=6)
    mins = ((open_wall - day_start) / pd.Timedelta(minutes=1)).to_numpy().astype(np.int64)
    if (mins < 0).any() or (mins >= 1440).any():
        raise AssertionError("minute-of-trading-day out of range")
    bucket = mins // size
    keys = pd.MultiIndex.from_arrays([day_start, bucket], names=["day_start", "bucket"])
    tmp = df.copy()
    tmp.index = keys
    out = _agg(tmp, ["day_start", "bucket"])
    ds = out.index.get_level_values("day_start")
    b = out.index.get_level_values("bucket").to_numpy()
    start_min = b * size
    end_min = np.minimum(start_min + size, 23 * 60)
    out["expected"] = end_min - start_min
    end_wall = ds + pd.to_timedelta(end_min, unit="m")
    # Localize wall-clock end to ET (ambiguous/nonexistent times cannot occur at
    # these anchors: DST switches happen at 02:00 ET on Sundays when closed, and
    # buckets ending 02:00 ET Sunday do not exist).
    close_utc = pd.DatetimeIndex(end_wall).tz_localize(ET, ambiguous="NaT", nonexistent="shift_forward").tz_convert("UTC")
    out.index = close_utc
    out.index.name = "timestamp"
    out = out[~out.index.isna()]
    # Causality: emit only buckets whose scheduled close has been reached by the data.
    last_close = df.index[-1]
    out = out[out.index <= last_close]
    out["complete"] = out["n_bars"] == out["expected"]
    return out.sort_index()


def resample_legacy(df: pd.DataFrame, tf: str) -> pd.DataFrame:
    """Exact replica of the original project's resample_timeframe (frozen-baseline reproduction only)."""
    if tf not in LEGACY_EXPECTED:
        raise ValueError("Unsupported timeframe")
    options = {"label": "right", "closed": "right"}
    if tf == "4h":
        options["offset"] = "3h"
    grouped = df.resample(tf, **options)
    agg = {"open": "first", "high": "max", "low": "min", "close": "last"}
    if "volume" in df.columns:
        agg["volume"] = "sum"
    candles = grouped.agg(agg)
    counts = grouped["close"].count()
    valid = counts == LEGACY_EXPECTED[tf]
    if tf == "4h":
        valid |= (candles.index.hour == 23) & (counts == 180)
    return candles.loc[valid]


def resample(df: pd.DataFrame, tf: str, mode: str = "session", complete_only: bool = False) -> pd.DataFrame:
    if mode == "legacy":
        return resample_legacy(df, tf)
    if mode != "session":
        raise ValueError("mode must be 'session' or 'legacy'")
    out = resample_session(df, tf)
    return out[out["complete"]] if complete_only else out


def align_to(base_index: pd.DatetimeIndex, htf: pd.DataFrame, columns: list[str], prefix: str = "") -> pd.DataFrame:
    """Backward as-of join: for each base timestamp t, values of the latest HTF row with index <= t."""
    left = pd.DataFrame({"timestamp": base_index})
    right = htf[columns].copy()
    right["htf_time"] = htf.index
    right = right.reset_index(drop=True)
    right.insert(0, "timestamp", htf.index)
    merged = pd.merge_asof(left, right.sort_values("timestamp"), on="timestamp", direction="backward")
    merged.index = base_index
    merged = merged.drop(columns=["timestamp"])
    if prefix:
        merged.columns = [prefix + c for c in merged.columns]
    return merged


def build_timeframes(df: pd.DataFrame, mode: str = "session", tfs=("5min", "1h", "4h")) -> dict[str, pd.DataFrame]:
    out = {"1min": df}
    for tf in tfs:
        out[tf] = resample(df, tf, mode=mode)
    return out
