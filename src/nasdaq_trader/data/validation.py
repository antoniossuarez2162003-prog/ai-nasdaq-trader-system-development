"""Read-only OHLCV data validation. Produces a report; never mutates data."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ..contracts import ContractSpec
from .sessions import classify_gaps, is_market_open_minute


@dataclass
class ValidationReport:
    rows: int
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    stats: dict = field(default_factory=dict)
    gaps_by_category: dict = field(default_factory=dict)
    gap_details: list[dict] = field(default_factory=list)
    outliers: list[dict] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict:
        return {"rows": self.rows, "passed": self.passed, "errors": self.errors, "warnings": self.warnings,
                "stats": self.stats, "gaps_by_category": self.gaps_by_category,
                "gap_details": self.gap_details[:200], "outliers": self.outliers[:200]}


def validate(df: pd.DataFrame, spec: ContractSpec | None = None, outlier_k: float = 12.0,
             outlier_window: int = 240, require_tick_grid: bool = True) -> ValidationReport:
    rep = ValidationReport(rows=len(df))
    if df.empty:
        rep.errors.append("empty dataset")
        return rep
    idx = df.index
    if not isinstance(idx, pd.DatetimeIndex) or idx.tz is None:
        rep.errors.append("index must be a timezone-aware DatetimeIndex")
        return rep
    for c in ("open", "high", "low", "close", "volume"):
        if c not in df.columns:
            rep.errors.append(f"missing column {c}")
    if rep.errors:
        return rep
    o, h, l, c, v = (df[k].to_numpy(dtype=float) for k in ("open", "high", "low", "close", "volume"))

    dup = idx.duplicated()
    if dup.any():
        rep.errors.append(f"{int(dup.sum())} duplicate timestamps (first: {idx[dup][0]})")
    if not idx.is_monotonic_increasing:
        bad = int((idx[1:] < idx[:-1]).sum())
        rep.errors.append(f"timestamps not sorted ascending ({bad} backward steps)")
    unaligned = (idx.second != 0) | (idx.microsecond != 0) | (idx.nanosecond != 0)
    if unaligned.any():
        rep.errors.append(f"{int(unaligned.sum())} timestamps not minute-aligned")
    finite = np.isfinite(np.c_[o, h, l, c, v]).all(axis=1)
    if not finite.all():
        rep.errors.append(f"{int((~finite).sum())} rows with non-finite values")
    if (np.c_[o, h, l, c] <= 0).any():
        rep.errors.append("non-positive prices present")
    bad_ohlc = (h < np.maximum.reduce([o, c, l])) | (l > np.minimum.reduce([o, c, h]))
    if bad_ohlc.any():
        rep.errors.append(f"{int(bad_ohlc.sum())} rows violate high/low bounds (first: {idx[bad_ohlc][0]})")
    if (v < 0).any():
        rep.errors.append(f"{int((v < 0).sum())} rows with negative volume")
    zero_vol = int((v == 0).sum())
    if zero_vol:
        rep.warnings.append(f"{zero_vol} rows with zero volume")
    if spec is not None:
        prices = np.c_[o, h, l, c].ravel()
        off = ~np.isclose(np.round(prices / spec.tick_size) * spec.tick_size, prices, rtol=0.0, atol=1e-9)
        if off.any():
            msg = f"{int(off.sum())} prices off the {spec.tick_size} tick grid"
            (rep.errors if require_tick_grid else rep.warnings).append(msg)

    # Bars printed while the exchange is closed (outside Globex hours)
    open_et = (idx - pd.Timedelta(minutes=1)).tz_convert("America/New_York")
    closed_mask = np.array([not is_market_open_minute(t) for t in open_et])
    if closed_mask.any():
        rep.warnings.append(f"{int(closed_mask.sum())} bars timestamped while Globex is normally closed "
                            f"(first: {idx[closed_mask][0]})")
        rep.stats["bars_outside_session"] = [str(t) for t in idx[closed_mask][:50]]

    # Gap classification (session-aware)
    if idx.is_monotonic_increasing and not dup.any():
        gaps = classify_gaps(idx)
        cats: dict[str, int] = {}
        for g in gaps:
            cats[g.category] = cats.get(g.category, 0) + 1
            if g.category not in ("MAINTENANCE", "WEEKEND"):
                rep.gap_details.append({"prev_close": str(g.prev_close), "next_close": str(g.next_close),
                                        "gap_minutes": g.gap_minutes, "missing_open_minutes": g.missing_open_minutes,
                                        "category": g.category})
        rep.gaps_by_category = cats
        for cat in ("MISSING_BARS", "NON_STANDARD_CLOSURE"):
            if cats.get(cat):
                rep.warnings.append(f"{cats[cat]} gaps classified {cat} (not filled; see gap_details)")

    # Outliers: bar range vs trailing median range (causal window, excludes current bar)
    rng = pd.Series(h - l, index=idx)
    med = rng.shift(1).rolling(outlier_window, min_periods=30).median()
    ratio = rng / med.replace(0, np.nan)
    ret = pd.Series(c, index=idx).pct_change().abs()
    rmed = ret.shift(1).rolling(outlier_window, min_periods=30).median()
    jump = ret / rmed.replace(0, np.nan)
    flag = (ratio > outlier_k) | (jump > outlier_k * 3)
    for t in idx[flag.fillna(False).to_numpy()]:
        rep.outliers.append({"timestamp": str(t), "range": float(rng[t]), "range_vs_median": float(ratio[t]),
                             "abs_return_vs_median": float(jump[t]) if np.isfinite(jump[t]) else None})
    if rep.outliers:
        rep.warnings.append(f"{len(rep.outliers)} candidate outlier bars (flagged, not removed; corroborate "
                            "against an independent source before excluding)")
    rep.stats.update({
        "first_close_utc": str(idx[0]), "last_close_utc": str(idx[-1]),
        "max_bar_range_points": float(np.max(h - l)), "median_bar_range_points": float(np.median(h - l)),
        "mean_volume": float(np.mean(v)),
    })
    return rep
