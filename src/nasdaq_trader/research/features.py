"""Strategy-agnostic, causal features describing the market at each signal's decision time.
Used by the setup-quality score and ML comparison. Every value is read from the feature
context at the last COMPLETED 5M bar at or before the signal time."""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..strategies.base import Signal
from ..strategies.context import FeatureContext

FEATURES = ["stop_atr", "dist_vwap_sd", "trend_align_1h", "ema_align_1h", "is_trend", "is_range_chop",
            "vol_high", "vol_low", "efficiency_ratio", "choppiness", "ny_am", "london", "minutes_from_open",
            "pd_position_dir"]


def signal_features(ctx: FeatureContext, signals: list[Signal]) -> pd.DataFrame:
    if not signals:
        return pd.DataFrame(columns=FEATURES)
    m5 = ctx.m5
    times = pd.DatetimeIndex([s.time for s in signals])
    k = m5.index.searchsorted(times, side="right") - 1
    if (k < 0).any():
        raise ValueError("signal before first completed 5M bar")
    d = np.array([s.direction for s in signals], float)
    basis = np.array([s.entry_price if s.entry_price is not None else s.reference_price for s in signals], float)
    stop = np.array([s.stop for s in signals], float)
    atr = m5["atr"].to_numpy()[k]
    vw, sd = m5["vwap"].to_numpy()[k], m5["vwap_std"].to_numpy()[k]
    reg = ctx.reg.iloc[k]
    he = ctx.h1_ema.iloc[k]
    pdp = ctx.s5.per_bar["pd_position"].to_numpy()[k]
    mod = ctx.et_mod[k]
    out = pd.DataFrame({
        "stop_atr": np.abs(basis - stop) / np.where(atr > 0, atr, np.nan),
        "dist_vwap_sd": d * (basis - vw) / np.where(sd > 0, sd, np.nan),
        "trend_align_1h": d * ctx.h1_trend[k],
        "ema_align_1h": d * np.sign(he["close"].to_numpy() - he["ema50"].to_numpy()),
        "is_trend": reg["regime"].isin(["TREND_UP", "TREND_DOWN", "BREAKOUT_UP", "BREAKOUT_DOWN"]).to_numpy().astype(float),
        "is_range_chop": reg["regime"].isin(["RANGE", "CHOPPY"]).to_numpy().astype(float),
        "vol_high": (reg["vol_regime"] == "HIGH").to_numpy().astype(float),
        "vol_low": (reg["vol_regime"] == "LOW").to_numpy().astype(float),
        "efficiency_ratio": reg["efficiency_ratio"].to_numpy(),
        "choppiness": reg["choppiness"].to_numpy(),
        "ny_am": ((mod >= 570) & (mod < 720)).astype(float),
        "london": ((mod >= 120) & (mod < 420)).astype(float),
        "minutes_from_open": ((mod - 18 * 60) % 1440).astype(float),
        # +1 = buying in discount / selling in premium (relative to 5M dealing range)
        "pd_position_dir": np.where(d > 0, 0.5 - pdp, pdp - 0.5),
    }, index=times)
    return out[FEATURES]
