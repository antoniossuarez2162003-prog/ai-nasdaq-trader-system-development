"""Catalogue of strategy hypotheses evaluated in v2 research (fixed before evaluation)."""
from __future__ import annotations

from .ema_v5 import EmaV5
from .ict_mtf import IctMtf
from .library import (
    FailedBreakout,
    FvgRetracement,
    LiquiditySweepContinuation,
    LiquiditySweepReversal,
    MarketStructureShift,
    Momentum,
    OpeningRangeBreakout,
    SessionBreakout,
    SmtDivergence,
    TrendContinuation,
    VolatilityExpansion,
    VwapMeanReversion,
)


def research_strategies():
    """Each entry is ONE hypothesis for multiple-testing accounting."""
    return [
        EmaV5("V5B", mode="causal", reward_risk=2.0),
        EmaV5("V5C", mode="causal", reward_risk=2.0),
        IctMtf(tf_mode="session", mode="causal"),
        IctMtf(tf_mode="session", mode="causal", session="NY_AM"),
        LiquiditySweepReversal(),
        LiquiditySweepContinuation(),
        FvgRetracement(),
        MarketStructureShift(),
        OpeningRangeBreakout(),
        TrendContinuation(),
        VwapMeanReversion(),
        SessionBreakout(),
        SmtDivergence(None),
        FailedBreakout(),
        Momentum(),
        VolatilityExpansion(),
    ]
