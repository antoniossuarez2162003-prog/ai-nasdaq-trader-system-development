"""Event-study evaluator for Phase N hypotheses (docs/phase_n/HYPOTHESIS_REGISTRY.md).

An *event* is a decision taken at the close of a 1-minute bar (``time``) with a ``direction`` (+1/-1)
and a target ``exit_time``. The evaluation is deliberately simple and hard to overfit:

* entry: MARKET at the OPEN of the next bar (it must be <= 5 minutes later and in the same CME
  trading date, otherwise the event is dropped as stale);
* exit: MARKET at the CLOSE of the last bar whose close time is <= ``exit_time``. Unless
  ``allow_cross_day`` is set, the exit is truncated to the last bar of the entry's trading date
  (no position is carried through the daily halt or a weekend);
* no stops or targets: the hypothesis is about the direction of the move over a fixed horizon,
  so there are no exit parameters to tune;
* costs: commission and slippage are charged in points per round trip (``CostSpec``);
* one position at a time: an event whose entry bar is not after the previous exit bar is skipped.

Statistics use a trading-day block bootstrap (events on the same day are resampled together), a
one-sided t-test, the minimum detectable effect at 80 % power, and a random-time null that keeps
each event's direction, its 30-minute ET time-of-day bucket and its holding time, but draws the
decision bar at random from the sample. The null answers: does the event TIMING carry information
beyond time-of-day drift and the market's direction over the sample?
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from ..data.sessions import et_minute_of_day, trading_date
from ..stats.inference import t_test_mean

Z95, Z80 = 1.6448536269514722, 0.8416212335729143


@dataclass(frozen=True)
class CostSpec:
    name: str = "BASE"
    commission_per_side_usd: float = 1.0
    entry_slip_ticks: int = 1
    exit_slip_ticks: int = 1
    point_value: float = 2.0
    tick: float = 0.25

    @property
    def points(self) -> float:
        return 2 * self.commission_per_side_usd / self.point_value + (self.entry_slip_ticks + self.exit_slip_ticks) * self.tick


BASE = CostSpec()
STRESS = CostSpec("STRESS", 1.5, 2, 2)
ZERO = CostSpec("ZERO", 0.0, 0, 0)


class BarArrays:
    """Pre-computed arrays for one 1-minute frame (bar-close UTC index)."""

    def __init__(self, df: pd.DataFrame):
        self.index = df.index
        self.t = np.asarray(df.index.as_unit("ns").asi8)
        self.open = df["open"].to_numpy(float)
        self.close = df["close"].to_numpy(float)
        self.td = trading_date(df.index).astype("int64")
        self.mod = et_minute_of_day(df.index)          # ET minute of the bar OPEN
        self.n = len(df)
        # last bar position of each trading date
        last = np.r_[self.td[1:] != self.td[:-1], True]
        last_pos = np.nonzero(last)[0]
        self.day_last = np.repeat(last_pos, np.diff(np.r_[-1, last_pos]))

    def positions(self, times: pd.DatetimeIndex) -> np.ndarray:
        pos = np.searchsorted(self.t, np.asarray(pd.DatetimeIndex(times).as_unit("ns").asi8))
        ok = (pos < self.n)
        ok[ok] = self.t[pos[ok]] == np.asarray(pd.DatetimeIndex(times).as_unit("ns").asi8)[ok]
        return np.where(ok, pos, -1)


def outcomes(b: BarArrays, i: np.ndarray, hold_ns: np.ndarray, direction: np.ndarray,
             allow_cross_day: bool = False, max_entry_delay_min: int = 5) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Vectorised: decision bar positions ``i`` -> (entry_pos, exit_pos, gross_points); invalid -> exit_pos -1."""
    i = np.asarray(i, dtype=np.int64)
    e = i + 1
    valid = (i >= 0) & (e < b.n)
    ec = np.clip(e, 0, b.n - 1)
    ic = np.clip(i, 0, b.n - 1)
    valid &= (b.t[ec] - b.t[ic]) <= max_entry_delay_min * 60_000_000_000
    valid &= b.td[ec] == b.td[ic]
    target = b.t[ic] + hold_ns
    x = np.searchsorted(b.t, target, side="right") - 1
    if not allow_cross_day:
        x = np.minimum(x, b.day_last[ec])
    valid &= x >= e
    x = np.where(valid, x, -1)
    gross = np.where(valid, direction * (b.close[np.clip(x, 0, b.n - 1)] - b.open[ec]), np.nan)
    return np.where(valid, e, -1), x, gross


def evaluate_events(df: pd.DataFrame, events: pd.DataFrame, cost: CostSpec = BASE, allow_cross_day: bool = False,
                    window: tuple[pd.Timestamp, pd.Timestamp] | None = None, b: BarArrays | None = None) -> pd.DataFrame:
    """Non-overlapping trades for ``events`` (columns time, direction, exit_time)."""
    cols = ["time", "direction", "entry_time", "exit_time", "entry", "exit", "gross_pts", "net_pts", "net_usd", "tdate"]
    if events is None or len(events) == 0:
        return pd.DataFrame(columns=cols)
    ev = events.sort_values("time", kind="stable")
    if window is not None:
        ev = ev[(ev["time"] >= window[0]) & (ev["time"] < window[1])]
    if ev.empty:
        return pd.DataFrame(columns=cols)
    b = b or BarArrays(df)
    i = b.positions(pd.DatetimeIndex(ev["time"]))
    hold = (pd.DatetimeIndex(ev["exit_time"]).as_unit("ns").asi8 - pd.DatetimeIndex(ev["time"]).as_unit("ns").asi8)
    d = ev["direction"].to_numpy(np.int64)
    e, x, gross = outcomes(b, i, hold, d, allow_cross_day)
    rows, last_exit = [], -1
    for k in range(len(ev)):
        if x[k] < 0 or e[k] <= last_exit:
            continue
        last_exit = x[k]
        net = gross[k] - cost.points
        rows.append((ev["time"].iat[k], int(d[k]), b.index[e[k]], b.index[x[k]], b.open[e[k]], b.close[x[k]],
                     gross[k], net, net * cost.point_value, int(b.td[e[k]])))
    return pd.DataFrame(rows, columns=cols)


# ------------------------------------------------------------------------------------------ statistics
def _day_block_boot(x: np.ndarray, days: np.ndarray, n_boot: int, seed: int) -> np.ndarray:
    u, inv = np.unique(days, return_inverse=True)
    sums = np.bincount(inv, weights=x)
    cnts = np.bincount(inv).astype(float)
    rng = np.random.default_rng(seed)
    pick = rng.integers(0, len(u), size=(n_boot, len(u)))
    return sums[pick].sum(1) / cnts[pick].sum(1)


def max_drawdown(x: np.ndarray) -> float:
    if len(x) == 0:
        return 0.0
    eq = np.r_[0.0, np.cumsum(x)]
    return float((np.maximum.accumulate(eq) - eq).max())


def summarize(trades: pd.DataFrame, n_boot: int = 10_000, seed: int = 0, folds: int = 4, point_value: float = 2.0) -> dict:
    x = trades["net_pts"].to_numpy(float) if len(trades) else np.array([])
    n = len(x)
    out: dict = {"n": n}
    if n == 0:
        return out
    sd = float(x.std(ddof=1)) if n > 1 else float("nan")
    gw, gl = x[x > 0].sum(), -x[x < 0].sum()
    out.update({"mean_pts": float(x.mean()), "mean_usd": float(x.mean() * point_value), "median_pts": float(np.median(x)),
                "sd_pts": sd, "hit_rate": float((x > 0).mean()), "profit_factor": float(gw / gl) if gl > 0 else float("inf"),
                "total_usd": float(x.sum() * point_value), "max_dd_usd": max_drawdown(x * point_value),
                "gross_mean_pts": float(trades["gross_pts"].mean()), "days": int(trades["tdate"].nunique()),
                "long_share": float((trades["direction"] > 0).mean())})
    if n > 1 and sd > 0:
        tt = t_test_mean(x)
        out["t_stat"] = tt["t"]
        out["p_t_one_sided"] = tt["p_one_sided"]
        out["mde_pts_80pct_power"] = float((Z95 + Z80) * sd / np.sqrt(n))
    if n >= 5:
        bm = _day_block_boot(x, trades["tdate"].to_numpy(), n_boot, seed)
        out["ci95_mean_pts"] = [float(np.quantile(bm, .025)), float(np.quantile(bm, .975))]
        out["p_boot_one_sided"] = float((1 + np.sum(bm - x.mean() >= x.mean())) / (n_boot + 1))
    k = np.array_split(x, folds) if n >= folds else []
    out["fold_net_usd"] = [float(f.sum() * point_value) for f in k]
    out["folds_positive"] = int(sum(f.sum() > 0 for f in k))
    return out


def random_time_null(df: pd.DataFrame, trades: pd.DataFrame, cost: CostSpec = BASE, runs: int = 2000, seed: int = 0,
                     bucket_min: int = 30, allow_cross_day: bool = False,
                     window: tuple[pd.Timestamp, pd.Timestamp] | None = None, b: BarArrays | None = None) -> dict:
    """Null distribution of the mean net points when each trade's decision bar is redrawn at random
    from bars in the same ET time-of-day bucket (inside ``window``), keeping direction and holding time."""
    if len(trades) < 2:
        return {"runs": 0}
    b = b or BarArrays(df)
    i_real = b.positions(pd.DatetimeIndex(trades["time"]))
    hold = (pd.DatetimeIndex(trades["exit_time"]).as_unit("ns").asi8 - pd.DatetimeIndex(trades["time"]).as_unit("ns").asi8)
    d = trades["direction"].to_numpy(np.int64)
    bucket = b.mod // bucket_min
    elig = np.ones(b.n, bool)
    if window is not None:
        elig &= (b.t >= pd.Timestamp(window[0]).value) & (b.t < pd.Timestamp(window[1]).value)
    rng = np.random.default_rng(seed)
    draws = np.empty((len(trades), runs), dtype=np.int64)
    for k in range(len(trades)):
        pool = np.nonzero(elig & (bucket == bucket[i_real[k]]))[0]
        draws[k] = rng.choice(pool, size=runs) if len(pool) else -1
    _, x, gross = outcomes(b, draws.ravel(), np.repeat(hold, runs), np.repeat(d, runs), allow_cross_day)
    g = gross.reshape(len(trades), runs) - cost.points
    means = np.nanmean(g, axis=0)
    obs = float(trades["net_pts"].mean())
    return {"runs": runs, "null_mean_pts": float(np.nanmean(means)), "null_p95_pts": float(np.nanquantile(means, .95)),
            "p_null_one_sided": float((1 + np.sum(means >= obs)) / (runs + 1)),
            "invalid_draw_share": float(np.isnan(gross).mean())}
