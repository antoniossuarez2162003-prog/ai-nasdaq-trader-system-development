"""Capture public data into new, never-overwritten run folders.

Each response is saved byte-for-byte with its URL, retrieval time and SHA-256 in ``manifest.json``. Loading
re-hashes every file, so edited or corrupted captures are rejected. Still-forming candles (whose interval had not
ended when they were retrieved) are excluded at load time, never patched.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from .market_data import INTERVAL_MS, Candle, DataError, find_gaps, merge_candles, parse_candles
from .public_client import PublicClient

MAX_CANDLES_PER_REQUEST = 2000


class CaptureError(RuntimeError):
    pass


def _new_run_dir(out_dir: Path, name: str) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    for k in range(1, 1000):
        run = Path(out_dir) / (f"{name}_{stamp}" if k == 1 else f"{name}_{stamp}_{k}")
        try:
            run.mkdir(exist_ok=False)  # never reuses an existing folder
            return run
        except FileExistsError:
            continue
    raise CaptureError(f"could not create a new run folder for {name} in {out_dir}")


def _write_new(path: Path, data: bytes) -> None:
    with open(path, "xb") as fh:  # exclusive: never overwrites
        fh.write(data)


def _record(run: Path, idx: int, resp, extra: dict) -> dict:
    fname = f"part_{idx:04d}.json"
    _write_new(run / fname, resp.body)
    return {"file": fname, "url": resp.url, "status": resp.status, "bytes": len(resp.body), "sha256": resp.sha256,
            "retrieved_utc": resp.retrieved_utc, **extra}


def _finish(run: Path, meta: dict, parts: list[dict]) -> dict:
    manifest = {"meta": meta, "parts": parts}
    _write_new(run / "manifest.json", json.dumps(manifest, indent=1).encode())
    return manifest


def capture_endpoint(client: PublicClient, path: str, params: dict | None, out_dir: Path, name: str) -> Path:
    run = _new_run_dir(out_dir, name)
    resp = client.get(path, params)
    _finish(run, {"kind": "endpoint", "path": path, "params": params or {}}, [_record(run, 0, resp, {})])
    return run


def capture_candles(client: PublicClient, symbol: str, interval: str, start_s: int, end_s: int, out_dir: Path,
                    tick_type: str = "trade") -> Path:
    if interval not in INTERVAL_MS:
        raise CaptureError(f"unsupported interval {interval!r}")
    if end_s <= start_s:
        raise CaptureError("end must be after start")
    step_s = INTERVAL_MS[interval] // 1000
    run = _new_run_dir(out_dir, f"{symbol}_{tick_type}_{interval}")
    parts, cur, idx = [], int(start_s), 0
    path = f"/api/charts/v1/{tick_type}/{symbol}/{interval}"
    while cur < end_s:
        to = min(int(end_s), cur + step_s * (MAX_CANDLES_PER_REQUEST - 1))
        resp = client.get(path, {"from": cur, "to": to})
        parts.append(_record(run, idx, resp, {"from_s": cur, "to_s": to}))
        idx, cur = idx + 1, to  # 'to' is inclusive; the shared boundary candle is de-duplicated on load
    _finish(run, {"kind": "candles", "symbol": symbol, "tick_type": tick_type, "interval": interval,
                  "start_s": int(start_s), "end_s": int(end_s)}, parts)
    return run


def read_manifest(run: Path) -> dict:
    run = Path(run)
    manifest = json.loads((run / "manifest.json").read_bytes())
    for p in manifest["parts"]:
        data = (run / p["file"]).read_bytes()
        if hashlib.sha256(data).hexdigest() != p["sha256"] or len(data) != p["bytes"]:
            raise CaptureError(f"{run / p['file']}: SHA-256 or size does not match the manifest")
    return manifest


def load_endpoint(run: Path) -> dict:
    run = Path(run)
    m = read_manifest(run)
    if m["meta"]["kind"] != "endpoint":
        raise CaptureError("not an endpoint capture")
    return json.loads((run / m["parts"][0]["file"]).read_bytes())


def load_candles(run: Path) -> tuple[list[Candle], dict]:
    """Return verified candles and a report (counts, forming bars excluded, gaps)."""
    run = Path(run)
    m = read_manifest(run)
    meta = m["meta"]
    if meta["kind"] != "candles":
        raise CaptureError("not a candle capture")
    step = INTERVAL_MS[meta["interval"]]
    chunks, forming = [], 0
    for p in m["parts"]:
        retrieved_ms = int(datetime.fromisoformat(p["retrieved_utc"].replace("Z", "+00:00")).timestamp() * 1000)
        cs = parse_candles(json.loads((run / p["file"]).read_bytes()))
        keep = [c for c in cs if c.time_ms + step <= retrieved_ms]
        forming += len(cs) - len(keep)
        chunks.append(keep)
    candles = merge_candles(chunks)
    lo, hi = meta["start_s"] * 1000, meta["end_s"] * 1000
    outside = [c for c in candles if not lo <= c.time_ms <= hi]
    if outside:
        raise DataError(f"{len(outside)} candles outside the requested range")
    gaps = find_gaps(candles, meta["interval"])
    report = {"symbol": meta["symbol"], "interval": meta["interval"], "tick_type": meta["tick_type"],
              "candles": len(candles), "forming_excluded": forming, "gaps": len(gaps),
              "missing_bars": sum((b - a) // step - 1 for a, b in gaps),
              "first_ms": candles[0].time_ms if candles else None, "last_ms": candles[-1].time_ms if candles else None,
              "parts": len(m["parts"])}
    return candles, report
