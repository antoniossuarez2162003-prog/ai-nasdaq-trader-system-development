"""Append-only, hash-chained decision/execution journal (tamper-evident).

Each record = {seq, ts, kind, payload, prev_hash, hash}; hash = sha256(prev_hash + canonical payload).
``verify_chain`` detects any edited, removed or reordered record. Every trading
decision is traceable to: dataset hash, strategy + version, signal, risk
decision (approved/rejected + reasons + authorization id), orders and fills.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

GENESIS = "0" * 64


def _default(o):
    if isinstance(o, (pd.Timestamp,)):
        return o.isoformat()
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if hasattr(o, "value") and hasattr(o, "name"):  # Enum
        return o.value
    return str(o)


def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, default=_default, separators=(",", ":"))


class Journal:
    def __init__(self, path: str | Path | None = None, fsync: bool = False):
        self.path = Path(path) if path else None
        self.fsync = fsync
        self.records: list[dict] = []
        self.last_hash = GENESIS
        if self.path and self.path.exists():
            for line in self.path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    rec = json.loads(line)
                    self.records.append(rec)
                    self.last_hash = rec["hash"]

    def append(self, kind: str, payload: dict, ts=None) -> dict:
        from .security import redact
        payload = redact(payload)  # secrets never reach the journal
        body = canonical({"seq": len(self.records), "ts": ts, "kind": kind, "payload": payload})
        h = hashlib.sha256((self.last_hash + body).encode()).hexdigest()
        rec = json.loads(body)
        rec["prev_hash"], rec["hash"] = self.last_hash, h
        self.records.append(rec)
        self.last_hash = h
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(rec, sort_keys=True) + "\n")
                if self.fsync:
                    fh.flush()
                    os.fsync(fh.fileno())
        return rec

    @staticmethod
    def verify_records(records: list[dict]) -> tuple[bool, str]:
        prev = GENESIS
        for i, rec in enumerate(records):
            if rec.get("seq") != i:
                return False, f"sequence break at {i}"
            if rec.get("prev_hash") != prev:
                return False, f"chain break at seq {i}"
            body = canonical({"seq": rec["seq"], "ts": rec["ts"], "kind": rec["kind"], "payload": rec["payload"]})
            if hashlib.sha256((prev + body).encode()).hexdigest() != rec["hash"]:
                return False, f"hash mismatch at seq {i} (record altered)"
            prev = rec["hash"]
        return True, "OK"

    def verify_chain(self) -> tuple[bool, str]:
        return self.verify_records(self.records)

    def of_kind(self, kind: str) -> list[dict]:
        return [r for r in self.records if r["kind"] == kind]
