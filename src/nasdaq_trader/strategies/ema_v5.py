"""EMA V5 / V5-B / V5-C - port of the FROZEN baseline strategies.

Rules (unchanged from strategies/ema_experimental_v5*.py):
  * 1H close vs 1H EMA200 gives bias; 5M EMA20 vs EMA50 gives trend.
  * 1M candle reclaims the aligned 5M EMA20 (prev close <= ema20 < close, bullish candle) - mirror for shorts.
  * A same-direction 5M sweep (prior-candle low/high taken, close back inside) within the last 60 min.
  * Stop = sweep extreme -/+ 2 ticks (tick-rounded away); max 30 points of risk.
  * V5-B excludes Europe/Nicosia hour 15; V5-C trades only Nicosia hours 2-5 and 19-20.

Modes:
  * ``faithful`` - bit-for-bit the original logic, INCLUDING its use of the next bar's open
    to filter the stop distance (a mild look-ahead: AUDIT finding STRAT-01). For parity only.
  * ``causal``  - identical rules, but the stop-distance filter uses the signal bar's close
    (known at decision time). This is the version used for v2 research.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..data.timeframes import resample_legacy
from ..features.indicators import atr, ema
from .base import Signal, Strategy

TICK = 0.25
HOUR_FILTERS = {"V5": None, "V5B": "B", "V5C": "C"}


class EmaV5(Strategy):
    uses_volume = False

    def __init__(self, variant: str = "V5B", mode: str = "causal", reward_risk: float = 2.0,
                 sweep_lookback_min: int = 60, buffer_ticks: int = 2, max_stop_points: float = 30.0):
        if variant not in HOUR_FILTERS or mode not in ("faithful", "causal"):
            raise ValueError("bad variant/mode")
        self.variant, self.mode, self.reward_risk = variant, mode, reward_risk
        self.sweep_lookback_min, self.buffer_ticks, self.max_stop_points = sweep_lookback_min, buffer_ticks, max_stop_points
        self.name = f"EMA_{variant}" + ("_FAITHFUL" if mode == "faithful" else "")
        self.version = "frozen-2026-11"

    def _sweeps(self, five: pd.DataFrame):
        lo, hi, cl = five["low"].to_numpy(), five["high"].to_numpy(), five["close"].to_numpy()
        buy = np.r_[False, (lo[1:] < lo[:-1]) & (cl[1:] > lo[:-1])]
        sell = np.r_[False, (hi[1:] > hi[:-1]) & (cl[1:] < hi[:-1])] & ~buy  # 'elif' in the original
        return {1: (five.index[buy], lo[buy]), -1: (five.index[sell], hi[sell])}

    def generate(self, df: pd.DataFrame) -> list[Signal]:
        if len(df) < 1000:
            return []
        five = resample_legacy(df, "5min").copy()
        hourly = resample_legacy(df, "1h").copy()
        five["ema20"], five["ema50"] = ema(five["close"], 20), ema(five["close"], 50)
        hourly["ema200"] = ema(hourly["close"], 200)
        m = df[["open", "high", "low", "close"]].copy()
        m["atr"] = atr(df)
        m = m.rename_axis("timestamp").reset_index()
        f5 = five[["ema20", "ema50"]].rename_axis("timestamp").reset_index()
        f1 = hourly[["close", "ema200"]].rename(columns={"close": "hourly_close"}).rename_axis("timestamp").reset_index()
        m = pd.merge_asof(m, f5, on="timestamp", direction="backward")
        m = pd.merge_asof(m, f1, on="timestamp", direction="backward")
        ts = pd.DatetimeIndex(m["timestamp"])
        c, o, e20 = m["close"].to_numpy(), m["open"].to_numpy(), m["ema20"].to_numpy()
        e50, hc, e200 = m["ema50"].to_numpy(), m["hourly_close"].to_numpy(), m["ema200"].to_numpy()
        ok = ~np.isnan(np.c_[e20, e50, hc, e200, m["atr"].to_numpy()]).any(axis=1)
        pc, pe = np.r_[np.nan, c[:-1]], np.r_[np.nan, e20[:-1]]
        buy = ok & (hc > e200) & (e20 > e50) & (pc <= pe) & (c > e20) & (c > o)
        sell = ok & ~buy & (hc < e200) & (e20 < e50) & (pc >= pe) & (c < e20) & (c < o)
        hours = ts.tz_convert("Europe/Nicosia").hour.to_numpy()
        hf = HOUR_FILTERS[self.variant]
        if hf == "B":
            allowed = hours != 15
        elif hf == "C":
            allowed = np.isin(hours, [2, 3, 4, 5, 19, 20])
        else:
            allowed = np.ones(len(ts), bool)
        last = len(m) - 1 if self.mode == "faithful" else len(m)
        sweeps = self._sweeps(five)
        out: list[Signal] = []
        buf = self.buffer_ticks * TICK
        for i in np.nonzero((buy | sell) & allowed)[0]:
            if i < 1 or i >= last:
                continue
            d = 1 if buy[i] else -1
            t = ts[i]
            ref = float(o[i + 1]) if self.mode == "faithful" else float(c[i])
            stimes, sext = sweeps[d]
            k = stimes.searchsorted(t, side="right") - 1
            if k < 0:
                continue
            age = (t - stimes[k]).total_seconds() / 60.0
            if age < 0 or age > self.sweep_lookback_min:
                continue
            if d == 1:
                stop = np.floor((sext[k] - buf) / TICK) * TICK
                if stop >= ref:
                    continue
            else:
                stop = np.ceil((sext[k] + buf) / TICK) * TICK
                if stop <= ref:
                    continue
            if abs(ref - stop) > self.max_stop_points:
                continue
            out.append(Signal(self.name, self.version, t, d, float(stop), reward_risk=self.reward_risk,
                              reference_price=float(c[i]),
                              features=(("sweep_age_min", age), ("trend_strength", abs(e20[i] - e50[i]) / m["atr"].iat[i]),
                                        ("ref_entry", ref)),
                              reason="5M EMA20 reclaim with 1H EMA200 bias and recent 5M sweep"))
        return out
