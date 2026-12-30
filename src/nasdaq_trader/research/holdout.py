"""Indicator warm-up for a pre-registered evaluation window (PREREGISTRATION.md amendment A3).

Strategies such as EMA_V5B need ~200 hourly bars before their 1H EMA200 exists. An evaluation window that
starts cold therefore cannot trade for its first ~9 sessions. ``warmup_frame`` prepends bars that precede the
window, taken from a separate (already in-sample) source, so indicators are seeded; ``evaluate_window`` and
``walk_forward`` keep only signals and trades inside [start, end), so the warm-up bars never produce results.
"""
from __future__ import annotations

import pandas as pd


def warmup_frame(warm_src: pd.DataFrame, eval_src: pd.DataFrame, start, end, warmup_days: float):
    """Bars of ``warm_src`` in [start - warmup_days, start) followed by bars of ``eval_src`` in [start, end).

    Raises ValueError when the columns differ, when no warm-up bars exist or when the window is empty,
    so that a cold start can never pass silently. Returns ``(frame, info)``; ``info`` describes the seam."""
    start, end = pd.Timestamp(start), pd.Timestamp(end)
    if list(warm_src.columns) != list(eval_src.columns):
        raise ValueError(f"columns differ: {list(warm_src.columns)} vs {list(eval_src.columns)}")
    warm = warm_src[(warm_src.index >= start - pd.Timedelta(days=warmup_days)) & (warm_src.index < start)]
    win = eval_src[(eval_src.index >= start) & (eval_src.index < end)]
    if warm.empty:
        raise ValueError(f"no warm-up bars in the {warmup_days} days before {start}")
    if win.empty:
        raise ValueError(f"evaluation window [{start}, {end}) has no bars")
    df = pd.concat([warm, win])
    if not df.index.is_monotonic_increasing or df.index.has_duplicates:
        raise ValueError("warm-up and window bars overlap or are out of order")
    info = {"warm_bars": len(warm), "eval_bars": len(win),
            "warm_first": warm.index[0], "warm_last": warm.index[-1],
            "eval_first": win.index[0], "eval_last": win.index[-1],
            "seam_gap_hours": (win.index[0] - warm.index[-1]).total_seconds() / 3600.0,
            "seam_gap_points": float(win["open"].iloc[0] - warm["close"].iloc[-1])}
    return df, info
