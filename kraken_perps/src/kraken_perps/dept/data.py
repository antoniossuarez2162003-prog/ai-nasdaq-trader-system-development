"""Load verified datasets from capture folders (a one-off capture folder or the daily-capture ``data`` tree).

Every run is re-hashed against its manifest (``capture.read_manifest``). Candles from several runs are merged with
``merge_candles`` (identical duplicates dropped, conflicting duplicates raise). Funding records are merged the same
way. Nothing is filled or interpolated; gaps are reported.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from pathlib import Path

from ..capture import load_candles, load_endpoint
from ..contracts import ContractSpec, spec_from_instruments
from ..fees import PRO_SCHEDULE, FeeSchedule, fee_schedule_from_payload
from ..market_data import Candle, DataError, FundingRate, find_gaps, merge_candles, parse_funding


@dataclass
class Dataset:
    symbol: str
    interval: str
    candles: list[Candle]
    funding: list[FundingRate]
    spec: ContractSpec
    fees: FeeSchedule
    mark: list[Candle] = field(default_factory=list)
    runs: list[str] = field(default_factory=list)
    fingerprint: str = ""
    reports: list[dict] = field(default_factory=list)
    gaps: list[tuple[int, int]] = field(default_factory=list)


def _runs(root: Path, prefix: str) -> list[Path]:
    return sorted(p.parent for p in Path(root).rglob("manifest.json")
                  if p.parent.name.startswith(prefix + "_") and p.parent.name[len(prefix) + 1:][:1].isdigit())


def merge_funding(chunks: list[list[FundingRate]]) -> list[FundingRate]:
    by_t: dict[int, FundingRate] = {}
    for chunk in chunks:
        for f in chunk:
            old = by_t.get(f.time_ms)
            if old is not None and old != f:
                raise DataError(f"conflicting funding records at {f.time_ms}: {old} vs {f}")
            by_t[f.time_ms] = f
    return [by_t[t] for t in sorted(by_t)]


def _fingerprint(runs: list[Path], root: Path) -> str:
    h = hashlib.sha256()
    for r in runs:
        h.update(str(r.relative_to(root)).replace("\\", "/").encode())
        h.update(hashlib.sha256((r / "manifest.json").read_bytes()).digest())
    return h.hexdigest()


def load_dataset(root: Path, symbol: str, interval: str = "1h", fee_schedule: str = PRO_SCHEDULE,
                 with_mark: bool = True) -> Dataset:
    root = Path(root)
    trade_runs = _runs(root, f"{symbol}_trade_{interval}")
    if not trade_runs:
        raise DataError(f"no {symbol} trade {interval} captures under {root}")
    chunks, reports = [], []
    for r in trade_runs:
        cs, rep = load_candles(r)
        chunks.append(cs)
        reports.append({"run": r.name, **rep})
    candles = merge_candles(chunks)
    mark_runs = _runs(root, f"{symbol}_mark_{interval}") if with_mark else []
    mark = merge_candles([load_candles(r)[0] for r in mark_runs]) if mark_runs else []
    fund_runs = _runs(root, f"funding_{symbol}")
    if not fund_runs:
        raise DataError(f"no funding captures for {symbol} under {root}")
    funding = merge_funding([parse_funding(load_endpoint(r)) for r in fund_runs])
    inst_runs, fee_runs = _runs(root, "instruments"), _runs(root, "feeschedules")
    if not inst_runs or not fee_runs:
        raise DataError("instruments and feeschedules captures are required")
    latest_inst = max(inst_runs, key=lambda p: p.name)
    latest_fee = max(fee_runs, key=lambda p: p.name)
    spec = spec_from_instruments(load_endpoint(latest_inst), symbol)
    fees = fee_schedule_from_payload(load_endpoint(latest_fee), fee_schedule)
    runs = trade_runs + mark_runs + fund_runs + [latest_inst, latest_fee]
    return Dataset(symbol, interval, candles, funding, spec, fees, mark,
                   [str(r.relative_to(root)).replace("\\", "/") for r in runs], _fingerprint(runs, root), reports,
                   find_gaps(candles, interval))
