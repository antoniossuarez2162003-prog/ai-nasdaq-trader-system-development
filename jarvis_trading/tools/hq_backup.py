"""Pre-activation database backup (Phase S procedure, step B).

Copies each SQLite database with SQLite's online backup API from a read-only connection (the source is never
written, and a database in WAL mode is copied consistently while its owner keeps running), runs
``PRAGMA integrity_check`` on every copy, records SHA-256 hashes in ``SHA256SUMS`` and ``BACKUP_MANIFEST.json``,
and re-reads every copy to verify it. With ``--usb`` the same files go to a second new folder and are verified
there too. Destination folders must not exist (nothing is ever overwritten).

Exit code 0 only if every copy passed the integrity check and every hash was verified; otherwise 1.

    python -I hq_backup.py --db <jarvis.db> --db <hq.db> --dest <new folder> [--usb <new folder on the USB>]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def copy_db(src: Path, dst: Path) -> dict:
    s = sqlite3.connect(f"file:{src.resolve().as_posix()}?mode=ro", uri=True, timeout=30)
    d = sqlite3.connect(dst)
    try:
        s.backup(d)
    finally:
        d.close()
        s.close()
    c = sqlite3.connect(f"file:{dst.resolve().as_posix()}?mode=ro", uri=True)
    try:
        check = c.execute("PRAGMA integrity_check").fetchone()[0]
        tables = {}
        for name, sql in c.execute("SELECT name, sql FROM sqlite_master WHERE type='table' "
                                   "AND name NOT LIKE 'sqlite_%'").fetchall():
            if (sql or "").upper().startswith("CREATE VIRTUAL TABLE"):
                tables[name] = "virtual table: not counted"      # e.g. an FTS index over another table
                continue
            try:
                tables[name] = c.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]
            except sqlite3.Error as e:                            # recorded; integrity_check decides completeness
                tables[name] = f"not counted: {type(e).__name__}: {e}"
    finally:
        c.close()
    return {"source": str(src), "copy": dst.name, "bytes": dst.stat().st_size, "sha256": sha256(dst),
            "integrity_check": check, "row_counts": tables}


def write_and_verify(folder: Path, entries: list[dict]) -> list[str]:
    (folder / "SHA256SUMS").write_text("".join(f"{e['sha256']}  {e['copy']}\n" for e in entries), encoding="utf-8")
    return [e["copy"] for e in entries if sha256(folder / e["copy"]) != e["sha256"]]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--db", action="append", required=True, type=Path)
    ap.add_argument("--dest", required=True, type=Path)
    ap.add_argument("--usb", type=Path)
    a = ap.parse_args(argv)
    names = [p.name for p in a.db]
    if len(set(names)) != len(names):
        ap.error("two databases have the same file name; back them up in separate runs")
    for d in (a.dest, a.usb):
        if d is not None and d.exists():
            print(f"refused: {d} exists (a backup never overwrites)")
            return 1
    a.dest.mkdir(parents=True)
    entries = []
    for src in a.db:
        if not src.is_file():
            print(f"refused: {src} not found")
            return 1
        try:
            entries.append(copy_db(src, a.dest / src.name))
        except sqlite3.DatabaseError as e:
            print(json.dumps({"source": str(src), "error": f"{type(e).__name__}: {e}", "complete": False}))
            return 1
    bad = write_and_verify(a.dest, entries)
    rep = {"taken_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"), "dest": str(a.dest),
           "databases": entries, "hash_mismatches": bad}
    if a.usb:
        a.usb.mkdir(parents=True)
        for e in entries:
            shutil.copy2(a.dest / e["copy"], a.usb / e["copy"])
        rep["usb"] = str(a.usb)
        rep["usb_hash_mismatches"] = write_and_verify(a.usb, entries)
    rep["complete"] = (all(e["integrity_check"] == "ok" for e in entries) and not bad
                       and not rep.get("usb_hash_mismatches"))
    for folder in (a.dest, a.usb):
        if folder:
            (folder / "BACKUP_MANIFEST.json").write_text(json.dumps(rep, indent=1), encoding="utf-8")
    print(json.dumps(rep, indent=1))
    return 0 if rep["complete"] else 1


if __name__ == "__main__":
    sys.exit(main())
