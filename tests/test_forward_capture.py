"""Offline tests for tools/yahoo_forward_capture.collect_bars and the audit's data-reading helpers (no network)."""
import datetime as dt
import importlib.util
from pathlib import Path

import pytest

TOOLS = Path(__file__).resolve().parents[1] / "tools"


def _load(name):
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


cap = _load("yahoo_forward_capture")
UTC = dt.timezone.utc
T0 = int(dt.datetime(2026, 12, 22, 14, 30, tzinfo=UTC).timestamp())


def _result(stamps, closes, sym="MNQH27.CME"):
    n = len(stamps)
    return {"meta": {"symbol": sym}, "timestamp": stamps,
            "indicators": {"quote": [{"open": closes, "high": [None if c is None else c + 1 for c in closes],
                                      "low": [None if c is None else c - 1 for c in closes], "close": closes,
                                      "volume": [10] * n}]}}


def _window():
    return (dt.datetime(2026, 12, 22, tzinfo=UTC), dt.datetime(2026, 12, 23, tzinfo=UTC),
            dt.datetime.fromtimestamp(T0 + 600, UTC))


def test_open_stamps_become_close_stamps_and_null_minutes_stay_gaps():
    start, end, retrieved = _window()
    rows = {}
    n = cap.collect_bars(_result([T0, T0 + 60, T0 + 120], [100.0, None, 100.25]), "MNQH27.CME", start, end, retrieved, rows)
    assert n == 0
    assert sorted(rows) == [T0 + 60, T0 + 180]            # +60 s; the all-null minute is NOT filled
    assert rows[T0 + 60][3] == 100.0


def test_forming_bar_is_excluded_not_rounded():
    start, end, _ = _window()
    retrieved = dt.datetime.fromtimestamp(T0 + 143, UTC)  # live bar opened at T0+120, still forming
    rows = {}
    n = cap.collect_bars(_result([T0, T0 + 60, T0 + 120, T0 + 143], [1.0, 2.0, 3.0, 3.25]), "MNQH27.CME",
                         start, end, retrieved, rows)
    assert n == 2 and sorted(rows) == [T0 + 60, T0 + 120]   # unaligned live point and unfinished bar dropped


def test_symbol_mismatch_and_conflicting_chunks_fail_closed():
    start, end, retrieved = _window()
    with pytest.raises(SystemExit, match="symbol mismatch"):
        cap.collect_bars(_result([T0], [1.0], sym="MNQ=F"), "MNQH27.CME", start, end, retrieved, {})
    rows = {}
    cap.collect_bars(_result([T0], [1.0]), "MNQH27.CME", start, end, retrieved, rows)
    with pytest.raises(SystemExit, match="conflicting duplicate"):
        cap.collect_bars(_result([T0], [2.0]), "MNQH27.CME", start, end, retrieved, rows)
