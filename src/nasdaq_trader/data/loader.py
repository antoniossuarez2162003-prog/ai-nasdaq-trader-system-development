"""Market data loading with provenance. The loader never sorts, fills, repairs or
drops rows silently: structural problems are reported by ``validation.validate``.
"""
from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

KINDS = {"EXACT_MNQ", "NQ_PROXY", "ADJUSTED_CONTINUOUS", "SYNTHETIC", "UNVERIFIED_MNQ"}
COLUMNS = ["open", "high", "low", "close", "volume"]


@dataclass(frozen=True)
class Provenance:
    path: str
    sha256: str
    bytes: int
    rows: int
    first_close_utc: str
    last_close_utc: str
    instrument: str
    kind: str
    timestamp_convention: str = "bar-close UTC (NinjaTrader end-of-bar export)"
    notes: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["notes"] = list(self.notes)
        return d


def sha256_file(path: str | Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_ninjatrader_lines(lines: list[str]) -> pd.DataFrame:
    """Parse ``YYYYMMDD HHMMSS;O;H;L;C;V`` lines. Raises on any malformed row."""
    recs = []
    for n, raw in enumerate(lines, 1):
        line = raw.strip().lstrip("\ufeff")
        if not line:
            continue
        parts = line.split(";")
        if len(parts) != 6:
            raise ValueError(f"line {n}: expected 6 ';'-separated fields, got {len(parts)}")
        recs.append(parts)
    if not recs:
        raise ValueError("no data rows")
    arr = np.array(recs, dtype=object)
    ts = pd.to_datetime(arr[:, 0], format="%Y%m%d %H%M%S", utc=True, errors="coerce")
    if ts.isna().any():
        bad = int(np.argmax(ts.isna()))
        raise ValueError(f"unparseable timestamp at data row {bad + 1}: {arr[bad, 0]!r}")
    values = {}
    for j, col in enumerate(COLUMNS, start=1):
        v = pd.to_numeric(pd.Series(arr[:, j]), errors="coerce").to_numpy(dtype=float)
        if np.isnan(v).any():
            bad = int(np.argmax(np.isnan(v)))
            raise ValueError(f"non-numeric {col} at data row {bad + 1}")
        values[col] = v
    df = pd.DataFrame(values, index=pd.DatetimeIndex(ts, name="timestamp"))
    return df


def load_ninjatrader(path: str | Path, instrument: str = "MNQ", kind: str = "EXACT_MNQ",
                     notes: tuple[str, ...] = ()) -> tuple[pd.DataFrame, Provenance]:
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {sorted(KINDS)}")
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(p)
    with open(p, encoding="utf-8-sig") as fh:
        df = parse_ninjatrader_lines(fh.readlines())
    prov = Provenance(
        path=str(p), sha256=sha256_file(p), bytes=p.stat().st_size, rows=len(df),
        first_close_utc=str(df.index[0]), last_close_utc=str(df.index[-1]),
        instrument=instrument, kind=kind, notes=tuple(notes),
    )
    return df, prov


def _num(x: float) -> str:
    # fixed-point (never '%g', which truncates to 6 significant digits: 20031.25 -> 20031.2)
    return f"{x:.6f}".rstrip("0").rstrip(".")


def write_ninjatrader(df: pd.DataFrame, path: str | Path) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        for t, r in zip(df.index, df.itertuples(index=False)):
            fh.write(f"{t.strftime('%Y%m%d %H%M%S')};{_num(r.open)};{_num(r.high)};{_num(r.low)};{_num(r.close)};{int(r.volume)}\n")
