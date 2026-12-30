import importlib.util
import json
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from kraken_perps.public_client import PublicClient

spec = importlib.util.spec_from_file_location("daily_capture", Path(__file__).resolve().parents[1] / "tools" / "daily_capture.py")
dc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(dc)


class Fake:
    def __init__(self, fail_path=None):
        self.calls, self.fail_path = [], fail_path

    def __call__(self, url, timeout):
        self.calls.append(url)
        u = urlparse(url)
        if self.fail_path and self.fail_path in u.path:
            return 500, b"boom"
        if u.path.endswith("/instruments"):
            return 200, b'{"result":"success","instruments":[]}'
        if u.path.endswith("/feeschedules"):
            return 200, b'{"result":"success","feeSchedules":[]}'
        if "funding" in u.path:
            return 200, b'{"result":"success","rates":[]}'
        q = parse_qs(u.query)
        step = 60_000 if u.path.endswith("/1m") else 3_600_000
        lo, hi = int(q["from"][0]) * 1000, int(q["to"][0]) * 1000
        cs = [{"time": t, "open": "1", "high": "2", "low": "1", "close": "1.5", "volume": "1"} for t in range(lo, hi + 1, step)]
        return 200, json.dumps({"candles": cs, "more_candles": False}).encode()


def client(fake):
    return PublicClient(transport=fake, min_interval_s=0, utcnow=lambda: datetime(2027, 1, 20, tzinfo=timezone.utc))


def test_captures_missing_days_then_skips_completed(tmp_path):
    root = tmp_path / "root"
    assert dc.main(["--root", str(root), "--today", "2027-01-10"], client=client(Fake())) == 0
    days = sorted(p.parent.name for p in (root / "data").glob("*/DONE.json"))
    assert len(days) == 14 and days[0] == "2026-12-27" and days[-1] == "2027-01-09"
    done = json.loads((root / "data" / "2027-01-09" / "DONE.json").read_text())
    assert done["candle_reports"]["PF_XBTUSD:trade:1m"]["candles"] == 1440
    assert done["candle_reports"]["PF_ETHUSD:mark:1h"]["candles"] == 24
    f2 = Fake()
    assert dc.main(["--root", str(root), "--today", "2027-01-11"], client=client(f2)) == 0
    assert len(f2.calls) == 2 + 2 * 3 + 2   # only 2027-01-10: specs, fees, funding x2, 3 candle sets x2 (1m = 1 call)


def test_failure_is_reported_and_retried_next_run(tmp_path):
    root = tmp_path / "root"
    assert dc.main(["--root", str(root), "--today", "2027-01-02"], client=client(Fake(fail_path="feeschedules"))) == 1
    assert not list((root / "data").glob("*/DONE.json"))
    assert "FAILED" in (root / "logs" / "capture.log").read_text()
    assert dc.main(["--root", str(root), "--today", "2027-01-02"], client=client(Fake())) == 0
    assert len(list((root / "data").glob("*/DONE.json"))) == 14


def test_mirror_verifies_and_never_overwrites(tmp_path):
    root, usb = tmp_path / "root", tmp_path / "usb" / "KRAKEN"
    (tmp_path / "usb").mkdir()
    assert dc.main(["--root", str(root), "--mirror", str(usb), "--today", "2027-01-02"], client=client(Fake())) == 0
    v = json.loads((usb / "2027-01-01" / "MIRROR_VERIFIED.json").read_text())
    assert v["mismatched"] == 0 and v["files"] == v["verified"] > 10
    day = root / "data" / "2027-01-01"
    assert dc.mirror_day(day, usb) == "already mirrored"
    (usb / "2027-01-01" / "MIRROR_VERIFIED.json").unlink()
    with pytest.raises(RuntimeError, match="not overwritten"):
        dc.mirror_day(day, usb)


def test_mirror_skipped_when_drive_absent(tmp_path):
    root = tmp_path / "root"
    rc = dc.main(["--root", str(root), "--mirror", str(tmp_path / "nodrive" / "K"), "--today", "2027-01-02"],
                 client=client(Fake()))
    assert rc == 0 and "mirror skipped" in (root / "logs" / "capture.log").read_text()


def test_days_to_capture_bounded(tmp_path):
    assert len(dc.days_to_capture(tmp_path, date(2027, 1, 1))) == dc.MAX_BACKFILL_DAYS
