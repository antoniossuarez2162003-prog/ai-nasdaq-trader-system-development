"""Performance metrics from closed trades and mark-to-market equity.

Daily statistics use the CME trading date of each trade's EXIT (P&L realized that day);
days with no trades inside the evaluated window count as zero-P&L days so Sharpe is not
inflated by ignoring flat days.
"""
from __future__ import annotations

import math

import numpy as np
import pandas as pd

from ..data.sessions import SESSION_WINDOWS, session_labels, trading_date

TRADING_DAYS = 252


def max_drawdown(curve: np.ndarray) -> tuple[float, int, int]:
    """Largest peak-to-trough decline of a cumulative curve (>=0), with peak/trough indices."""
    c = np.asarray(curve, float)
    if len(c) == 0:
        return 0.0, 0, 0
    c = np.r_[0.0, c]
    peaks = np.maximum.accumulate(c)
    dd = peaks - c
    j = int(dd.argmax())
    i = int(c[: j + 1].argmax())
    return float(dd[j]), max(i - 1, 0), max(j - 1, 0)


def daily_pnl(trades: pd.DataFrame, window: tuple[pd.Timestamp, pd.Timestamp] | None = None) -> pd.Series:
    if trades.empty:
        return pd.Series(dtype=float)
    d = pd.Series(trading_date(pd.DatetimeIndex(trades["exit_time"])), index=trades.index)
    s = trades.groupby(d)["net_pnl"].sum()
    s.index = pd.DatetimeIndex(s.index)
    if window is not None:
        all_days = pd.DatetimeIndex(np.unique(trading_date(pd.date_range(window[0], window[1], freq="1h", tz="UTC"))))
        all_days = all_days[all_days.day_of_week < 5]
        s = s.reindex(all_days.union(s.index), fill_value=0.0)
    return s


def longest_streak(mask: np.ndarray) -> int:
    best = cur = 0
    for m in mask:
        cur = cur + 1 if m else 0
        best = max(best, cur)
    return best


def compute_metrics(trades: pd.DataFrame, account: float = 10_000.0,
                    window: tuple[pd.Timestamp, pd.Timestamp] | None = None) -> dict:
    n = len(trades)
    out: dict = {"trades": n}
    if n == 0:
        out.update({k: 0.0 for k in ("net_pnl", "win_rate", "profit_factor", "expectancy_usd", "expectancy_r",
                                     "max_drawdown_usd", "sharpe", "sortino")})
        return out
    pnl = trades["net_pnl"].to_numpy(float)
    r = trades["r_multiple"].to_numpy(float)
    wins, losses = pnl[pnl > 0], pnl[pnl <= 0]
    gp, gl = wins.sum(), -losses.sum()
    cum = np.cumsum(pnl)
    mdd, _, _ = max_drawdown(cum)
    dp = daily_pnl(trades, window)
    dret = dp / account
    sd = dret.std(ddof=1) if len(dret) > 1 else float("nan")
    downside = np.sqrt(np.mean(np.minimum(dret, 0) ** 2)) if len(dret) else float("nan")
    years = max(len(dp), 1) / TRADING_DAYS
    total_ret = pnl.sum() / account
    cagr = (1 + total_ret) ** (1 / years) - 1 if total_ret > -1 else -1.0
    hold = (pd.to_datetime(trades["exit_time"]) - pd.to_datetime(trades["entry_time"])).dt.total_seconds() / 60
    out.update({
        "net_pnl": float(pnl.sum()),
        "gross_pnl": float(trades["gross_pnl"].sum()),
        "commission": float(trades["commission"].sum()),
        "win_rate": float((pnl > 0).mean()),
        "avg_win": float(wins.mean()) if len(wins) else 0.0,
        "avg_loss": float(losses.mean()) if len(losses) else 0.0,
        "payoff_ratio": float(wins.mean() / -losses.mean()) if len(wins) and len(losses) and losses.mean() < 0 else float("nan"),
        "profit_factor": float(gp / gl) if gl > 0 else float("inf") if gp > 0 else 0.0,
        "expectancy_usd": float(pnl.mean()),
        "expectancy_r": float(r.mean()),
        "r_std": float(r.std(ddof=1)) if n > 1 else float("nan"),
        "max_drawdown_usd": mdd,
        "max_drawdown_pct": mdd / account,
        "recovery_factor": float(pnl.sum() / mdd) if mdd > 0 else float("inf"),
        "days": len(dp),
        "trading_days_with_trades": int((dp != 0).sum()),
        "sharpe": float(dret.mean() / sd * math.sqrt(TRADING_DAYS)) if sd and sd > 0 else float("nan"),
        "sortino": float(dret.mean() / downside * math.sqrt(TRADING_DAYS)) if downside and downside > 0 else float("nan"),
        "cagr": float(cagr),
        "calmar": float(cagr / (mdd / account)) if mdd > 0 else float("inf"),
        "max_consecutive_losses": longest_streak(pnl <= 0),
        "max_consecutive_wins": longest_streak(pnl > 0),
        "avg_hold_minutes": float(hold.mean()),
        "avg_mae_points": float(trades["mae_points"].mean()),
        "avg_mfe_points": float(trades["mfe_points"].mean()),
        "long_trades": int((trades["direction"] > 0).sum()),
        "short_trades": int((trades["direction"] < 0).sum()),
        "end_of_data_exits": int((trades["exit_reason"] == "END_OF_DATA").sum()),
    })
    return out


def breakdown(trades: pd.DataFrame, by: str | pd.Series) -> pd.DataFrame:
    if trades.empty:
        return pd.DataFrame()
    g = trades.groupby(by)
    return pd.DataFrame({"trades": g.size(), "net_pnl": g["net_pnl"].sum(), "win_rate": g["net_pnl"].apply(lambda x: (x > 0).mean()),
                         "expectancy_r": g["r_multiple"].mean()})


def session_breakdown(trades: pd.DataFrame) -> pd.DataFrame:
    """Closed-trade performance by the ET session in which each trade entered.

    All defined Globex session buckets are returned, including zero-trade
    sessions. OFF is included only when at least one entry is outside the
    configured session windows; it is never silently folded into another
    session. Entry timestamps must be timezone-aware.
    """
    columns = ["trades", "net_pnl", "win_rate", "expectancy_r"]
    sessions = list(SESSION_WINDOWS)
    if trades.empty:
        return pd.DataFrame(
            {"trades": pd.Series(0, index=sessions, dtype="int64"),
             "net_pnl": 0.0, "win_rate": 0.0, "expectancy_r": 0.0},
            columns=columns,
        ).rename_axis("session")
    if "entry_time" not in trades or "net_pnl" not in trades or "r_multiple" not in trades:
        raise ValueError("session_breakdown requires entry_time, net_pnl and r_multiple columns")
    entry_times = pd.DatetimeIndex(pd.to_datetime(trades["entry_time"]))
    labels = pd.Series(session_labels(entry_times), index=trades.index, name="session")
    grouped = trades.groupby(labels, sort=False)
    result = pd.DataFrame({
        "trades": grouped.size(),
        "net_pnl": grouped["net_pnl"].sum(),
        "win_rate": grouped["net_pnl"].apply(lambda values: (values > 0).mean()),
        "expectancy_r": grouped["r_multiple"].mean(),
    })
    order = sessions + (["OFF"] if "OFF" in result.index else [])
    result = result.reindex(order)
    result["trades"] = result["trades"].fillna(0).astype("int64")
    return result.fillna(0.0).rename_axis("session")
