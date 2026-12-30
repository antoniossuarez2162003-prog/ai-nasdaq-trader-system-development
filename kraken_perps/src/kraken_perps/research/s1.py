"""Study S1: the four pre-registered daily rules (see docs/studies/S1_PREREGISTRATION_20261230.md).

Nothing in this module may be changed after results are seen without recording a deviation.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone

from ..contracts import ContractSpec
from ..market_data import Candle, FundingRate

HOUR_MS = 3_600_000
DAY_MS = 86_400_000


def _ms(s: str) -> int:
    return int(datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp() * 1000)


SYMBOLS = ("PF_XBTUSD", "PF_ETHUSD")
RULES = ("H1_TSMOM", "H2_REVERSAL", "H3_CARRY", "H4_DONCHIAN")
WARMUP_START = _ms("2025-12-01")
PERIODS = {  # [start, end) in ms; end is the 00:00 UTC after the last day
    "DISCOVERY": (_ms("2026-01-01"), _ms("2026-08-01")),
    "CONFIRMATION": (_ms("2026-08-01"), _ms("2026-12-01")),
}
FORBIDDEN_FROM = _ms("2026-12-01")  # excluded month and the locked forward holdout
CARRY_THRESHOLD = 1e-5
TSMOM_H, REVERSAL_H, DONCHIAN_BARS, CARRY_N = 168, 24, 480, 24


class StudyGuardError(RuntimeError):
    pass


def guard_period(name: str) -> tuple[int, int]:
    if name not in PERIODS:
        raise StudyGuardError(f"unknown S1 period {name!r}")
    a, b = PERIODS[name]
    if b > FORBIDDEN_FROM:
        raise StudyGuardError("S1 may not use data from 2026-12-01 onward")
    return a, b


def slice_for(candles: list[Candle], name: str) -> list[Candle]:
    """Candles from the warm-up start to the end of the period. Refuses to pass on anything later."""
    a, b = guard_period(name)
    out = [c for c in candles if WARMUP_START <= c.time_ms < b]
    if any(c.time_ms >= FORBIDDEN_FROM for c in out):
        raise StudyGuardError("forbidden data in slice")
    return out


def _back(history, hours: int):
    """Candle exactly ``hours`` before the last one, or None if a gap makes it unavailable."""
    last = history[-1]
    if len(history) <= hours:
        return None
    c = history[-1 - hours]
    return c if last.time_ms - c.time_ms == hours * HOUR_MS else None


def signal(rule: str, history, funding: list[FundingRate], prev_dir: int) -> int | None:
    """Direction from data up to the last bar's close; None = no decision possible (data gap)."""
    last = history[-1]
    if rule == "H1_TSMOM":
        b = _back(history, TSMOM_H)
        return None if b is None else (1 if last.close > b.close else -1 if last.close < b.close else 0)
    if rule == "H2_REVERSAL":
        b = _back(history, REVERSAL_H)
        return None if b is None else (-1 if last.close > b.close else 1 if last.close < b.close else 0)
    if rule == "H3_CARRY":
        now = last.time_ms + HOUR_MS
        known = [f.relative for f in funding if f.time_ms <= now][-CARRY_N:]
        if len(known) < CARRY_N:
            return None
        m = sum(known) / CARRY_N
        return -1 if m > CARRY_THRESHOLD else 1 if m < -CARRY_THRESHOLD else 0
    if rule == "H4_DONCHIAN":
        if _back(history, DONCHIAN_BARS) is None:
            return None
        window = history[-1 - DONCHIAN_BARS:-1]
        if last.close > max(c.high for c in window):
            return 1
        if last.close < min(c.low for c in window):
            return -1
        return prev_dir
    raise ValueError(rule)


def make_strategy(rule: str, spec: ContractSpec, funding: list[FundingRate], trade_from_ms: int, stats: dict,
                  direction_fn=None):
    """Daily decision at 00:00 UTC; direction change -> new ~1x position; otherwise hold.
    ``direction_fn(history, prev_dir)`` overrides the rule (used for the random-direction benchmark)."""
    state = {"dir": 0}
    stats.setdefault("gap_skips", 0)
    stats.setdefault("direction_changes", 0)

    def strat(history, position, equity):
        last = history[-1]
        close_t = last.time_ms + HOUR_MS
        if close_t % DAY_MS or close_t < trade_from_ms:
            return None
        d = direction_fn(history, state["dir"]) if direction_fn else signal(rule, history, funding, state["dir"])
        if d is None:
            stats["gap_skips"] += 1
            return None
        if d == state["dir"]:
            return None
        state["dir"] = d
        stats["direction_changes"] += 1
        return 0.0 if d == 0 else d * spec.round_qty(equity / (last.close * spec.contract_size))

    return strat


def closing_cost(qty: float, last_close: float, spec: ContractSpec, taker: float) -> float:
    """Negative adjustment to value an open position as if closed at the last close."""
    if not qty:
        return 0.0
    px = last_close - math.copysign(spec.tick_size, qty)
    return -(abs(qty) * spec.contract_size * (abs(last_close - px) + px * taker))
