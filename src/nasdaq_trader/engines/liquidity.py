"""Liquidity engine: reference levels, each tagged with the time it becomes identifiable.

All per-bar columns are causal: the value at bar t uses only levels whose
``available_at <= t``.

* PDH/PDL, PWH/PWL, PMH/PML: prior trading day/week/month extremes, available
  at that period's scheduled close (17:00 ET of its last trading date).
* Session highs/lows (ASIA, LONDON, NY_AM): most recently COMPLETED session,
  available at the session's scheduled end (not at its last printed bar).
* Opening range (NY 09:30-09:45 ET by default): available at 09:45 ET, valid
  until the trading day ends.
* Equal highs/lows: two confirmed swing pivots within ``tol_ticks``; available
  at the confirmation of the second pivot; ``taken`` once price trades through.
* External / internal swing liquidity: latest confirmed swing on a higher (1H)
  and lower (5M) timeframe respectively.
* Volume profile (prior trading day): POC / VAH / VAL from 1-minute typical
  price binned to ``bin_points``; an approximation (no tick-level volume).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..data.sessions import ET, SESSION_WINDOWS, trading_date, trading_day_end_utc
from ..data.timeframes import align_to
from . import structure


def _period_levels(df: pd.DataFrame, period: str) -> pd.DataFrame:
    td = pd.Series(trading_date(df.index), index=df.index)
    tdt = pd.to_datetime(td.astype("datetime64[ns]"))
    if period == "D":
        key = tdt
    elif period == "W":
        key = tdt.dt.to_period("W-FRI").dt.start_time
    elif period == "M":
        key = tdt.dt.to_period("M").dt.start_time
    else:
        raise ValueError(period)
    g = df.groupby(key.to_numpy())
    lv = pd.DataFrame({"high": g["high"].max(), "low": g["low"].min(), "last_tdate": tdt.groupby(key.to_numpy()).max()})
    lv["available_at"] = [trading_day_end_utc(d.date()) for d in lv["last_tdate"]]
    return lv.set_index("available_at").sort_index()


def _session_levels(df: pd.DataFrame, name: str) -> pd.DataFrame:
    a, b = SESSION_WINDOWS[name]
    wall = (df.index - pd.Timedelta(minutes=1)).tz_convert(ET).tz_localize(None)
    mod = (wall.hour * 60 + wall.minute).to_numpy()
    if a > b:
        mask = (mod >= a) | (mod < b)
        end_day = wall.normalize() + pd.to_timedelta(np.where(mod >= a, 1, 0), unit="D")
    else:
        mask = (mod >= a) & (mod < b)
        end_day = wall.normalize()
    end_wall = (end_day + pd.Timedelta(minutes=b))[mask]
    sub = df[mask]
    if sub.empty:
        return pd.DataFrame(columns=["high", "low"])
    g = sub.groupby(end_wall)
    lv = pd.DataFrame({"high": g["high"].max(), "low": g["low"].min()})
    lv.index = pd.DatetimeIndex(lv.index).tz_localize(ET, ambiguous="NaT", nonexistent="shift_forward").tz_convert("UTC")
    lv = lv[~lv.index.isna()]
    return lv[lv.index <= df.index[-1]].sort_index()


def opening_range(df: pd.DataFrame, start_min: int = 9 * 60 + 30, minutes: int = 15) -> pd.DataFrame:
    """Per-bar OR high/low for the current trading day, NaN until the range is complete."""
    wall = (df.index - pd.Timedelta(minutes=1)).tz_convert(ET).tz_localize(None)
    mod = (wall.hour * 60 + wall.minute).to_numpy()
    td = trading_date(df.index)
    in_or = (mod >= start_min) & (mod < start_min + minutes)
    sub = df[in_or]
    g = sub.groupby(td[in_or])
    orh, orl = g["high"].max(), g["low"].min()
    end_wall = pd.to_datetime(orh.index.astype("datetime64[ns]")) + pd.Timedelta(minutes=start_min + minutes)
    avail = pd.DatetimeIndex(end_wall).tz_localize(ET).tz_convert("UTC")
    out = pd.DataFrame({"or_high": np.nan, "or_low": np.nan}, index=df.index)
    avail_map = dict(zip(orh.index, avail))
    hi_map, lo_map = orh.to_dict(), orl.to_dict()
    av = np.array([avail_map.get(d, pd.NaT) for d in td], dtype=object)
    ready = np.array([a is not pd.NaT and t >= a for a, t in zip(av, df.index)])
    out.loc[ready, "or_high"] = [hi_map[d] for d in td[ready]]
    out.loc[ready, "or_low"] = [lo_map[d] for d in td[ready]]
    return out


def equal_levels(df: pd.DataFrame, sw: pd.DataFrame, tol_ticks: int = 4, tick: float = 0.25,
                 lookback_swings: int = 10) -> pd.DataFrame:
    """Equal highs (kind=1) / equal lows (kind=-1) with availability and the bar they were taken."""
    h, l = df["high"].to_numpy(float), df["low"].to_numpy(float)
    rows = []
    for kind in (1, -1):
        s = sw[sw["kind"] == kind].reset_index(drop=True)
        for j in range(1, len(s)):
            for i in range(max(0, j - lookback_swings), j):
                if abs(s.loc[j, "price"] - s.loc[i, "price"]) <= tol_ticks * tick + 1e-9:
                    level = max(s.loc[i, "price"], s.loc[j, "price"]) if kind == 1 else min(s.loc[i, "price"], s.loc[j, "price"])
                    known = int(s.loc[j, "confirm_idx"])
                    # an intervening print beyond the level between the pivots disqualifies it
                    a, b = int(s.loc[i, "pivot_idx"]) + 1, int(s.loc[j, "pivot_idx"])
                    if b > a and ((kind == 1 and h[a:b].max() > level) or (kind == -1 and l[a:b].min() < level)):
                        continue
                    after = h[known + 1:] > level if kind == 1 else l[known + 1:] < level
                    taken = known + 1 + int(np.argmax(after)) if after.any() else -1
                    rows.append((kind, float(level), known, taken))
                    break
    out = pd.DataFrame(rows, columns=["kind", "level", "known_idx", "taken_idx"])
    return out.drop_duplicates(["kind", "level", "known_idx"]).sort_values("known_idx").reset_index(drop=True)


def volume_profile_levels(df: pd.DataFrame, bin_points: float = 1.0, value_area: float = 0.70) -> pd.DataFrame:
    """Prior-trading-day POC/VAH/VAL indexed by availability time (that day's close)."""
    td = trading_date(df.index)
    tp = ((df["high"] + df["low"] + df["close"]) / 3.0).to_numpy()
    vol = df["volume"].to_numpy(float)
    rows = {}
    for d in np.unique(td):
        m = td == d
        if vol[m].sum() <= 0:
            continue
        bins = np.round(tp[m] / bin_points) * bin_points
        prof = pd.Series(vol[m]).groupby(bins).sum().sort_index()
        poc = float(prof.idxmax())
        order = prof.sort_values(ascending=False)
        cum = order.cumsum() / order.sum()
        va = order.index[: int(np.searchsorted(cum.to_numpy(), value_area) + 1)]
        rows[trading_day_end_utc(pd.Timestamp(d).date())] = (poc, float(max(va)), float(min(va)))
    out = pd.DataFrame.from_dict(rows, orient="index", columns=["poc", "vah", "val"]).sort_index()
    return out[out.index <= df.index[-1]]


def _most_recent_active(levels: pd.DataFrame, n: int) -> np.ndarray:
    """Per bar: the most recently formed level that is known and not yet taken (NaN if none)."""
    arr = np.full(n, np.nan)
    starts: dict[int, list] = {}
    for r in levels.itertuples(index=False):
        starts.setdefault(r.known_idx, []).append(r)
    active: list = []
    for i in range(n):
        active.extend(starts.get(i, ()))
        active = [r for r in active if r.taken_idx < 0 or r.taken_idx > i]
        if active:
            arr[i] = active[-1].level
    return arr


def compute_levels(df: pd.DataFrame, m5: pd.DataFrame | None = None, h1: pd.DataFrame | None = None,
                   strength: int = 2, tol_ticks: int = 4, with_volume_profile: bool = True) -> pd.DataFrame:
    """All per-bar liquidity columns aligned to the 1-minute index (causal)."""
    out = pd.DataFrame(index=df.index)
    for period, (hc, lc) in {"D": ("pdh", "pdl"), "W": ("pwh", "pwl"), "M": ("pmh", "pml")}.items():
        lv = _period_levels(df, period)
        al = align_to(df.index, lv, ["high", "low"])
        out[hc], out[lc] = al["high"].to_numpy(), al["low"].to_numpy()
    for name in ("ASIA", "LONDON", "NY_AM"):
        lv = _session_levels(df, name)
        if len(lv):
            al = align_to(df.index, lv, ["high", "low"])
            out[f"{name.lower()}_high"], out[f"{name.lower()}_low"] = al["high"].to_numpy(), al["low"].to_numpy()
        else:
            out[f"{name.lower()}_high"] = out[f"{name.lower()}_low"] = np.nan
    out = out.join(opening_range(df))
    for tf_name, frame in (("int", m5), ("ext", h1)):
        if frame is None or len(frame) < 10:
            out[f"{tf_name}_swing_high"] = out[f"{tf_name}_swing_low"] = np.nan
            continue
        sw = structure.swings(frame, strength)
        sh, _ = structure.latest_confirmed_level(len(frame), sw, 1, strict_before=False)
        sl, _ = structure.latest_confirmed_level(len(frame), sw, -1, strict_before=False)
        tmp = pd.DataFrame({"sh": sh, "sl": sl}, index=frame.index)
        al = align_to(df.index, tmp, ["sh", "sl"])
        out[f"{tf_name}_swing_high"], out[f"{tf_name}_swing_low"] = al["sh"].to_numpy(), al["sl"].to_numpy()
    if m5 is not None and len(m5) > 10:
        sw5 = structure.swings(m5, strength)
        eq = equal_levels(m5, sw5, tol_ticks=tol_ticks)
        for kind, col in ((1, "eqh"), (-1, "eql")):
            arr = _most_recent_active(eq[eq["kind"] == kind], len(m5))
            tmp = pd.DataFrame({col: arr}, index=m5.index)
            out[col] = align_to(df.index, tmp, [col])[col].to_numpy()
    else:
        out["eqh"] = out["eql"] = np.nan
    if with_volume_profile:
        vp = volume_profile_levels(df)
        if len(vp):
            al = align_to(df.index, vp, ["poc", "vah", "val"])
            for ccol in ("poc", "vah", "val"):
                out[f"pd_{ccol}"] = al[ccol].to_numpy()
    return out
