"""CME Globex equity-index session calendar (DST-aware, anchored in New York time).

Conventions used throughout the system (see DATA_DICTIONARY.md):

* A 1-minute bar is indexed by its **close** timestamp in UTC (NinjaTrader
  export convention, ``YYYYMMDD HHMMSS`` = end of bar). The bar's open time is
  ``close - 1 minute``. A decision made "at" a bar can use that bar's OHLC.
* Globex equity futures trade Sunday 18:00 ET to Friday 17:00 ET with a daily
  maintenance halt 17:00-18:00 ET (Mon-Thu). The trading day that opens at
  18:00 ET belongs to the *next* calendar date.
* Exchange holidays / early closes are NOT hard-coded (no fabricated calendar):
  gaps they cause are surfaced by ``classify_gaps`` as NON_STANDARD_CLOSURE.
"""
from __future__ import annotations

from dataclasses import dataclass
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

ET = ZoneInfo("America/New_York")
UTC = ZoneInfo("UTC")
SESSION_OPEN_MIN = 18 * 60   # 18:00 ET
SESSION_CLOSE_MIN = 17 * 60  # 17:00 ET
TRADING_DAY_MINUTES = 23 * 60

# Intraday session windows in ET minutes-of-day, by bar OPEN time. [start, end)
SESSION_WINDOWS: dict[str, tuple[int, int]] = {
    "ASIA": (18 * 60, 2 * 60),        # 18:00-02:00 (wraps midnight)
    "LONDON": (2 * 60, 7 * 60),       # 02:00-07:00
    "NY_PRE": (7 * 60, 9 * 60 + 30),  # 07:00-09:30
    "NY_AM": (9 * 60 + 30, 12 * 60),  # 09:30-12:00
    "NY_LUNCH": (12 * 60, 13 * 60 + 30),
    "NY_PM": (13 * 60 + 30, 16 * 60),
    "CLOSE": (16 * 60, 17 * 60),
}
RTH_WINDOW = (9 * 60 + 30, 16 * 60)


def _require_utc_index(index: pd.DatetimeIndex) -> pd.DatetimeIndex:
    if not isinstance(index, pd.DatetimeIndex):
        raise TypeError("DatetimeIndex required")
    if index.tz is None:
        raise ValueError("timezone-aware (UTC) timestamps required")
    return index.tz_convert("UTC")


def bar_open_et(close_index: pd.DatetimeIndex) -> pd.DatetimeIndex:
    """ET wall-clock open time of each 1-minute bar."""
    idx = _require_utc_index(close_index)
    return (idx - pd.Timedelta(minutes=1)).tz_convert(ET)


def et_minute_of_day(close_index: pd.DatetimeIndex) -> np.ndarray:
    o = bar_open_et(close_index)
    return (o.hour * 60 + o.minute).to_numpy()


def trading_date(close_index: pd.DatetimeIndex) -> np.ndarray:
    """CME trading date as datetime64[D] (bars opening at/after 18:00 ET belong to the next date).

    Computed on ET wall-clock time: shifting the naive wall clock by +6h maps
    18:00 ET to 00:00 of the next date and 17:59 ET to 23:59 of the same date.
    """
    wall = bar_open_et(close_index).tz_localize(None)
    return (wall + pd.Timedelta(hours=6)).normalize().to_numpy().astype("datetime64[D]")


def trading_day_start_utc(tdate) -> pd.Timestamp:
    """UTC timestamp of 18:00 ET on the evening before ``tdate``."""
    prev = pd.Timestamp(tdate) - pd.Timedelta(days=1)
    local = pd.Timestamp(year=prev.year, month=prev.month, day=prev.day, hour=18, tz=ET)
    return local.tz_convert("UTC")


def trading_day_end_utc(tdate) -> pd.Timestamp:
    d = pd.Timestamp(tdate)
    local = pd.Timestamp(year=d.year, month=d.month, day=d.day, hour=17, tz=ET)
    return local.tz_convert("UTC")


def session_labels(close_index: pd.DatetimeIndex) -> np.ndarray:
    mod = et_minute_of_day(close_index)
    out = np.full(len(mod), "OFF", dtype=object)
    for name, (a, b) in SESSION_WINDOWS.items():
        mask = ((mod >= a) | (mod < b)) if a > b else ((mod >= a) & (mod < b))
        out[mask] = name
    return out


def in_window(close_index: pd.DatetimeIndex, start_min: int, end_min: int) -> np.ndarray:
    mod = et_minute_of_day(close_index)
    if start_min > end_min:
        return (mod >= start_min) | (mod < end_min)
    return (mod >= start_min) & (mod < end_min)


def is_market_open_minute(open_et: pd.Timestamp) -> bool:
    """True if a 1-minute bar opening at ``open_et`` (ET) is inside Globex hours."""
    wd = open_et.weekday()  # Mon=0 ... Sun=6
    mod = open_et.hour * 60 + open_et.minute
    if wd == 5:  # Saturday
        return False
    if wd == 6:  # Sunday: opens 18:00
        return mod >= SESSION_OPEN_MIN
    if wd == 4:  # Friday: closes 17:00
        return mod < SESSION_CLOSE_MIN
    return not (SESSION_CLOSE_MIN <= mod < SESSION_OPEN_MIN)


@dataclass(frozen=True)
class Gap:
    prev_close: pd.Timestamp
    next_close: pd.Timestamp
    gap_minutes: int
    missing_open_minutes: int
    category: str


def classify_gaps(close_index: pd.DatetimeIndex, max_minutes_scan: int = 7 * 24 * 60) -> list[Gap]:
    """Classify every gap > 1 minute between consecutive bars.

    Categories:
      MAINTENANCE / WEEKEND   - no market-open minute is missing (normal closure)
      NO_TRADE_MINUTES        - <= 5 open minutes missing (bars are not printed when no trades occur)
      MISSING_BARS            - 6..120 open minutes missing
      NON_STANDARD_CLOSURE    - > 120 open minutes missing (holiday/early close or data outage)
    """
    idx = _require_utc_index(close_index)
    gaps: list[Gap] = []
    if len(idx) < 2:
        return gaps
    deltas = (idx[1:] - idx[:-1]) / pd.Timedelta(minutes=1)
    for k in np.nonzero(deltas.to_numpy() > 1.0)[0]:
        prev_c, next_c = idx[k], idx[k + 1]
        gm = int(round(deltas[k]))
        missing = 0
        spans_weekend = False
        # bars that would have closed strictly between prev_c and next_c
        for m in range(1, min(gm, max_minutes_scan)):
            o = (prev_c + pd.Timedelta(minutes=m - 1)).tz_convert(ET)
            if o.weekday() == 5:
                spans_weekend = True
            if is_market_open_minute(o):
                missing += 1
        if missing == 0:
            cat = "WEEKEND" if spans_weekend else "MAINTENANCE"
        elif missing <= 5:
            cat = "NO_TRADE_MINUTES"
        elif missing <= 120:
            cat = "MISSING_BARS"
        else:
            cat = "NON_STANDARD_CLOSURE"
        gaps.append(Gap(prev_c, next_c, gm, missing, cat))
    return gaps
