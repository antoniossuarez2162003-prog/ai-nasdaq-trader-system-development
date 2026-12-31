"""Ask the LOCAL Ollama model for an advisory note on a department status file. The note is never an approval.

Usage: python tools/advisory_note.py --status <status.json> --out <note.json> [--model llama3.2:3b]
Writes the note (status OK / UNAVAILABLE / REFUSED) with the prompt hash. Nothing is sent off this machine.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from jarvis_trading.advisors import ollama_note, status_prompt  # noqa: E402
from jarvis_trading.contract import validate  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--model", default="llama3.2:3b")
    a = ap.parse_args(argv)
    doc = validate(json.loads(a.status.read_text(encoding="utf-8")))
    note = ollama_note(status_prompt(doc), model=a.model, timeout=180)
    a.out.write_text(json.dumps({"department": doc["department"], "status_generated_utc": doc["generated_utc"],
                                 **note.to_dict()}, indent=1), encoding="utf-8")
    print(note.status, note.model, len(note.text), "chars ->", a.out)
    return 0 if note.status in ("OK", "UNAVAILABLE") else 1


if __name__ == "__main__":
    sys.exit(main())
