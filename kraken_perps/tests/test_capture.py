import json
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse

import pytest

from kraken_perps.capture import CaptureError, capture_candles, capture_endpoint, load_candles, load_endpoint
from kraken_perps.market_data import DataError, find_gaps, merge_candles, parse_candles, parse_funding
from kraken_perps.public_client import PublicClient

H = 3_600_000


def cdl(t, o=100.0, h=101.0, low=99.0, c=100.5, v=1.0):
    return {"time": t, "open": str(o), "high": str(h), "low": str(low), "close": str(c), "volume": str(v)}


class RangeTransport:
    """Serves hourly candles for the requested inclusive [from, to] range, minus `missing` hours."""

    def __init__(self, missing=(), last_ms=None):
        self.missing, self.last_ms, self.calls = set(missing), last_ms, []

    def __call__(self, url, timeout):
        self.calls.append(url)
        q = parse_qs(urlparse(url).query)
        lo, hi = int(q["from"][0]) * 1000, int(q["to"][0]) * 1000
        ts = [t for t in range(lo, hi + 1, H) if t not in self.missing and (self.last_ms is None or t <= self.last_ms)]
        return 200, json.dumps({"candles": [cdl(t) for t in ts], "more_candles": False}).encode()


def client(transport, now):
    return PublicClient(transport=transport, min_interval_s=0, utcnow=lambda: now)


T0 = 1_767_225_600  # 2026-01-01T00:00Z


def test_capture_chunks_dedupes_boundary_and_reports_gaps(tmp_path):
    tr = RangeTransport(missing={(T0 + 3600 * 10) * 1000})
    end = T0 + 3600 * 4500
    run = capture_candles(client(tr, datetime(2027, 1, 1, tzinfo=timezone.utc)), "PF_XBTUSD", "1h", T0, end, tmp_path)
    assert len(tr.calls) == 3                                   # 1999 hours per request
    candles, rep = load_candles(run)
    assert rep["candles"] == 4500 and rep["gaps"] == 1 and rep["missing_bars"] == 1
    assert candles[0].time_ms == T0 * 1000 and candles[-1].time_ms == end * 1000


def test_forming_candle_excluded(tmp_path):
    now = datetime.fromtimestamp(T0 + 3600 * 5 + 1800, timezone.utc)   # 05:30, the 05:00 bar is still forming
    tr = RangeTransport(last_ms=(T0 + 3600 * 5) * 1000)
    run = capture_candles(client(tr, now), "PF_XBTUSD", "1h", T0, T0 + 3600 * 5, tmp_path)
    candles, rep = load_candles(run)
    assert rep["forming_excluded"] == 1 and candles[-1].time_ms == (T0 + 3600 * 4) * 1000


def test_tampered_capture_rejected(tmp_path):
    run = capture_candles(client(RangeTransport(), datetime(2027, 1, 1, tzinfo=timezone.utc)), "PF_XBTUSD", "1h",
                          T0, T0 + 3600 * 3, tmp_path)
    p = run / "part_0000.json"
    p.write_bytes(p.read_bytes().replace(b'"100.5"', b'"100.6"'))
    with pytest.raises(CaptureError, match="SHA-256"):
        load_candles(run)


def test_capture_never_overwrites(tmp_path, monkeypatch):
    import kraken_perps.capture as cap
    monkeypatch.setattr(cap, "_new_run_dir", lambda out, name: (tmp_path / "fixed").mkdir() or tmp_path / "fixed")
    c = client(RangeTransport(), datetime(2027, 1, 1, tzinfo=timezone.utc))
    capture_candles(c, "PF_XBTUSD", "1h", T0, T0 + 3600, tmp_path)
    with pytest.raises(FileExistsError):
        capture_candles(c, "PF_XBTUSD", "1h", T0, T0 + 3600, tmp_path)


def test_endpoint_capture_roundtrip(tmp_path):
    body = json.dumps({"result": "success", "instruments": []}).encode()
    c = PublicClient(transport=lambda u, t: (200, body), min_interval_s=0)
    run = capture_endpoint(c, "/derivatives/api/v3/instruments", None, tmp_path, "instruments")
    assert load_endpoint(run) == {"result": "success", "instruments": []}


def test_inconsistent_and_conflicting_candles_raise():
    with pytest.raises(DataError):
        parse_candles({"candles": [cdl(0, o=100, h=99)]})
    a = parse_candles({"candles": [cdl(0)]})
    b = parse_candles({"candles": [cdl(0, c=100.7)]})
    with pytest.raises(DataError, match="conflicting"):
        merge_candles([a, b])


def test_gaps_reported_not_filled():
    cs = parse_candles({"candles": [cdl(0), cdl(H), cdl(4 * H)]})
    assert find_gaps(cs, "1h") == [(H, 4 * H)] and len(cs) == 3
    with pytest.raises(DataError, match="grid"):
        find_gaps(parse_candles({"candles": [cdl(0), cdl(H + 5)]}), "1h")


def test_funding_parse_and_order():
    p = {"result": "success", "rates": [{"timestamp": "2026-01-01T00:00:00Z", "fundingRate": 0.5,
                                          "relativeFundingRate": 1e-5},
                                         {"timestamp": "2026-01-01T01:00:00Z", "fundingRate": -0.5,
                                          "relativeFundingRate": -1e-5}]}
    f = parse_funding(p)
    assert f[1].time_ms - f[0].time_ms == H and f[0].relative == 1e-5
    p["rates"].reverse()
    with pytest.raises(DataError):
        parse_funding(p)


def test_same_second_captures_get_distinct_folders(tmp_path):
    body = json.dumps({"result": "success", "instruments": []}).encode()
    c = PublicClient(transport=lambda u, t: (200, body), min_interval_s=0)
    runs = [capture_endpoint(c, "/derivatives/api/v3/instruments", None, tmp_path, "instruments") for _ in range(3)]
    assert len({r.name for r in runs}) == 3 and all(load_endpoint(r) for r in runs)
