"""Candles and funding rates parsed from Kraken public responses. Nothing is filled, repaired or re-ordered:
inconsistent data raises, and gaps are reported."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

INTERVAL_MS = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "30m": 1_800_000, "1h": 3_600_000,
               "4h": 14_400_000, "12h": 43_200_000, "1d": 86_400_000, "1w": 604_800_000}


class DataError(ValueError):
    pass


@dataclass(frozen=True)
class Candle:
    time_ms: int      # candle OPEN time, UTC milliseconds
    open: float
    high: float
    low: float
    close: float
    volume: float


@dataclass(frozen=True)
class FundingRate:
    time_ms: int
    relative: float   # fraction of notional per funding period (hourly)
    absolute: float


def parse_candles(payload: dict) -> list[Candle]:
    if not isinstance(payload.get("candles"), list):
        raise DataError("payload has no 'candles' list")
    out = []
    for c in payload["candles"]:
        k = Candle(int(c["time"]), float(c["open"]), float(c["high"]), float(c["low"]), float(c["close"]),
                   float(c["volume"]))
        if not (k.low <= min(k.open, k.close) and k.high >= max(k.open, k.close) and k.low > 0 and k.volume >= 0):
            raise DataError(f"inconsistent candle at {k.time_ms}: {c}")
        out.append(k)
    return out


def _ts_ms(s: str) -> int:
    return int(datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp() * 1000)


def parse_funding(payload: dict) -> list[FundingRate]:
    if payload.get("result") != "success" or not isinstance(payload.get("rates"), list):
        raise DataError("not a successful historical-funding-rates payload")
    out = [FundingRate(_ts_ms(r["timestamp"]), float(r["relativeFundingRate"]), float(r["fundingRate"]))
           for r in payload["rates"]]
    for a, b in zip(out, out[1:]):
        if b.time_ms <= a.time_ms:
            raise DataError(f"funding timestamps not strictly increasing at {b.time_ms}")
    return out


def merge_candles(chunks: list[list[Candle]]) -> list[Candle]:
    """Merge chunks; identical duplicates (overlapping range ends) are dropped, conflicting ones raise."""
    by_t: dict[int, Candle] = {}
    for chunk in chunks:
        for c in chunk:
            if c.time_ms in by_t and by_t[c.time_ms] != c:
                raise DataError(f"conflicting candles for {c.time_ms}: {by_t[c.time_ms]} vs {c}")
            by_t[c.time_ms] = c
    return [by_t[t] for t in sorted(by_t)]


def find_gaps(candles: list[Candle], interval: str) -> list[tuple[int, int]]:
    """Return (last_present_ms, next_present_ms) for every missing stretch. Gaps are reported, never filled."""
    step = INTERVAL_MS[interval]
    gaps = []
    for a, b in zip(candles, candles[1:]):
        if b.time_ms <= a.time_ms:
            raise DataError(f"candles not strictly increasing at {b.time_ms}")
        if (b.time_ms - a.time_ms) % step:
            raise DataError(f"candle at {b.time_ms} is off the {interval} grid")
        if b.time_ms - a.time_ms > step:
            gaps.append((a.time_ms, b.time_ms))
    return gaps
