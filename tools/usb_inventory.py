"""Read-only USB / directory inventory for the MNQ master audit (MNQ_MASTER_AUDIT_20261228).

Never writes to the scanned tree.  Outputs go to reports/master_audit/ (or --out).

  python tools/usb_inventory.py <USB_ROOT> --out reports/master_audit/usb

Produces:
  files.csv            every file: relpath, size, mtime_utc, ext
  summary.json         counts/bytes per top-level folder and per extension
  market_candidates.csv  files that look like OHLC bar data (sniffed), with SHA-256,
                         line count, first/last timestamp text, detected format
  archives.csv         zip archives with member names matching market-data patterns
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import os
import re
import sys
import zipfile
from collections import defaultdict
from pathlib import Path

DATA_EXT = {".txt", ".csv", ".parquet", ".feather", ".pkl", ".pickle", ".h5", ".hdf5",
            ".db", ".sqlite", ".ncd", ".ntd", ".xlsx", ".tsv", ".gz", ".json"}
NAME_RX = re.compile(r"(MNQ|(?<![A-Z])NQ|NASDAQ|OHLC|1MIN|1M_|_1M|MINUTE|BARS|OOS|HOLDOUT|FUTURES)", re.I)
NT_RX = re.compile(r"^\d{8} \d{6};[-\d.]+;[-\d.]+;[-\d.]+;[-\d.]+;\d+")
CSV_OHLC_RX = re.compile(r"open.*high.*low.*close", re.I)
SKIP_DIRS = {"System Volume Information", "$RECYCLE.BIN", "node_modules", ".git", "__pycache__",
             ".venv", "venv", "site-packages"}


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def sniff(path: Path) -> dict | None:
    """Return format info if the file looks like bar data, else None."""
    try:
        with open(path, "rb") as f:
            head = f.read(4096).decode("utf-8", "replace").splitlines()
    except OSError:
        return None
    if not head:
        return None
    first = head[0].strip()
    second = head[1].strip() if len(head) > 1 else ""
    fmt = None
    if NT_RX.match(first):
        fmt = "NINJATRADER_SEMICOLON"
    elif CSV_OHLC_RX.search(first):
        fmt = "CSV_HEADER_OHLC"
    if fmt is None:
        return None
    n = 0
    last = ""
    with open(path, "rb") as f:
        for line in f:
            n += 1
            if line.strip():
                last = line
    return {"format": fmt, "header_or_first": first[:160], "first_data": (first if fmt.startswith("NINJA") else second)[:160],
            "last_data": last.decode("utf-8", "replace").strip()[:160], "lines": n}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--out", default="reports/master_audit/usb")
    ap.add_argument("--max-sniff-mb", type=float, default=2048)
    a = ap.parse_args()
    root = Path(a.root)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    per_top = defaultdict(lambda: [0, 0])
    per_ext = defaultdict(lambda: [0, 0])
    cands, archives, errors = [], [], []
    started = dt.datetime.now(dt.timezone.utc).isoformat()
    with open(out / "files.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["relpath", "size", "mtime_utc", "ext"])
        stack = [root]
        while stack:
            d = stack.pop()
            try:
                it = list(os.scandir(d))
            except OSError as e:
                errors.append(f"{d}: {e}")
                continue
            for e in it:
                try:
                    if e.is_dir(follow_symlinks=False):
                        if e.name not in SKIP_DIRS:
                            stack.append(Path(e.path))
                        else:
                            per_top["(skipped:" + e.name + ")"][0] += 1
                        continue
                    st = e.stat(follow_symlinks=False)
                except OSError as ex:
                    errors.append(f"{e.path}: {ex}")
                    continue
                p = Path(e.path)
                rel = p.relative_to(root).as_posix()
                top = rel.split("/")[0] if "/" in rel else "(root)"
                ext = p.suffix.lower()
                mt = dt.datetime.fromtimestamp(st.st_mtime, dt.timezone.utc).isoformat(timespec="seconds")
                w.writerow([rel, st.st_size, mt, ext])
                per_top[top][0] += 1
                per_top[top][1] += st.st_size
                per_ext[ext][0] += 1
                per_ext[ext][1] += st.st_size
                if ext == ".zip" and st.st_size < 4 << 30:
                    try:
                        with zipfile.ZipFile(p) as z:
                            hits = [n for n in z.namelist() if NAME_RX.search(n) and Path(n).suffix.lower() in DATA_EXT]
                        if hits:
                            archives.append({"relpath": rel, "size": st.st_size, "n_hits": len(hits), "hits": ";".join(hits[:50])})
                    except (zipfile.BadZipFile, OSError) as ex:
                        errors.append(f"{rel}: zip {ex}")
                if ext in DATA_EXT and (st.st_size >= 50_000 or NAME_RX.search(p.name)) and st.st_size <= a.max_sniff_mb * 1e6:
                    info = sniff(p) if ext in {".txt", ".csv", ".tsv"} else None
                    if info is None and ext in {".parquet", ".feather", ".h5", ".hdf5", ".ncd", ".ntd", ".db", ".sqlite"} and NAME_RX.search(rel):
                        info = {"format": "BINARY_" + ext[1:].upper(), "header_or_first": "", "first_data": "", "last_data": "", "lines": ""}
                    if info:
                        info.update({"relpath": rel, "size": st.st_size, "mtime_utc": mt, "sha256": sha256(p)})
                        cands.append(info)
    cols = ["relpath", "size", "mtime_utc", "sha256", "format", "lines", "header_or_first", "first_data", "last_data"]
    with open(out / "market_candidates.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=cols)
        w.writeheader()
        for c in sorted(cands, key=lambda r: r["relpath"]):
            w.writerow({k: c.get(k, "") for k in cols})
    with open(out / "archives.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["relpath", "size", "n_hits", "hits"])
        w.writeheader()
        w.writerows(archives)
    uniq = defaultdict(list)
    for c in cands:
        uniq[c["sha256"]].append(c["relpath"])
    summary = {
        "root": str(root), "started_utc": started,
        "finished_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "files_total": sum(v[0] for k, v in per_top.items() if not k.startswith("(skipped")),
        "bytes_total": sum(v[1] for v in per_top.values()),
        "per_top": {k: {"files": v[0], "bytes": v[1]} for k, v in sorted(per_top.items())},
        "per_ext_top30": dict(sorted(((k, {"files": v[0], "bytes": v[1]}) for k, v in per_ext.items()),
                                     key=lambda kv: -kv[1]["bytes"])[:30]),
        "market_candidates": len(cands), "market_candidates_unique_sha256": len(uniq),
        "unique_groups": {h: v for h, v in uniq.items()},
        "zip_archives_with_hits": len(archives), "errors": errors[:200], "n_errors": len(errors),
        "skipped_dir_names": sorted(SKIP_DIRS),
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("files_total", "bytes_total", "market_candidates",
                                              "market_candidates_unique_sha256", "zip_archives_with_hits", "n_errors")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
