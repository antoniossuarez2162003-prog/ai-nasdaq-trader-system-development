"""Phase N hypothesis detectors (pre-registered in docs/phase_n/HYPOTHESIS_REGISTRY.md).

Every detector maps a 1-minute bar frame (bar-close UTC index, ``open, high, low, close, volume``)
to events: ``time`` (close of the decision bar), ``direction`` (+1/-1) and ``exit_time``. Only data at
or before ``time`` is used (tests/test_phase_n.py checks prefix invariance for every detector).
All thresholds are fixed constants chosen BEFORE any Phase N result was seen. They are not
parameters to tune; changing one creates a new hypothesis that must be registered and counted.

ET minutes-of-day refer to the bar OPEN (``sessions.et_minute_of_day``): the bar with minute 569 opens at
09:29 and closes at 09:30 ET; minute 570 is the first RTH bar.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

import numpy as np
import pandas as pd

from ..data.sessions import et_minute_of_day, trading_date
from ..data.timeframes import resample
from ..engines.structure import latest_confirmed_level, swings
from ..features.indicators import atr

TICK = 0.25
RTH_OPEN, RTH_LAST = 570, 959          # first / last RTH bar (by bar-open minute)


def _ev(times, dirs, exits, **extra) -> pd.DataFrame:
    def utc(v):
        ix = pd.DatetimeIndex(list(v)) if len(v) else pd.DatetimeIndex([], tz="UTC")
        return ix.tz_convert("UTC").as_unit("ns")
    out = pd.DataFrame({"time": utc(times), "direction": np.asarray(dirs, dtype=np.int64),
                        "exit_time": utc(exits), **{k: np.asarray(v) for k, v in extra.items()}})
    if out.empty:
        return out
    out = out[out["direction"] != 0]
    return out.drop_duplicates(["time", "direction"]).sort_values("time", kind="stable").reset_index(drop=True)


def et_time(day, minute: int) -> pd.Timestamp:
    """UTC time of ET wall-clock ``minute`` (minutes after midnight) on calendar date ``day``."""
    d = pd.Timestamp(day).normalize() + pd.Timedelta(minutes=minute)
    return d.tz_localize("America/New_York").tz_convert("UTC")


def next_weekday(day) -> pd.Timestamp:
    d = pd.Timestamp(day) + pd.Timedelta(days=1)
    while d.weekday() >= 5:
        d += pd.Timedelta(days=1)
    return d


def _put(T, D, X, t, d, x) -> None:
    T.append(t)
    D.append(d)
    X.append(x)


class Ctx:
    """Shared per-frame arrays and per-trading-date tables (all causal by construction)."""

    def __init__(self, df: pd.DataFrame):
        self.df = df
        self.idx = df.index
        self.o, self.h, self.l, self.c = (df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
        self.v = df["volume"].to_numpy(float)
        self.mod = et_minute_of_day(df.index)
        self.td = trading_date(df.index)
        self.n = len(df)
        days = pd.unique(self.td)
        self.days = days
        self.day_pos = {d: np.nonzero(self.td == d)[0] for d in days}
        rows = []
        for d in days:
            p = self.day_pos[d]
            m = self.mod[p]
            rth = p[(m >= RTH_OPEN) & (m <= RTH_LAST)]
            on = p[(m >= 18 * 60) | (m < RTH_OPEN)]
            first = p[m == RTH_OPEN]
            last = p[m == RTH_LAST]
            lo_open = p[m == 120]
            lo_close = p[m == 419]
            c1000 = p[m == 599]
            lr = np.diff(np.log(self.c[rth])) if len(rth) > 1 else np.array([])
            rows.append({"td": d, "rth_open": self.o[first[0]] if len(first) else np.nan,
                         "rth_close": self.c[last[0]] if len(last) else np.nan,
                         "rth_high": self.h[rth].max() if len(rth) else np.nan,
                         "rth_low": self.l[rth].min() if len(rth) else np.nan,
                         "on_high": self.h[on].max() if len(on) else np.nan,
                         "on_low": self.l[on].min() if len(on) else np.nan,
                         "london_ret": (self.c[lo_close[0]] / self.o[lo_open[0]] - 1) if len(lo_open) and len(lo_close) else np.nan,
                         "close_1000": self.c[c1000[0]] if len(c1000) else np.nan,
                         "rv": float(np.sqrt((lr ** 2).sum())) if len(rth) >= 300 else np.nan,
                         "full_rth": len(rth) >= 300})
        t = pd.DataFrame(rows).set_index("td")
        for k in ("rth_open", "rth_close", "rth_high", "rth_low", "rv"):
            t[f"prev_{k}"] = t[k].shift(1)
        t["prev_full"] = t["full_rth"].shift(1).astype("boolean").fillna(False).astype(bool)
        # median of the previous 20 days (needs >= 10) of RTH range and realised vol
        t["range_med20"] = (t["rth_high"] - t["rth_low"]).where(t["full_rth"]).shift(1).rolling(20, min_periods=10).median()
        t["rv_med20"] = t["rv"].shift(1).rolling(20, min_periods=10).median()
        self.day = t

    def bar(self, d, minute):
        p = self.day_pos[d]
        q = p[self.mod[p] == minute]
        return int(q[0]) if len(q) else -1


# ------------------------------------------------------------------------------- benchmarks
def b1_rth_long(x: Ctx) -> pd.DataFrame:
    T, D, X = [], [], []
    for d in x.days:
        i = x.bar(d, RTH_OPEN - 1)
        if i >= 0:
            _put(T, D, X, x.idx[i], 1, et_time(d, 16 * 60))
    return _ev(T, D, X)


def b2_mom30(x: Ctx) -> pd.DataFrame:
    T, D, X = [], [], []
    for d in x.days:
        for m in range(599, 900, 30):                 # decisions at 10:00, 10:30, ..., 15:00
            i, k = x.bar(d, m), x.bar(d, m - 30)
            if i >= 0 and k >= 0:
                _put(T, D, X, x.idx[i], int(np.sign(x.c[i] - x.c[k])), x.idx[i] + pd.Timedelta(minutes=30))
    return _ev(T, D, X)


# ------------------------------------------------------------------------------- hypotheses
def h01_overnight_long(x: Ctx) -> pd.DataFrame:
    T, D, X = [], [], []
    for a in x.days:
        i = x.bar(a, RTH_LAST)
        if i >= 0:
            _put(T, D, X, x.idx[i], 1, et_time(next_weekday(a), RTH_OPEN))
    return _ev(T, D, X)


def h02_intraday_momentum(x: Ctx) -> pd.DataFrame:
    T, D, X = [], [], []
    for d in x.days:
        r = x.day.loc[d]
        if not r["prev_full"] or np.isnan(r["close_1000"]) or np.isnan(r["prev_rth_close"]):
            continue
        i = x.bar(d, 929)
        if i >= 0:
            _put(T, D, X, x.idx[i], int(np.sign(r["close_1000"] - r["prev_rth_close"])), et_time(d, 16 * 60))
    return _ev(T, D, X)


def _levels(x: Ctx, d):
    r = x.day.loc[d]
    out = []
    if r["prev_full"]:
        out += [("PDH", +1, r["prev_rth_high"]), ("PDL", -1, r["prev_rth_low"])]
    if not np.isnan(r["on_high"]):
        out += [("ONH", +1, r["on_high"]), ("ONL", -1, r["on_low"])]
    return out


def _window(x: Ctx, d, a, b):
    p = x.day_pos[d]
    return p[(x.mod[p] >= a) & (x.mod[p] < b)]


def sweep_events(x: Ctx, reclaim_bars: int = 5, start=575, end=900) -> list[tuple[int, int, str]]:
    """(reclaim bar, direction, level name): first sweep of each untouched level, reclaimed within 5 bars."""
    out = []
    for d in x.days:
        p_all = x.day_pos[d]
        w = _window(x, d, start, end)
        if len(w) == 0:
            continue
        pre = p_all[p_all < w[0]]
        for name, side, lvl in _levels(x, d):
            if np.isnan(lvl):
                continue
            pre_rth = pre[x.mod[pre] >= RTH_OPEN] if name.startswith("ON") else pre
            if len(pre_rth) and ((x.h[pre_rth].max() >= lvl) if side > 0 else (x.l[pre_rth].min() <= lvl)):
                continue                                   # already taken before the window: not untouched
            hit = (x.h[w] >= lvl + TICK) if side > 0 else (x.l[w] <= lvl - TICK)
            if not hit.any():
                continue
            k = int(np.argmax(hit))
            seg = w[k:k + reclaim_bars + 1]
            back = (x.c[seg] < lvl) if side > 0 else (x.c[seg] > lvl)
            if back.any():
                out.append((int(seg[int(np.argmax(back))]), -side, name))
    return out


def h03_sweep_reversal(x: Ctx) -> pd.DataFrame:
    ev = sweep_events(x)
    return _ev([x.idx[i] for i, _, _ in ev], [d for _, d, _ in ev],
               [x.idx[i] + pd.Timedelta(minutes=30) for i, _, _ in ev], level=[n for _, _, n in ev])


def h04_break_and_hold(x: Ctx, hold: int = 5) -> pd.DataFrame:
    T, D, X, L = [], [], [], []
    for d in x.days:
        w = _window(x, d, 575, 900)
        if len(w) == 0:
            continue
        p_all = x.day_pos[d]
        pre = p_all[p_all < w[0]]
        for name, side, lvl in _levels(x, d):
            if np.isnan(lvl):
                continue
            pre_rth = pre[x.mod[pre] >= RTH_OPEN] if name.startswith("ON") else pre
            if len(pre_rth) and ((x.c[pre_rth].max() >= lvl + 2 * TICK) if side > 0 else (x.c[pre_rth].min() <= lvl - 2 * TICK)):
                continue
            brk = (x.c[w] >= lvl + 2 * TICK) if side > 0 else (x.c[w] <= lvl - 2 * TICK)
            if not brk.any():
                continue
            k = int(np.argmax(brk))
            seg = w[k + 1:k + 1 + hold]
            if len(seg) == hold and (((x.c[seg] > lvl).all()) if side > 0 else ((x.c[seg] < lvl).all())):
                _put(T, D, X, x.idx[seg[-1]], side, x.idx[seg[-1]] + pd.Timedelta(minutes=30))
                L.append(name)
    return _ev(T, D, X, level=L)


def _m5(x: Ctx) -> pd.DataFrame:
    m5 = resample(x.df, "5min", mode="session", complete_only=True)
    pos = np.searchsorted(x.idx.as_unit("ns").asi8, m5.index.as_unit("ns").asi8)
    ok = (pos < x.n)
    ok[ok] = x.idx.as_unit("ns").asi8[pos[ok]] == m5.index.as_unit("ns").asi8[ok]
    m5 = m5[ok].copy()
    m5["pos"] = pos[ok]
    m5["mod_close"] = x.mod[m5["pos"].to_numpy()] + 1      # ET minute at which the 5M bar closes
    return m5


def displacement_5m(x: Ctx) -> pd.DataFrame:
    m5 = _m5(x)
    rng = m5["high"] - m5["low"]
    med = rng.rolling(48, min_periods=48).median().shift(1)
    body = (m5["close"] - m5["open"])
    flag = (rng >= 2.5 * med) & (body.abs() >= 0.7 * rng) & (rng > 0)
    flag &= (m5["mod_close"] > 575) & (m5["mod_close"] <= 900)
    sel = m5[flag.fillna(False)]
    return _ev(x.idx[sel["pos"].to_numpy()], np.sign(sel["close"] - sel["open"]).astype(int),
               x.idx[sel["pos"].to_numpy()] + pd.Timedelta(minutes=30))


def h05_displacement(x: Ctx) -> pd.DataFrame:
    return displacement_5m(x)


def h06_vwap_fade(x: Ctx, k: float = 0.25) -> pd.DataFrame:
    T, D, X = [], [], []
    tp = (x.h + x.l + x.c) / 3
    for d in x.days:
        scale = x.day.loc[d, "range_med20"]
        if np.isnan(scale):
            continue
        p = x.day_pos[d]
        r = p[(x.mod[p] >= RTH_OPEN) & (x.mod[p] <= RTH_LAST)]
        if len(r) == 0:
            continue
        vol = np.maximum(x.v[r], 0)
        vw = np.cumsum(tp[r] * vol) / np.maximum(np.cumsum(vol), 1e-9)
        dev = x.c[r] - vw
        inwin = (x.mod[r] >= 630) & (x.mod[r] < 900)
        for side in (+1, -1):
            trig = inwin & ((dev >= k * scale) if side > 0 else (dev <= -k * scale))
            if trig.any():
                i = r[int(np.argmax(trig))]
                _put(T, D, X, x.idx[i], -side, x.idx[i] + pd.Timedelta(minutes=30))
    return _ev(T, D, X)


def h07_orb(x: Ctx) -> pd.DataFrame:
    T, D, X = [], [], []
    for d in x.days:
        p = x.day_pos[d]
        orr = p[(x.mod[p] >= 570) & (x.mod[p] < 585)]
        w = p[(x.mod[p] >= 585) & (x.mod[p] < 660)]
        if len(orr) < 15 or len(w) == 0:
            continue
        hi, lo = x.h[orr].max(), x.l[orr].min()
        up, dn = x.c[w] > hi, x.c[w] < lo
        cand = up | dn
        if cand.any():
            k = int(np.argmax(cand))
            _put(T, D, X, x.idx[w[k]], 1 if up[k] else -1, et_time(d, 955))
    return _ev(T, D, X)


def h08_gap_fade(x: Ctx, k: float = 0.0025) -> pd.DataFrame:
    T, D, X = [], [], []
    for d in x.days:
        r = x.day.loc[d]
        i = x.bar(d, RTH_OPEN)
        if i < 0 or not r["prev_full"] or np.isnan(r["prev_rth_close"]):
            continue
        gap = x.o[i] - r["prev_rth_close"]
        if abs(gap) >= k * r["prev_rth_close"]:
            _put(T, D, X, x.idx[i], -int(np.sign(gap)), x.idx[i] + pd.Timedelta(minutes=59))
    return _ev(T, D, X)


def h09_relvol_surge(x: Ctx) -> pd.DataFrame:
    s = pd.DataFrame({"td": x.td, "mod": x.mod, "v": x.v})
    piv = s.pivot_table(index="td", columns="mod", values="v", aggfunc="first").sort_index()
    base = piv.shift(1).rolling(10, min_periods=5).median()
    b = base.stack().rename("base").reset_index()
    s = s.reset_index(drop=True).reset_index().merge(b, on=["td", "mod"], how="left").sort_values("index")
    bv = s["base"].to_numpy(float)
    rng = x.h - x.l
    flag = (x.v >= 4 * bv) & (np.abs(x.c - x.o) >= 0.5 * rng) & (rng > 0) & (x.mod >= 585) & (x.mod < 930)
    flag &= ~np.isnan(bv)
    i = np.nonzero(flag)[0]
    return _ev(x.idx[i], np.sign(x.c[i] - x.o[i]).astype(int), x.idx[i] + pd.Timedelta(minutes=15))


def h10_london_to_ny(x: Ctx) -> pd.DataFrame:
    T, D, X = [], [], []
    for d in x.days:
        lr = x.day.loc[d, "london_ret"]
        i = x.bar(d, RTH_OPEN - 1)
        if i >= 0 and not np.isnan(lr) and lr != 0:
            _put(T, D, X, x.idx[i], int(np.sign(lr)), x.idx[i] + pd.Timedelta(minutes=120))
    return _ev(T, D, X)


def h11_smc_composite(x: Ctx, within: int = 15, disp_k: float = 2.0) -> pd.DataFrame:
    sw = swings(x.df, 2)
    sh, _ = latest_confirmed_level(x.n, sw, 1)
    sl, _ = latest_confirmed_level(x.n, sw, -1)
    a = atr(x.df, 14).shift(1).to_numpy(float)
    body = x.c - x.o
    T, D, X = [], [], []
    for r, d, _ in sweep_events(x):
        disp_seen = False
        for j in range(r + 1, min(r + within + 1, x.n)):
            if x.td[j] != x.td[r] or x.mod[j] >= 900:
                break
            if not np.isnan(a[j]) and d * body[j] >= disp_k * a[j]:
                disp_seen = True
            lvl = sl[j] if d < 0 else sh[j]
            if disp_seen and not np.isnan(lvl) and ((x.c[j] < lvl) if d < 0 else (x.c[j] > lvl)):
                _put(T, D, X, x.idx[j], d, x.idx[j] + pd.Timedelta(minutes=30))
                break
    return _ev(T, D, X)


def h12_squeeze_breakout(x: Ctx) -> pd.DataFrame:
    m5 = _m5(x)
    c = m5["close"]
    ma, sd = c.rolling(20, min_periods=20).mean(), c.rolling(20, min_periods=20).std(ddof=0)
    bw = (4 * sd / ma).to_numpy(float)
    up, lo = (ma + 2 * sd).to_numpy(float), (ma - 2 * sd).to_numpy(float)
    prior_min = pd.Series(bw).shift(1).rolling(100, min_periods=100).min().to_numpy(float)
    cc, mc, pos = c.to_numpy(float), m5["mod_close"].to_numpy(), m5["pos"].to_numpy()
    T, D, X = [], [], []
    armed = -1
    for k in range(len(m5)):
        if not np.isnan(prior_min[k]) and bw[k] <= prior_min[k]:
            armed = k
            continue
        if armed >= 0 and k - armed <= 12 and 575 < mc[k] <= 900:
            dirn = 1 if cc[k] > up[k] else (-1 if cc[k] < lo[k] else 0)
            if dirn:
                _put(T, D, X, x.idx[pos[k]], dirn, x.idx[pos[k]] + pd.Timedelta(minutes=60))
                armed = -1
    return _ev(T, D, X)


def _vol_filter(x: Ctx, ev: pd.DataFrame, high: bool) -> pd.DataFrame:
    if ev.empty:
        return ev
    td = trading_date(pd.DatetimeIndex(ev["time"]))
    t = x.day
    prev_rv = t["prev_rv"].reindex(td).to_numpy(float)
    med = t["rv_med20"].reindex(td).to_numpy(float)
    ok = ~np.isnan(prev_rv) & ~np.isnan(med) & ((prev_rv > med) if high else (prev_rv < med))
    return ev[ok].reset_index(drop=True)


def h13_sweep_reversal_lowvol(x: Ctx) -> pd.DataFrame:
    return _vol_filter(x, h03_sweep_reversal(x), high=False)


def h14_displacement_highvol(x: Ctx) -> pd.DataFrame:
    return _vol_filter(x, h05_displacement(x), high=True)


@dataclass(frozen=True)
class Hypothesis:
    hid: str
    name: str
    detector: Callable[[Ctx], pd.DataFrame]
    allow_cross_day: bool = False
    benchmark: bool = False


REGISTRY: tuple[Hypothesis, ...] = (
    Hypothesis("B1", "RTH_LONG (buy 09:30, sell 16:00)", b1_rth_long, benchmark=True),
    Hypothesis("B2", "MOM30 (sign of last 30 min, hold 30 min)", b2_mom30, benchmark=True),
    Hypothesis("H01", "OVERNIGHT_LONG 16:00 -> 09:30", h01_overnight_long, allow_cross_day=True),
    Hypothesis("H02", "INTRADAY_MOMENTUM first half-hour -> last half-hour", h02_intraday_momentum),
    Hypothesis("H03", "SWEEP_REVERSAL of PDH/PDL/ONH/ONL", h03_sweep_reversal),
    Hypothesis("H04", "BREAK_AND_HOLD of PDH/PDL/ONH/ONL", h04_break_and_hold),
    Hypothesis("H05", "DISPLACEMENT_5M continuation", h05_displacement),
    Hypothesis("H06", "VWAP_EXTENSION_FADE", h06_vwap_fade),
    Hypothesis("H07", "OPENING_RANGE_BREAKOUT 15m, exit 15:55", h07_orb),
    Hypothesis("H08", "GAP_FADE >= 0.25 %, exit 10:30", h08_gap_fade),
    Hypothesis("H09", "RELATIVE_VOLUME_SURGE continuation", h09_relvol_surge),
    Hypothesis("H10", "LONDON_DIRECTION -> NY first 2 h", h10_london_to_ny),
    Hypothesis("H11", "SMC_COMPOSITE sweep + displacement + structure shift", h11_smc_composite),
    Hypothesis("H12", "VOLATILITY_SQUEEZE_BREAKOUT 5M", h12_squeeze_breakout),
    Hypothesis("H13", "SWEEP_REVERSAL on low-volatility days", h13_sweep_reversal_lowvol),
    Hypothesis("H14", "DISPLACEMENT continuation on high-volatility days", h14_displacement_highvol),
)


def get(hid: str) -> Hypothesis:
    for h in REGISTRY:
        if h.hid == hid:
            return h
    raise KeyError(hid)
