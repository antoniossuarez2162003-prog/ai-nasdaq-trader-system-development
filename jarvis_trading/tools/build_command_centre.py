"""Build the static JARVIS Trading Command Centre page from department status files.

Usage: python tools/build_command_centre.py --kraken <kraken_status.json> --nasdaq <nasdaq_status.json> --out <html>
A missing or invalid status file is shown on the page as missing or invalid. It is never replaced with made-up data.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from jarvis_trading.contract import problems  # noqa: E402
from jarvis_trading.dashboard import render  # noqa: E402


def load(path: Path | None) -> tuple[dict | None, str | None]:
    if path is None:
        return None, "no status file configured"
    if not path.exists():
        return None, f"status file not found: {path.name}"
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return None, f"status file unreadable: {type(e).__name__}"
    bad = problems(doc)
    return (None, "status file invalid: " + "; ".join(bad)) if bad else (doc, None)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--kraken", type=Path)
    ap.add_argument("--nasdaq", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    docs, errors = {}, {}
    for k, p in (("kraken", a.kraken), ("nasdaq", a.nasdaq)):
        d, err = load(p)
        if d is not None:
            docs[k] = d
        else:
            errors[k] = err
    page = render(docs, errors=errors)
    tmp = a.out.with_suffix(".tmp")
    tmp.write_text(page, encoding="utf-8")
    os.replace(tmp, a.out)
    print("wrote", a.out, "departments:", sorted(docs), "missing:", errors)
    return 0


if __name__ == "__main__":
    sys.exit(main())
