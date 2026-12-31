"""JARVIS V2 MNQ hypotheses H15-H19 (pre-registered in docs/nasdaq/NASDAQ_STRATEGY_RESEARCH_PLAN.md).

Same contract as Phase N (``hypotheses.py``): each detector maps a 1-minute bar-close frame to events (decision
``time``, ``direction``, ``exit_time``) using only data at or before ``time``. Every constant is fixed before any
result is seen; changing one makes a new hypothesis. They are evaluated by the unchanged Phase N event study
(market entry at the next open, fixed holding time, BASE/STRESS costs, bootstrap and random-time null).

ET minutes are bar-OPEN minutes, as in Phase N.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..data.timeframes import resample
from ..features.indicators import ema
from .hypotheses import RTH_OPEN, Ctx, Hypothesis, _ev, _m5, _put, _window

FVG_MIN_FRAC = 0.15     # gap >= 15 % of the median 5M range of the prior 48 bars
FVG_WINDOW = 12         # 1M bars watched after the FVG forms... in 5M bars (60 minutes)
OB_DISP_X = 2.0         # displacement bar range >= 2 x median 5M range (prior 48)
OB_BODY = 0.6
OB_WATCH = 24           # 5M bars (120 minutes) to wait for a return into the block


def _fvgs_5m(x: Ctx, start=580, end=870):
    """5M three-bar FVGs (contiguous bars) completed between 09:40 and 14:30 ET, sized vs. the prior 48 bars."""
    m5 = _m5(x)
    if len(m5) < 50:
        return m5, []
    h, l = m5["high"].to_numpy(float), m5["low"].to_numpy(float)
    t = m5.index
    med = (m5["high"] - m5["low"]).rolling(48, min_periods=48).median().shift(1).to_numpy()
    out = []
    for i in range(2, len(m5)):
        if (t[i] - t[i - 2]) != pd.Timedelta(minutes=10) or not np.isfinite(med[i]):
            continue
        mc = m5["mod_close"].iat[i]
        if not (start < mc <= end):
            continue
        if l[i] - h[i - 2] >= FVG_MIN_FRAC * med[i]:
            out.append((i, 1, h[i - 2], l[i]))
        if l[i - 2] - h[i] >= FVG_MIN_FRAC * med[i]:
            out.append((i, -1, h[i], l[i - 2]))
    return m5, out


def _after(x: Ctx, m5, i5, minutes):
    """1M bar positions after the 5M bar i5 closes, up to ``minutes`` later, same trading date, before 15:00 ET."""
    p0 = int(m5["pos"].iat[i5])
    d = x.td[p0]
    seg = np.arange(p0 + 1, min(x.n, p0 + 1 + minutes))
    seg = seg[(x.td[seg] == d) & (x.mod[seg] < 900)]
    return seg


def h15_fvg_continuation(x: Ctx) -> pd.DataFrame:
    """First 1M close back INSIDE the gap (retest) while still on the gap's side of its far edge -> with the gap."""
    m5, fv = _fvgs_5m(x)
    T, D, X = [], [], []
    for i5, d, bot, top in fv:
        for j in _after(x, m5, i5, FVG_WINDOW * 5):
            if d > 0 and x.l[j] <= top and x.c[j] > bot:
                _put(T, D, X, x.idx[j], 1, x.idx[j] + pd.Timedelta(minutes=30))
                break
            if d < 0 and x.h[j] >= bot and x.c[j] < top:
                _put(T, D, X, x.idx[j], -1, x.idx[j] + pd.Timedelta(minutes=30))
                break
            if (d > 0 and x.c[j] <= bot) or (d < 0 and x.c[j] >= top):
                break                                       # inverted first: no continuation event
    return _ev(T, D, X)


def h16_fvg_inversion(x: Ctx) -> pd.DataFrame:
    """First 1M close through the gap's far edge (inversion, 'IFVG') within 60 min -> against the gap."""
    m5, fv = _fvgs_5m(x)
    T, D, X = [], [], []
    for i5, d, bot, top in fv:
        for j in _after(x, m5, i5, FVG_WINDOW * 5):
            if d > 0 and x.c[j] < bot:
                _put(T, D, X, x.idx[j], -1, x.idx[j] + pd.Timedelta(minutes=30))
                break
            if d < 0 and x.c[j] > top:
                _put(T, D, X, x.idx[j], 1, x.idx[j] + pd.Timedelta(minutes=30))
                break
    return _ev(T, D, X)


def h17_order_block_reaction(x: Ctx) -> pd.DataFrame:
    """5M displacement bar (range >= 2x median, body >= 60 %) closing 09:40-14:00 ET; the order block is the last
    opposite-colour 5M bar before it. First later 1M bar (<= 120 min) that trades into the block and closes back
    on the block's side of it -> with the displacement. H = 30."""
    m5 = _m5(x)
    if len(m5) < 50:
        return _ev([], [], [])
    o, h, l, c = (m5[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    rng = h - l
    med = pd.Series(rng).rolling(48, min_periods=48).median().shift(1).to_numpy()
    T, D, X = [], [], []
    for i in range(1, len(m5)):
        mc = m5["mod_close"].iat[i]
        if not (580 < mc <= 840) or not np.isfinite(med[i]) or rng[i] <= 0:
            continue
        if not (rng[i] >= OB_DISP_X * med[i] and abs(c[i] - o[i]) >= OB_BODY * rng[i]):
            continue
        d = 1 if c[i] > o[i] else -1
        j = i - 1
        if not ((c[j] < o[j]) if d > 0 else (c[j] > o[j])):
            continue                                        # the bar before must be the opposite colour
        top, bot = h[j], l[j]
        for k in _after(x, m5, i, OB_WATCH * 5):
            if (d > 0 and x.c[k] < bot) or (d < 0 and x.c[k] > top):
                break                                       # block broken: no reaction event
            if d > 0 and x.l[k] <= top and x.c[k] >= bot:
                _put(T, D, X, x.idx[k], 1, x.idx[k] + pd.Timedelta(minutes=30))
                break
            if d < 0 and x.h[k] >= bot and x.c[k] <= top:
                _put(T, D, X, x.idx[k], -1, x.idx[k] + pd.Timedelta(minutes=30))
                break
    return _ev(T, D, X)


def h18_mtf_confluence(x: Ctx) -> pd.DataFrame:
    """At 10:30, 11:30, 13:30 and 14:30 ET: trade only if the last complete 15M bar's close vs its EMA20, the last
    complete 1H bar's close vs its EMA20, and price vs the RTH open all have the same sign. H = 60."""
    m15 = resample(x.df, "15min", mode="session", complete_only=True)
    h1 = resample(x.df, "1h", mode="session", complete_only=True)
    s15 = np.sign(m15["close"] - ema(m15["close"], 20))
    s1h = np.sign(h1["close"] - ema(h1["close"], 20))
    t15, t1h = m15.index.as_unit("ns").asi8, h1.index.as_unit("ns").asi8
    T, D, X = [], [], []
    for d in x.days:
        o = x.day.loc[d, "rth_open"]
        if not np.isfinite(o):
            continue
        for minute in (629, 689, 809, 869):                 # bar opening at 10:29 closes at 10:30 ...
            i = x.bar(d, minute)
            if i < 0:
                continue
            ts = x.idx[i].as_unit("ns").value
            a = np.searchsorted(t15, ts, side="right") - 1
            b = np.searchsorted(t1h, ts, side="right") - 1
            if a < 20 or b < 20:
                continue
            v = (int(s15.iat[a]), int(s1h.iat[b]), int(np.sign(x.c[i] - o)))
            if v[0] != 0 and len(set(v)) == 1:
                _put(T, D, X, x.idx[i], v[0], x.idx[i] + pd.Timedelta(minutes=60))
    return _ev(T, D, X)


def h19_daily_trend_regime(x: Ctx) -> pd.DataFrame:
    """Daily trend regime: if the prior RTH close is above the mean of the prior 20 RTH closes AND the prior
    5-day RTH return is positive -> long at 09:45 to 15:55; both negative -> short. Needs 20 prior full days."""
    t = x.day
    closes = t["rth_close"].where(t["full_rth"])
    mean20 = closes.shift(1).rolling(20, min_periods=20).mean()
    ret5 = closes.shift(1) / closes.shift(6) - 1
    prev = closes.shift(1)
    T, D, X = [], [], []
    for d in x.days:
        if not (np.isfinite(mean20.get(d, np.nan)) and np.isfinite(ret5.get(d, np.nan))):
            continue
        up, upr = prev[d] > mean20[d], ret5[d] > 0
        if up != upr:
            continue
        i = x.bar(d, 584)                                   # closes at 09:45
        if i < 0:
            continue
        # exit time is fixed in advance (15:55 ET = 370 minutes later); never look up a future bar
        _put(T, D, X, x.idx[i], 1 if up else -1, x.idx[i] + pd.Timedelta(minutes=370))
    return _ev(T, D, X)


REGISTRY_JV2: tuple[Hypothesis, ...] = (
    Hypothesis("H15", "FVG_CONTINUATION_5M retest -> with the gap", h15_fvg_continuation),
    Hypothesis("H16", "FVG_INVERSION_5M close through -> against the gap", h16_fvg_inversion),
    Hypothesis("H17", "ORDER_BLOCK_REACTION after 5M displacement", h17_order_block_reaction),
    Hypothesis("H18", "MTF_CONFLUENCE 15M + 1H + day direction, hold 60", h18_mtf_confluence),
    Hypothesis("H19", "DAILY_TREND_REGIME 20-day mean + 5-day return, 09:45-15:55", h19_daily_trend_regime),
)

# Already tested in Phase N and REJECTED; listed so they are not presented again as new discoveries.
ALREADY_REJECTED = {
    "ICT liquidity sweep and displacement": ("H03", "H05", "H11", "H13", "H14"),
    "Opening-range breakout": ("H07",),
    "Session-specific momentum": ("H02", "H10"),
    "Volatility expansion": ("H12", "H14"),
    "Volatility contraction": ("H12", "H13"),
    "Mean-reversion regimes": ("H06", "H08"),
}
