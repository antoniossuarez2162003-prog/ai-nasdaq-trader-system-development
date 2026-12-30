"""Fail-closed manifest loader for individual MNQ contract files.

This module deliberately does not stitch contracts or adjust prices. It preserves
each expiry as a separate dataset until a separately reviewed roll table exists.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

from ..contracts import MNQ
from .loader import Provenance, load_ninjatrader, sha256_file
from .rollover import Contract, front_month_report, parse_contract
from .validation import ValidationReport, validate

REQUIRED_COLUMNS = {
    "contract",
    "path",
    "kind",
    "data_type",
    "source",
    "license_basis",
    "timestamp_convention",
    "interval",
    "retrieved_at_utc",
    "sha256",
}
ALLOWED_KINDS = {"EXACT_MNQ", "UNVERIFIED_MNQ"}
NT_END_UTC = "bar-close UTC (NinjaTrader end-of-bar export)"


class ContractManifestError(ValueError):
    """Manifest or file failed an admission gate."""


@dataclass(frozen=True)
class ContractDataset:
    contract: Contract
    frame: pd.DataFrame
    provenance: Provenance
    validation: ValidationReport
    front_month: dict
    source: str
    license_basis: str
    retrieved_at_utc: str


def _required(row: dict[str, str], key: str, line: int) -> str:
    value = (row.get(key) or "").strip()
    if not value:
        raise ContractManifestError(f"manifest line {line}: missing required field {key!r}")
    return value


def _resolve_source_path(raw_path: str, root: Path, line: int) -> Path:
    candidate = Path(raw_path)
    resolved = (candidate if candidate.is_absolute() else root / candidate).resolve()
    try:
        resolved.relative_to(root.resolve())
    except ValueError as exc:
        raise ContractManifestError(
            f"manifest line {line}: source path escapes project root: {raw_path!r}"
        ) from exc
    if not resolved.is_file():
        raise ContractManifestError(f"manifest line {line}: source file not found: {resolved}")
    return resolved


def load_contract_manifest(
    manifest_path: str | Path,
    project_root: str | Path,
    expected_root: str = "MNQ",
) -> list[ContractDataset]:
    """Load individual contract files listed in a CSV manifest.

    Accepted inputs are NinjaTrader 1-minute Last bars with end-of-bar UTC
    timestamps. Every file must have a matching SHA-256, explicit source and
    license basis, a valid contract code, and clean MNQ OHLCV/tick-grid data.

    EXACT_MNQ requires documented source and license basis. UNVERIFIED_MNQ is
    admitted only as explicitly unverified/exploratory. NQ proxies, adjusted
    continuous series and synthetic data are rejected by this MNQ-only loader.

    The function returns separate per-expiry frames. It never concatenates,
    rolls, back-adjusts, fills gaps, repairs prices, or changes the source files.
    """
    expected_root = expected_root.upper()
    if expected_root != "MNQ":
        raise ContractManifestError("this importer is intentionally restricted to individual MNQ contracts")
    manifest = Path(manifest_path).resolve()
    root = Path(project_root).resolve()
    if not manifest.is_file():
        raise FileNotFoundError(manifest)
    if not root.is_dir():
        raise NotADirectoryError(root)

    with manifest.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        headers = set(reader.fieldnames or [])
        missing = REQUIRED_COLUMNS - headers
        if missing:
            raise ContractManifestError(
                "manifest missing columns: " + ", ".join(sorted(missing))
            )
        rows = list(reader)

    if not rows:
        raise ContractManifestError("manifest contains no contract rows")

    loaded: list[ContractDataset] = []
    seen_contracts: set[str] = set()

    for line, row in enumerate(rows, start=2):
        code = _required(row, "contract", line).upper()
        try:
            contract = parse_contract(code)
        except (ValueError, KeyError) as exc:
            raise ContractManifestError(f"manifest line {line}: invalid contract {code!r}") from exc
        if contract.root != expected_root:
            raise ContractManifestError(
                f"manifest line {line}: expected {expected_root} contract, got {contract.root}"
            )
        if code in seen_contracts:
            raise ContractManifestError(f"manifest line {line}: duplicate contract {code}")
        seen_contracts.add(code)

        kind = _required(row, "kind", line).upper()
        if kind not in ALLOWED_KINDS:
            raise ContractManifestError(
                f"manifest line {line}: kind {kind!r} is not admitted by the MNQ contract loader"
            )

        data_type = _required(row, "data_type", line).upper()
        if data_type != "LAST":
            raise ContractManifestError(
                f"manifest line {line}: only Last-trade OHLCV bars are admitted, got {data_type!r}"
            )

        source = _required(row, "source", line)
        license_basis = _required(row, "license_basis", line)
        if kind == "EXACT_MNQ":
            if source.lower() in {"unknown", "unverified", "n/a"}:
                raise ContractManifestError(
                    f"manifest line {line}: EXACT_MNQ requires a documented source"
                )
            if license_basis.lower() in {"unknown", "unverified", "n/a"}:
                raise ContractManifestError(
                    f"manifest line {line}: EXACT_MNQ requires a documented license/access basis"
                )

        timestamp_convention = _required(row, "timestamp_convention", line)
        if timestamp_convention != NT_END_UTC:
            raise ContractManifestError(
                f"manifest line {line}: unsupported timestamp convention; expected {NT_END_UTC!r}"
            )
        interval = _required(row, "interval", line).lower()
        if interval not in {"1m", "1min", "1-minute"}:
            raise ContractManifestError(
                f"manifest line {line}: only 1-minute data is supported, got {interval!r}"
            )

        retrieved = _required(row, "retrieved_at_utc", line)
        try:
            retrieved_ts = pd.Timestamp(retrieved)
        except (TypeError, ValueError) as exc:
            raise ContractManifestError(
                f"manifest line {line}: invalid retrieved_at_utc value {retrieved!r}"
            ) from exc
        if pd.isna(retrieved_ts) or retrieved_ts.tzinfo is None:
            raise ContractManifestError(
                f"manifest line {line}: retrieved_at_utc must be a valid timezone-aware timestamp"
            )
        retrieved_utc = retrieved_ts.tz_convert("UTC").isoformat()

        expected_hash = _required(row, "sha256", line).lower()
        if len(expected_hash) != 64 or any(c not in "0123456789abcdef" for c in expected_hash):
            raise ContractManifestError(f"manifest line {line}: sha256 must be 64 hex characters")

        source_path = _resolve_source_path(_required(row, "path", line), root, line)
        actual_hash = sha256_file(source_path)
        if actual_hash.lower() != expected_hash:
            raise ContractManifestError(
                f"manifest line {line}: SHA-256 mismatch for {source_path.name}"
            )

        notes = [f"source={source}", f"license_basis={license_basis}",
                 f"contract={code}", f"manifest={manifest.name}"]
        extra_notes = (row.get("notes") or "").strip()
        if extra_notes:
            notes.append(extra_notes)

        frame, provenance = load_ninjatrader(
            source_path, instrument=expected_root, kind=kind, notes=tuple(notes)
        )
        report = validate(frame, MNQ)
        if not report.passed:
            raise ContractManifestError(
                f"manifest line {line}: {code} failed OHLCV validation: "
                + "; ".join(report.errors)
            )

        loaded.append(ContractDataset(
            contract=contract,
            frame=frame,
            provenance=provenance,
            validation=report,
            front_month=front_month_report(frame.index, contract),
            source=source,
            license_basis=license_basis,
            retrieved_at_utc=retrieved_utc,
        ))

    return sorted(loaded, key=lambda item: (item.contract.expiry, item.contract.code))
