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


# Where the original research lives relative to this file: <root>/unified_trader/src/nasdaq_trader/data/loader.py
PROJECT_ROOT = Path(__file__).resolve().parents[4]


def portable_path(path: str | Path, root: str | Path | None = None) -> str:
    """Path for reports and JSON outputs, with no user name or machine-specific location in it.

    Inside the project root it becomes ``<PROJECT_ROOT>/...``; inside the user's home ``<USER_HOME>/...``;
    anything else is reduced to ``<EXTERNAL>/<file name>``. Use it only for what is written out; read files
    through the real path.
    """
    p = Path(path)
    try:
        p = p.resolve()
    except OSError:
        pass
    for tag, base in (("<PROJECT_ROOT>", Path(root) if root else PROJECT_ROOT), ("<USER_HOME>", Path.home())):
        try:
            return tag + "/" + p.relative_to(base.resolve()).as_posix()
        except ValueError:
            continue
    return "<EXTERNAL>/" + p.name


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


def restore_tick_precision(df: pd.DataFrame, tick: float = 0.25, decimals: int = 1) -> tuple[pd.DataFrame, dict]:
    """Undo a source that printed on-grid prices with too few decimals (e.g. 25625.25 -> 25625.2).

    Snaps to the tick grid ONLY if every off-grid price is explained by rounding an on-grid price
    to ``decimals`` places (|residual| <= 0.5 * 10**-decimals, which must be < tick / 2 so the snap
    is unique). Anything else raises ValueError: genuinely off-grid data is never "repaired".
    Returns the corrected copy and a report for provenance.
    """
    bound = 0.5 * 10 ** (-decimals) + 1e-9
    if bound >= tick / 2:
        raise ValueError("decimals too coarse for a unique snap to the tick grid")
    cols = ["open", "high", "low", "close"]
    px = df[cols].to_numpy(dtype=float)
    snapped = np.round(px / tick) * tick
    resid = np.abs(px - snapped)
    off = resid > 1e-9
    if (resid > bound).any():
        worst = float(resid.max())
        raise ValueError(f"off-grid residual {worst:.6f} exceeds rounding bound {bound:.6f}: not a precision artefact")
    # every snapped value must print back to the observed value at the source's precision
    if off.any() and not np.allclose(np.round(snapped[off], decimals), np.round(px[off], decimals), atol=1e-9):
        raise ValueError("snapped prices do not round back to the observed values")
    out = df.copy()
    out[cols] = snapped
    rep = {"prices": int(px.size), "corrected": int(off.sum()), "max_correction_points": float(resid.max()),
           "rule": f"snap to {tick} grid; source rounded to {decimals} decimal(s)"}
    return out, rep
