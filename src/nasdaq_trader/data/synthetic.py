"""Deterministic synthetic 1-minute MNQ-like bars on the real Globex calendar.

For tests only. Every bar sits on the 0.25 tick grid, respects OHLC bounds, and
is printed only at market-open minutes (maintenance halts, weekends and the DST
shift of the session open are reproduced). Never mixed with real data.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .sessions import ET


def market_open_mask(close_index: pd.DatetimeIndex) -> np.ndarray:
    o = (close_index - pd.Timedelta(minutes=1)).tz_convert(ET)
    wd = o.day_of_week.to_numpy()
    mod = (o.hour * 60 + o.minute).to_numpy()
    sat = wd == 5
    sun = (wd == 6) & (mod < 18 * 60)
    fri = (wd == 4) & (mod >= 17 * 60)
    halt = (wd <= 3) & (mod >= 17 * 60) & (mod < 18 * 60)
    return ~(sat | sun | fri | halt)


def make_bars(start: str, end: str, seed: int = 7, start_price: float = 21000.0, vol_points: float = 4.0,
              drift_points: float = 0.0, skip_prob: float = 0.0, tick: float = 0.25) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    idx = pd.date_range(pd.Timestamp(start, tz="UTC"), pd.Timestamp(end, tz="UTC"), freq="1min")
    idx = idx[market_open_mask(idx)]
    if skip_prob > 0:
        idx = idx[rng.random(len(idx)) >= skip_prob]
    n = len(idx)
    # Regime-switching volatility so structure/regime engines see variety
    regime = np.repeat(rng.choice([0.6, 1.0, 1.8], size=n // 240 + 1), 240)[:n]
    steps = rng.standard_t(df=4, size=n) * vol_points * regime / np.sqrt(2) + drift_points
    close = start_price + np.cumsum(steps)
    open_ = np.r_[start_price, close[:-1]]
    wick_hi = np.abs(rng.normal(0, vol_points * 0.6, n)) * regime
    wick_lo = np.abs(rng.normal(0, vol_points * 0.6, n)) * regime
    high = np.maximum(open_, close) + wick_hi
    low = np.minimum(open_, close) - wick_lo

    def g(x):
        return np.round(x / tick) * tick
    o, h, lo, c = g(open_), g(high), g(low), g(close)
    h = np.maximum.reduce([h, o, c])
    lo = np.minimum.reduce([lo, o, c])
    vol = rng.integers(5, 2000, size=n).astype(float)
    return pd.DataFrame({"open": o, "high": h, "low": lo, "close": c, "volume": vol},
                        index=pd.DatetimeIndex(idx, name="timestamp"))
