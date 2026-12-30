"""Daily capture of Kraken PUBLIC market data (no keys, no account, GET only).

For each UTC day not yet captured (yesterday, plus up to 14 missed days before it), saves into
<root>/data/<YYYY-MM-DD>/: instruments and fee-schedule snapshots, and for each symbol the funding history,
1h trade and mark candles, and 1m trade candles for that day. Every response is hashed (see
kraken_perps.capture). A day is complete only when DONE.json exists; failed attempts are kept, never deleted.

With --mirror, each completed day is copied to the mirror folder (for example the USB), re-hashed there, and
marked MIRROR_VERIFIED.json. Nothing is ever overwritten.

Usage: python -I daily_capture.py --root <dir> [--mirror <dir>] [--today YYYY-MM-DD]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import traceback
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kraken_perps.capture import capture_candles, capture_endpoint, load_candles  # noqa: E402
from kraken_perps.public_client import PublicClient  # noqa: E402

SYMBOLS = ("PF_XBTUSD", "PF_ETHUSD")
MAX_BACKFILL_DAYS = 14


def _sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _epoch(d: date) -> int:
    return int(datetime(d.year, d.month, d.day, tzinfo=timezone.utc).timestamp())


def days_to_capture(root: Path, today: date) -> list[date]:
    out = []
    for k in range(MAX_BACKFILL_DAYS, 0, -1):
        d = today - timedelta(days=k)
        if not (root / "data" / d.isoformat() / "DONE.json").exists():
            out.append(d)
    return out


def capture_day(client: PublicClient, root: Path, d: date) -> Path:
    day_dir = root / "data" / d.isoformat()
    day_dir.mkdir(parents=True, exist_ok=True)
    s = _epoch(d)
    runs = [capture_endpoint(client, "/derivatives/api/v3/instruments", None, day_dir, "instruments"),
            capture_endpoint(client, "/derivatives/api/v3/feeschedules", None, day_dir, "feeschedules")]
    reports = {}
    for sym in SYMBOLS:
        runs.append(capture_endpoint(client, "/derivatives/api/v3/historical-funding-rates", {"symbol": sym},
                                     day_dir, f"funding_{sym}"))
        for tick, interval, end in (("trade", "1h", s + 23 * 3600), ("mark", "1h", s + 23 * 3600),
                                    ("trade", "1m", s + 86400 - 60)):
            run = capture_candles(client, sym, interval, s, end, day_dir, tick)
            _, rep = load_candles(run)          # re-hash and validate now, not later
            reports[f"{sym}:{tick}:{interval}"] = rep
            runs.append(run)
    done = {"day": d.isoformat(), "completed_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "requests": client.requests,
            "runs": {r.name: _sha(r / "manifest.json") for r in runs}, "candle_reports": reports}
    with open(day_dir / "DONE.json", "x") as fh:
        json.dump(done, fh, indent=1)
    return day_dir


def mirror_day(day_dir: Path, mirror_root: Path) -> str:
    dest = mirror_root / day_dir.name
    if (dest / "MIRROR_VERIFIED.json").exists():
        return "already mirrored"
    if dest.exists():
        raise RuntimeError(f"{dest} exists without MIRROR_VERIFIED.json; inspect it by hand (not overwritten)")
    shutil.copytree(day_dir, dest)
    files = sorted(p for p in day_dir.rglob("*") if p.is_file())
    bad = [str(p.relative_to(day_dir)) for p in files if _sha(p) != _sha(dest / p.relative_to(day_dir))]
    if bad:
        raise RuntimeError(f"mirror verification failed for {bad}")
    with open(dest / "MIRROR_VERIFIED.json", "x") as fh:
        json.dump({"files": len(files), "verified": len(files), "mismatched": 0,
                   "verified_utc": datetime.now(timezone.utc).isoformat(timespec="seconds")}, fh, indent=1)
    return f"mirrored and verified {len(files)} files"


def main(argv=None, client: PublicClient | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True, type=Path)
    ap.add_argument("--mirror", type=Path)
    ap.add_argument("--today", type=date.fromisoformat, default=None)
    a = ap.parse_args(argv)
    today = a.today or datetime.now(timezone.utc).date()
    (a.root / "logs").mkdir(parents=True, exist_ok=True)
    log = open(a.root / "logs" / "capture.log", "a", encoding="utf-8")

    def say(msg):
        line = f"{datetime.now(timezone.utc).isoformat(timespec='seconds')} {msg}"
        print(line, flush=True)
        log.write(line + "\n")
        log.flush()

    client = client or PublicClient()
    failures = 0
    todo = days_to_capture(a.root, today)
    say(f"start: today={today} days_to_capture={[d.isoformat() for d in todo]}")
    for d in todo:
        try:
            day_dir = capture_day(client, a.root, d)
            say(f"{d} captured")
        except Exception as e:  # keep going with other days; never delete partial output
            failures += 1
            say(f"{d} FAILED: {type(e).__name__}: {e}")
            log.write(traceback.format_exc())
            continue
    if a.mirror:
        if not a.mirror.parent.exists():
            say(f"mirror skipped: {a.mirror.parent} not available")
        else:
            a.mirror.mkdir(exist_ok=True)
            for day_dir in sorted((a.root / "data").glob("*/DONE.json")):
                try:
                    say(f"{day_dir.parent.name} mirror: {mirror_day(day_dir.parent, a.mirror)}")
                except Exception as e:
                    failures += 1
                    say(f"{day_dir.parent.name} mirror FAILED: {e}")
    say(f"end: failures={failures} requests={client.requests}")
    log.close()
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
