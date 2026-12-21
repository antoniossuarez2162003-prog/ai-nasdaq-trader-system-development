"""Market-structure engine: objective, non-repainting definitions.

Every object carries the bar index at which it becomes KNOWABLE (``*_idx`` and
``*_time`` = close time of that bar). Nothing is ever back-dated:

* Swing pivot at bar p (strength k): high[p] strictly greater than the k highs on
  each side. It is only confirmed at bar p+k (``confirm_idx``).
* BOS / CHOCH: close crosses the most recent swing level confirmed strictly
  before the crossing bar (identical semantics to the original
  ``market_structure.detect_structure_breaks``). CHOCH = break against the
  prevailing structure trend, BOS = with it.
* MSS: a CHOCH whose breaking bar is a displacement bar.
* Displacement: |close-open| >= k * ATR(14) at that bar.
* FVG: 3-candle imbalance completed at bar i (low[i] > high[i-2] bullish);
  optionally rejected when the 3 candles are not contiguous in time.
* IFVG: an FVG closed through on the far side -> inverted, known at that bar.
* Order block: last opposite-coloured candle (within ``ob_lookback`` bars)
  before a displacement BOS/CHOCH; known at the break bar.
* Breaker block: an order block later closed through -> breaker in the
  opposite direction, known at the invalidation bar.
* Premium/discount: position of close inside the dealing range formed by the
  latest confirmed swing high and swing low (0 = low, 1 = high).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from ..features.indicators import atr as atr_fn


def swings(df: pd.DataFrame, strength: int = 2) -> pd.DataFrame:
    """Strict pivots (same definition as original detect_swings); vectorised."""
    k = strength
    h = pd.Series(df["high"].to_numpy(float))
    l = pd.Series(df["low"].to_numpy(float))
    lh = h.rolling(k).max().shift(1)
    rh = h[::-1].rolling(k).max().shift(1)[::-1]
    ll = l.rolling(k).min().shift(1)
    rl = l[::-1].rolling(k).min().shift(1)[::-1]
    is_h = ((h > lh) & (h > rh)).to_numpy()
    is_l = ((l < ll) & (l < rl)).to_numpy()
    ph, pl = np.nonzero(is_h)[0], np.nonzero(is_l)[0]
    out = pd.DataFrame({
        "pivot_idx": np.r_[ph, pl].astype(np.int64),
        "kind": np.r_[np.ones(len(ph), int), -np.ones(len(pl), int)],
        "price": np.r_[h.to_numpy()[ph], l.to_numpy()[pl]],
    }).sort_values(["pivot_idx", "kind"], ascending=[True, False]).reset_index(drop=True)
    out["confirm_idx"] = out["pivot_idx"] + k
    out["pivot_time"] = df.index[out["pivot_idx"].to_numpy()]
    out["confirm_time"] = df.index[out["confirm_idx"].to_numpy()]
    return out


def latest_confirmed_level(n: int, sw: pd.DataFrame, kind: int, strict_before: bool = True) -> tuple[np.ndarray, np.ndarray]:
    """For each bar i: price and pivot index of the latest swing of ``kind`` confirmed before i.

    ``strict_before=True`` mirrors the original code (``pivot + strength < i``),
    i.e. a swing confirmed AT bar i is first usable at bar i+1.
    """
    level = np.full(n, np.nan)
    pivot = np.full(n, -1, dtype=np.int64)
    s = sw[sw["kind"] == kind]
    starts = s["confirm_idx"].to_numpy() + (1 if strict_before else 0)
    ok = starts < n
    level[starts[ok]] = s["price"].to_numpy()[ok]
    pivot[starts[ok]] = s["pivot_idx"].to_numpy()[ok]
    # forward fill (later pivots overwrite earlier ones since confirm order == pivot order)
    lv = pd.Series(level).ffill().to_numpy()
    pv = pd.Series(np.where(pivot >= 0, pivot, np.nan)).ffill().to_numpy()
    return lv, np.where(np.isnan(pv), -1, pv).astype(np.int64)


def structure_events(df: pd.DataFrame, sw: pd.DataFrame, displacement: np.ndarray | None = None,
                     retire_broken: bool = False) -> pd.DataFrame:
    """BOS/CHOCH/MSS events. ``retire_broken=False`` reproduces the original semantics."""
    n = len(df)
    c = df["close"].to_numpy(float)
    sh, sh_p = latest_confirmed_level(n, sw, 1)
    sl, sl_p = latest_confirmed_level(n, sw, -1)
    disp = displacement if displacement is not None else np.zeros(n, bool)
    trend = 0
    used: set[tuple[int, int]] = set()
    rows = []
    for i in range(1, n):
        for kind, lvl, piv in ((1, sh[i], sh_p[i]), (-1, sl[i], sl_p[i])):
            if np.isnan(lvl):
                continue
            if retire_broken and (kind, piv) in used:
                continue
            crossed = (c[i - 1] <= lvl < c[i]) if kind == 1 else (c[i - 1] >= lvl > c[i])
            if not crossed:
                continue
            etype = "CHOCH" if trend == -kind else "BOS"
            rows.append((i, kind, etype, float(lvl), int(piv), bool(disp[i]), etype == "CHOCH" and bool(disp[i])))
            trend = kind
            used.add((kind, piv))
    ev = pd.DataFrame(rows, columns=["idx", "direction", "type", "level", "swing_pivot_idx", "displacement", "mss"])
    ev["time"] = df.index[ev["idx"].to_numpy()] if len(ev) else pd.DatetimeIndex([], tz="UTC")
    return ev


def displacement_flags(df: pd.DataFrame, k: float = 1.5, atr_period: int = 14) -> np.ndarray:
    a = atr_fn(df, atr_period).shift(1)  # ATR of prior bars: the displacement bar must stand out
    body = (df["close"] - df["open"]).abs()
    return (body >= k * a).fillna(False).to_numpy()


def fair_value_gaps(df: pd.DataFrame, bar_minutes: int | None = None, min_gap: float = 0.0,
                    require_displacement: np.ndarray | None = None) -> pd.DataFrame:
    """3-candle FVGs known at the close of the third candle."""
    h, l = df["high"].to_numpy(float), df["low"].to_numpy(float)
    t = df.index
    rows = []
    for i in range(2, len(df)):
        if bar_minutes is not None and (t[i] - t[i - 2]) != pd.Timedelta(minutes=2 * bar_minutes):
            continue  # gap-safe: the three candles must be contiguous
        if require_displacement is not None and not require_displacement[i - 1]:
            continue
        if l[i] - h[i - 2] > min_gap:
            rows.append((i, 1, float(h[i - 2]), float(l[i])))
        if l[i - 2] - h[i] > min_gap:
            rows.append((i, -1, float(h[i]), float(l[i - 2])))
    out = pd.DataFrame(rows, columns=["idx", "direction", "bottom", "top"])
    out["time"] = t[out["idx"].to_numpy()] if len(out) else pd.DatetimeIndex([], tz="UTC")
    return out


def fvg_lifecycle(df: pd.DataFrame, fvgs: pd.DataFrame, max_age: int = 500) -> pd.DataFrame:
    """First touch (mitigation) and inversion (IFVG) bar for each FVG; -1 = not (yet) occurred."""
    h, l, c = (df[k].to_numpy(float) for k in ("high", "low", "close"))
    n = len(df)
    touch, inv = [], []
    for r in fvgs.itertuples(index=False):
        ti = ii = -1
        for j in range(r.idx + 1, min(n, r.idx + 1 + max_age)):
            if ti < 0 and l[j] <= r.top and h[j] >= r.bottom:
                ti = j
            if (r.direction == 1 and c[j] < r.bottom) or (r.direction == -1 and c[j] > r.top):
                ii = j
                break
        touch.append(ti)
        inv.append(ii)
    out = fvgs.copy()
    out["mitigated_idx"] = touch
    out["inverted_idx"] = inv
    return out


def order_blocks(df: pd.DataFrame, events: pd.DataFrame, ob_lookback: int = 10, max_age: int = 2000) -> pd.DataFrame:
    """Order blocks from displacement breaks, plus breaker transition (invalidation by close)."""
    o, h, l, c = (df[k].to_numpy(float) for k in ("open", "high", "low", "close"))
    n = len(df)
    rows = []
    for e in events.itertuples(index=False):
        if not e.displacement:
            continue
        i, d = e.idx, e.direction
        for j in range(i - 1, max(-1, i - 1 - ob_lookback), -1):
            opposite = (c[j] < o[j]) if d == 1 else (c[j] > o[j])
            if not opposite:
                continue
            top, bottom = float(h[j]), float(l[j])
            inv = -1
            for k in range(i + 1, min(n, i + 1 + max_age)):
                if (d == 1 and c[k] < bottom) or (d == -1 and c[k] > top):
                    inv = k
                    break
            rows.append((j, i, d, top, bottom, inv))
            break
    out = pd.DataFrame(rows, columns=["candle_idx", "known_idx", "direction", "top", "bottom", "invalidated_idx"])
    out["breaker_direction"] = -out["direction"]
    return out


def premium_discount(df: pd.DataFrame, sw: pd.DataFrame) -> pd.Series:
    n = len(df)
    sh, _ = latest_confirmed_level(n, sw, 1, strict_before=False)
    sl, _ = latest_confirmed_level(n, sw, -1, strict_before=False)
    rng = sh - sl
    pos = (df["close"].to_numpy(float) - sl) / np.where(rng > 0, rng, np.nan)
    return pd.Series(pos, index=df.index, name="pd_position")


@dataclass
class StructureState:
    swings: pd.DataFrame
    events: pd.DataFrame
    fvgs: pd.DataFrame
    order_blocks: pd.DataFrame
    per_bar: pd.DataFrame  # trend, last event, swing levels, pd position (state AFTER each bar)


def analyze(df: pd.DataFrame, strength: int = 2, disp_k: float = 1.5, bar_minutes: int | None = None,
            retire_broken: bool = False) -> StructureState:
    sw = swings(df, strength)
    disp = displacement_flags(df, disp_k)
    ev = structure_events(df, sw, disp, retire_broken=retire_broken)
    fv = fvg_lifecycle(df, fair_value_gaps(df, bar_minutes=bar_minutes))
    ob = order_blocks(df, ev)
    n = len(df)
    trend = np.zeros(n)
    last_dir = np.zeros(n)
    last_idx = np.full(n, -1)
    if len(ev):
        trend[ev["idx"].to_numpy()] = ev["direction"].to_numpy()
        last_idx[ev["idx"].to_numpy()] = ev["idx"].to_numpy()
    trend_s = pd.Series(np.where(trend == 0, np.nan, trend)).ffill().fillna(0).to_numpy()
    last_dir = trend_s.copy()
    last_idx = pd.Series(np.where(last_idx < 0, np.nan, last_idx)).ffill().fillna(-1).to_numpy().astype(int)
    sh, _ = latest_confirmed_level(n, sw, 1, strict_before=False)
    sl, _ = latest_confirmed_level(n, sw, -1, strict_before=False)
    per_bar = pd.DataFrame({"trend": trend_s, "last_event_dir": last_dir, "last_event_idx": last_idx,
                            "swing_high": sh, "swing_low": sl, "displacement": disp}, index=df.index)
    per_bar["pd_position"] = premium_discount(df, sw).to_numpy()
    return StructureState(sw, ev, fv, ob, per_bar)
