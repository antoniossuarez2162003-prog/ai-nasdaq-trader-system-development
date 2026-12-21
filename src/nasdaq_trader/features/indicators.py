"""Causal technical indicators (each value at t uses data <= t only)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from ..data.sessions import trading_date


def ema(series: pd.Series, period: int) -> pd.Series:
    """Same definition as the original project (span, adjust=False, min_periods=period)."""
    return series.ewm(span=period, adjust=False, min_periods=period).mean()


def true_range(df: pd.DataFrame) -> pd.Series:
    pc = df["close"].shift(1)
    return pd.concat([df["high"] - df["low"], (df["high"] - pc).abs(), (df["low"] - pc).abs()], axis=1).max(axis=1)


def atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """Wilder ATR, identical to the original project's calculate_atr."""
    return true_range(df).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    out = 100 - 100 / (1 + up / dn.where(dn > 0))
    out = out.where(dn > 0, np.where(up > 0, 100.0, 50.0))
    return out.where(up.notna() & dn.notna())


def session_vwap(df: pd.DataFrame) -> pd.DataFrame:
    """VWAP anchored at each CME trading-day open, with volume-weighted std bands."""
    tp = (df["high"] + df["low"] + df["close"]) / 3.0
    v = df["volume"].clip(lower=0)
    key = pd.Series(trading_date(df.index), index=df.index)
    cv = v.groupby(key).cumsum()
    cpv = (tp * v).groupby(key).cumsum()
    cp2v = (tp * tp * v).groupby(key).cumsum()
    vwap = cpv / cv.replace(0, np.nan)
    var = (cp2v / cv.replace(0, np.nan) - vwap ** 2).clip(lower=0)
    return pd.DataFrame({"vwap": vwap, "vwap_std": np.sqrt(var)}, index=df.index)


def efficiency_ratio(close: pd.Series, n: int = 20) -> pd.Series:
    change = (close - close.shift(n)).abs()
    vol = close.diff().abs().rolling(n).sum()
    return change / vol.replace(0, np.nan)


def choppiness(df: pd.DataFrame, n: int = 14) -> pd.Series:
    tr_sum = true_range(df).rolling(n).sum()
    rng = df["high"].rolling(n).max() - df["low"].rolling(n).min()
    return 100 * np.log10(tr_sum / rng.replace(0, np.nan)) / np.log10(n)


def adx(df: pd.DataFrame, n: int = 14) -> pd.Series:
    up = df["high"].diff()
    dn = -df["low"].diff()
    plus_dm = pd.Series(np.where((up > dn) & (up > 0), up, 0.0), index=df.index)
    minus_dm = pd.Series(np.where((dn > up) & (dn > 0), dn, 0.0), index=df.index)
    a = atr(df, n)
    pdi = 100 * plus_dm.ewm(alpha=1 / n, adjust=False, min_periods=n).mean() / a
    mdi = 100 * minus_dm.ewm(alpha=1 / n, adjust=False, min_periods=n).mean() / a
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return dx.ewm(alpha=1 / n, adjust=False, min_periods=n).mean()


def rolling_percentile(series: pd.Series, window: int, min_periods: int | None = None) -> pd.Series:
    """Percentile rank (0-1) of each value within its trailing window (inclusive)."""
    mp = min_periods or max(10, window // 10)
    return series.rolling(window, min_periods=mp).rank(pct=True)
