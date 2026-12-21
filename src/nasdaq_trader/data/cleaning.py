"""Data cleaning steps applied *after* validation, each one explicit and counted.

Added in Phase N after the independent review (finding R1): stray prints timestamped while Globex is
closed (MNQU25 has 28, all with volume 1-6, mostly on weekends) are assigned their own CME trading
date by ``sessions.trading_date``. A Saturday/Sunday "trading date" with no RTH data then becomes the
"previous day" of the following Monday, so every previous-day feature of that Monday is lost.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .sessions import ET, is_market_open_minute


def closed_market_mask(close_index: pd.DatetimeIndex) -> np.ndarray:
    """True for 1-minute bars (indexed by close time, UTC) whose open minute is outside Globex hours."""
    opens = (close_index - pd.Timedelta(minutes=1)).tz_convert(ET)
    return np.fromiter((not is_market_open_minute(t) for t in opens), dtype=bool, count=len(opens))


def drop_closed_market_bars(df: pd.DataFrame) -> tuple[pd.DataFrame, list[str]]:
    """Return ``df`` without bars printed while Globex is closed, and a list describing what was dropped."""
    m = closed_market_mask(df.index)
    dropped = [f"{t} vol={v:.0f}" for t, v in zip(df.index[m], df["volume"].to_numpy()[m])]
    return df[~m], dropped
