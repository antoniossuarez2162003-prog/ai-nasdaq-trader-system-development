"""Shared causal feature context for 5-minute decision strategies.

Strategies evaluate at 5M closes. A decision made at 5M close T is stamped on the
first 1M bar whose close is >= T (normally exactly T), so it only uses data known
by then. Levels used to judge a 5M bar k are taken as of the PREVIOUS 5M close
(k-1), i.e. strictly before bar k started.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ..contracts import MNQ
from ..data.sessions import et_minute_of_day, session_labels, trading_date
from ..data.timeframes import align_to, resample
from ..engines import liquidity, regime, structure
from ..features import indicators as ind
from .base import Signal


@dataclass
class FeatureContext:
    m1: pd.DataFrame
    m5: pd.DataFrame
    h1: pd.DataFrame
    lv5: pd.DataFrame        # 1M liquidity levels sampled at each 5M close (known at that close)
    lv5_prev: pd.DataFrame   # same, as of the previous 5M close
    s5: structure.StructureState
    h1_trend: np.ndarray     # 1H structure trend known at each 5M close
    h1_ema: pd.DataFrame     # 1H close/ema50/ema200 known at each 5M close
    reg: pd.DataFrame
    m5_pos_in_m1: np.ndarray
    et_mod: np.ndarray       # ET minute-of-day of each 5M bar's LAST minute open
    tdate: np.ndarray
    session: np.ndarray

    # diagnostics only (never affect signals): why candidate setups were dropped
    emit_stats: Counter = field(default_factory=Counter)
    rejected_risk_points: dict = field(default_factory=lambda: defaultdict(list))

    @classmethod
    def build(cls, m1: pd.DataFrame) -> FeatureContext:
        m5 = resample(m1, "5min").copy()
        h1 = resample(m1, "1h")
        m5["ema20"], m5["ema50"] = ind.ema(m5["close"], 20), ind.ema(m5["close"], 50)
        m5["atr"] = ind.atr(m5, 14)
        mid = m5["close"].rolling(20).mean()
        sd = m5["close"].rolling(20).std(ddof=0)
        m5["bb_mid"], m5["bb_up"], m5["bb_dn"] = mid, mid + 2 * sd, mid - 2 * sd
        m5["bb_width_pct"] = ind.rolling_percentile((4 * sd / mid), 500, min_periods=100)
        vw = ind.session_vwap(m1)
        al = align_to(m5.index, vw, ["vwap", "vwap_std"])
        m5["vwap"], m5["vwap_std"] = al["vwap"].to_numpy(), al["vwap_std"].to_numpy()
        lv = liquidity.compute_levels(m1, m5, h1, with_volume_profile=False)
        lv5 = align_to(m5.index, lv, list(lv.columns)).drop(columns=["htf_time"])
        lv5_prev = lv5.shift(1)
        s5 = structure.analyze(m5, 2, bar_minutes=5)
        s1h = structure.analyze(h1, 2)
        h1_trend = align_to(m5.index, s1h.per_bar, ["trend"])["trend"].fillna(0).to_numpy()
        h1e = pd.DataFrame({"close": h1["close"], "ema50": ind.ema(h1["close"], 50), "ema200": ind.ema(h1["close"], 200),
                            "roc12_atr": (h1["close"] - h1["close"].shift(12)) / ind.atr(h1, 14)}, index=h1.index)
        h1_ema = align_to(m5.index, h1e, list(h1e.columns))
        reg = regime.classify(m5)
        pos = m1.index.searchsorted(m5.index, side="left")
        return cls(m1, m5, h1, lv5, lv5_prev, s5, h1_trend, h1_ema, reg, pos,
                   et_minute_of_day(m5.index), trading_date(m5.index), session_labels(m5.index))

    def emit(self, strat, k: int, direction: int, stop: float, reason: str, reward_risk: float | None = 2.0,
             target: float | None = None, entry_type=None, entry_price: float | None = None, expiry_bars: int = 1,
             max_stop_points: float = 40.0, **features) -> Signal | None:
        from ..execution.orders import OrderType
        p = int(self.m5_pos_in_m1[k])
        if p >= len(self.m1):
            self.emit_stats[(strat.name, "BEYOND_DATA")] += 1
            return None
        t = self.m1.index[p]
        ref = float(self.m1["close"].iat[p])
        stop = MNQ.round_away(stop, direction)
        basis = entry_price if entry_price is not None else ref
        risk = (basis - stop) * direction
        if risk < 4 * MNQ.tick_size or risk > max_stop_points:
            why = "STOP_TOO_TIGHT" if risk < 4 * MNQ.tick_size else "STOP_TOO_WIDE"
            self.emit_stats[(strat.name, why)] += 1
            self.rejected_risk_points[(strat.name, why)].append(float(risk))
            return None
        if target is not None:
            target = MNQ.round_down(target) if direction > 0 else MNQ.round_up(target)
            if (target - basis) * direction < risk:  # require at least 1:1 to a fixed target
                self.emit_stats[(strat.name, "TARGET_BELOW_1R")] += 1
                return None
            reward_risk = None
        self.emit_stats[(strat.name, "EMITTED")] += 1
        return Signal(strat.name, strat.version, t, direction, float(stop),
                      entry_type=entry_type or OrderType.MARKET, entry_price=entry_price,
                      reward_risk=reward_risk, target=target, expiry_bars=expiry_bars, reference_price=ref,
                      features=tuple(sorted({**features, "regime": str(self.reg["regime"].iat[k]),
                                             "session": str(self.session[k])}.items())), reason=reason)
