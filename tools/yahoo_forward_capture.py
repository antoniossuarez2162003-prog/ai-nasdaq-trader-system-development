"""Capture free exact-contract MNQ 1-minute bars from the Yahoo Finance chart API (MNQ_MASTER_AUDIT_20261228).

Purpose: preserve forward data (>= 2026-12-22, after the consumed inspection boundary) before Yahoo's
~30-day 1-minute window drops it.  No account, no key, no payment.  Yahoo data is for personal research
use and its 1-minute feed has a documented uncorroborated spike (2026-11-23), so everything captured here
is classified UNVERIFIED_MNQ: it is NOT exact-MNQ evidence for formal backtests.

Fail-closed pipeline (docs/phase_o/FORWARD_DATA_INTAKE.md):
  1. raw HTTP response bytes  -> data/forward_mnq/drop/      (exclusive create, never overwritten, SHA-256)
  2. normalise in memory: bar-open epoch + 60 s = bar-close UTC; all-null rows (no trade) dropped;
     prices written exactly as received (NO rounding, filling, repair, rolling or adjustment)
  3. normalised NinjaTrader-format file + manifest row -> admitted only via multicontract.load_contract_manifest
  4. admitted -> data/forward_mnq/raw/ ; rejected -> data/forward_mnq/quarantine/ with the reason
No strategy is run on the captured bars.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from nasdaq_trader.data.multicontract import NT_END_UTC, ContractManifestError, load_contract_manifest  # noqa: E402

URL = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}?interval=1m&period1={a}&period2={b}&includePrePost=true"
UA = "Mozilla/5.0 (research data capture)"
BASE = ROOT / "data" / "forward_mnq"


def fetch(sym: str, a: int, b: int) -> bytes:
    req = urllib.request.Request(URL.format(sym=sym, a=a, b=b), headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60) as r:
        return r.read()


def collect_bars(result: dict, sym: str, start: dt.datetime, end: dt.datetime, retrieved: dt.datetime,
                 rows: dict[int, tuple]) -> int:
    """Add completed bars from one Yahoo chart ``result`` to ``rows`` keyed by bar-CLOSE epoch seconds.

    Returns the number of still-forming bars excluded.  Raises on a symbol mismatch or on two chunks
    disagreeing about the same minute.  Values are never rounded, filled or repaired.
    """
    if result["meta"].get("symbol") != sym:
        raise SystemExit(f"symbol mismatch: asked {sym}, got {result['meta'].get('symbol')}")
    q = result["indicators"]["quote"][0]
    forming = 0
    for i, ts in enumerate(result.get("timestamp") or []):
        vals = tuple(q[k][i] for k in ("open", "high", "low", "close", "volume"))
        if all(v is None for v in vals[:4]):
            continue                      # no trade printed in that minute: leave the gap
        close_ts = ts + 60                # Yahoo stamps bar OPEN; project convention is bar CLOSE UTC
        if ts % 60 or close_ts > retrieved.timestamp():
            forming += 1                  # Yahoo's live, still-forming bar: not a completed 1-minute bar
            continue
        if start.timestamp() < close_ts <= end.timestamp():
            if close_ts in rows and rows[close_ts] != vals:
                raise SystemExit(f"conflicting duplicate bar at {close_ts} across chunks")
            rows[close_ts] = vals
    return forming


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--contract", default="MNQH27")
    ap.add_argument("--start", default="2026-12-22T00:00:00+00:00")
    ap.add_argument("--end", default=None, help="default: now (UTC), floored to the minute")
    a = ap.parse_args()
    for sub in ("drop", "raw", "quarantine", "manifests"):
        (BASE / sub).mkdir(parents=True, exist_ok=True)
    retrieved = dt.datetime.now(dt.timezone.utc).replace(microsecond=0)
    stamp = retrieved.strftime("%Y%m%dT%H%M%SZ")
    start = dt.datetime.fromisoformat(a.start)
    end = dt.datetime.fromisoformat(a.end) if a.end else retrieved.replace(second=0)
    sym = f"{a.contract}.CME"
    rows: dict[int, tuple] = {}
    raw_files = []
    forming = 0
    t = start
    while t < end:
        u = min(t + dt.timedelta(days=6), end)
        body = fetch(sym, int(t.timestamp()), int(u.timestamp()))
        p = BASE / "drop" / f"yahoo_{a.contract}_{t:%Y%m%dT%H%M}_{u:%Y%m%dT%H%M}_{stamp}.json"
        with open(p, "xb") as fh:          # exclusive: never overwrite an earlier capture
            fh.write(body)
        raw_files.append({"file": p.name, "sha256": hashlib.sha256(body).hexdigest(), "bytes": len(body),
                          "request_utc": [t.isoformat(), u.isoformat()]})
        res = json.loads(body)["chart"]
        if res.get("error") or not res.get("result"):
            raise SystemExit(f"Yahoo error for {sym}: {res.get('error')}")
        forming += collect_bars(res["result"][0], sym, start, end, retrieved, rows)
        t = u
        time.sleep(1.0)
    if not rows:
        raise SystemExit("no bars returned")
    keys = sorted(rows)
    first = dt.datetime.fromtimestamp(keys[0], dt.timezone.utc)
    last = dt.datetime.fromtimestamp(keys[-1], dt.timezone.utc)
    name = f"{a.contract}_YAHOO_1M_{first:%Y%m%dT%H%M}_TO_{last:%Y%m%dT%H%M}_{stamp}.txt"
    staging = BASE / "drop" / name
    nulls = 0
    with open(staging, "x", encoding="utf-8", newline="\n") as fh:
        for k in keys:
            o, h, l, c, v = rows[k]
            if None in (o, h, l, c):
                nulls += 1                    # partially-null bar: keep as-is so validation rejects it
            ts = dt.datetime.fromtimestamp(k, dt.timezone.utc)
            fh.write(f"{ts:%Y%m%d %H%M%S};{o!r};{h!r};{l!r};{c!r};{int(v) if v is not None else 0}\n")
    sha = hashlib.sha256(staging.read_bytes()).hexdigest()
    manifest = BASE / "manifests" / f"manifest_{a.contract}_{stamp}.csv"
    with open(manifest, "x", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["contract", "path", "kind", "data_type", "source", "license_basis", "timestamp_convention",
                    "interval", "retrieved_at_utc", "sha256", "notes"])
        w.writerow([a.contract, staging.relative_to(ROOT).as_posix(), "UNVERIFIED_MNQ", "LAST",
                    f"Yahoo Finance chart API {sym} (no account, no key)",
                    "Yahoo Finance personal-use terms; free; research only",
                    NT_END_UTC, "1m", retrieved.isoformat(), sha,
                    "converted from Yahoo bar-open epoch +60s; null bars omitted; prices unmodified; "
                    "uncorroborated source - not formal exact-MNQ evidence"])
    record = {"contract": a.contract, "symbol": sym, "retrieved_at_utc": retrieved.isoformat(),
              "request_window_utc": [start.isoformat(), end.isoformat()], "raw_responses": raw_files,
              "normalised_file": name, "normalised_sha256": sha, "bars": len(keys),
              "first_close_utc": first.isoformat(), "last_close_utc": last.isoformat(),
              "partially_null_bars": nulls, "excluded_forming_bars": forming, "manifest": manifest.name}
    try:
        ds = load_contract_manifest(manifest, ROOT)[0]
        dest = BASE / "raw" / name
        staging.replace(dest)
        record.update(status="ADMITTED_UNVERIFIED", path=dest.relative_to(ROOT).as_posix(),
                      validation=ds.validation.to_dict(), front_month=ds.front_month)
    except ContractManifestError as e:
        dest = BASE / "quarantine" / name
        staging.replace(dest)
        record.update(status="QUARANTINED", reason=str(e)[:2000], path=dest.relative_to(ROOT).as_posix())
    rec_path = BASE / "manifests" / f"capture_{a.contract}_{stamp}.json"
    rec_path.write_text(json.dumps(record, indent=1, default=str), encoding="utf-8")
    print(json.dumps({k: record[k] for k in ("status", "bars", "first_close_utc", "last_close_utc", "path")}))
    if record["status"] == "QUARANTINED":
        print("REASON:", record["reason"][:600])
    return 0


if __name__ == "__main__":
    sys.exit(main())
