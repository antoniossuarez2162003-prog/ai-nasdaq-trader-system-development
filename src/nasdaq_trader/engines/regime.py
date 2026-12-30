"""Market regime detection (causal, rule-based, transparent thresholds).

Computed on 5-minute bars and aligned to 1-minute decisions at 5M closes.
Labels (priority order): ABNORMAL > BREAKOUT_UP/DOWN > TREND_UP/DOWN > CHOPPY > RANGE.
A separate ``vol_regime`` column gives LOW / NORMAL / HIGH realised volatility
relative to the trailing ~20 trading days. Thresholds are fixed constants
(documented in STRATEGY_RULES.md), not fitted, to avoid hidden optimisation.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..features import indicators as ind

ER_TREND = 0.35
CHOP_HIGH = 61.8
ABNORMAL_RANGE_X = 6.0
BREAKOUT_LOOKBACK = 48  # 4 hours of 5M bars
VOL_WINDOW = 20 * 276   # ~20 trading days of 5M bars


def classify(m5: pd.DataFrame) -> pd.DataFrame:
    c = m5["close"]
    a = ind.atr(m5, 14)
    er = ind.efficiency_ratio(c, 20)
    chop = ind.choppiness(m5, 14)
    slope = ind.ema(c, 50).diff(5)
    rng = m5["high"] - m5["low"]
    med_rng = rng.shift(1).rolling(288, min_periods=50).median()
    abnormal = rng > ABNORMAL_RANGE_X * med_rng
    prior_hi = m5["high"].shift(1).rolling(BREAKOUT_LOOKBACK, min_periods=BREAKOUT_LOOKBACK).max()
    prior_lo = m5["low"].shift(1).rolling(BREAKOUT_LOOKBACK, min_periods=BREAKOUT_LOOKBACK).min()
    expanding = a > a.shift(12)
    bo_up = (c > prior_hi) & expanding
    bo_dn = (c < prior_lo) & expanding
    trend_up = (er > ER_TREND) & (slope > 0)
    trend_dn = (er > ER_TREND) & (slope < 0)
    choppy = chop > CHOP_HIGH
    label = np.select(
        [abnormal.fillna(False), bo_up.fillna(False), bo_dn.fillna(False), trend_up.fillna(False),
         trend_dn.fillna(False), choppy.fillna(False), er.notna()],
        ["ABNORMAL", "BREAKOUT_UP", "BREAKOUT_DOWN", "TREND_UP", "TREND_DOWN", "CHOPPY", "RANGE"],
        default="UNKNOWN")
    vol_pct = ind.rolling_percentile(a / c, VOL_WINDOW, min_periods=288)
    vol_regime = np.select([vol_pct < 0.2, vol_pct > 0.8, vol_pct.notna()], ["LOW", "HIGH", "NORMAL"], default="UNKNOWN")
    return pd.DataFrame({"regime": label, "vol_regime": vol_regime, "efficiency_ratio": er, "choppiness": chop,
                         "atr5": a, "atr_pct": vol_pct, "abnormal": abnormal.fillna(False)}, index=m5.index)
