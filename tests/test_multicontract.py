import csv
import hashlib

import pandas as pd
import pytest

from nasdaq_trader.data.loader import write_ninjatrader
from nasdaq_trader.data.multicontract import ContractManifestError, load_contract_manifest


def _write_source(path, off_grid=False):
    index = pd.date_range("2026-10-05 22:01", periods=5, freq="min", tz="UTC")
    frame = pd.DataFrame(
        {
            "open": [20000.00] * 5,
            "high": [20000.50] * 5,
            "low": [19999.75] * 5,
            "close": [20000.25] * 5,
            "volume": [10] * 5,
        },
        index=index,
    )
    write_ninjatrader(frame, path)
    if off_grid:
        text = path.read_text(encoding="utf-8")
        path.write_text(text.replace("20000.25", "20000.1", 1), encoding="utf-8")


def _manifest(tmp_path, *, contract="MNQZ26", kind="EXACT_MNQ", source="authorized local export",
              license_basis="owner-authorized provider export", path="MNQZ26.txt", sha256=None):
    source_path = tmp_path / path
    if sha256 is None:
        sha256 = hashlib.sha256(source_path.read_bytes()).hexdigest()
    manifest = tmp_path / "contracts.csv"
    row = {
        "contract": contract,
        "path": path,
        "kind": kind,
        "data_type": "LAST",
        "source": source,
        "license_basis": license_basis,
        "timestamp_convention": "bar-close UTC (NinjaTrader end-of-bar export)",
        "interval": "1m",
        "retrieved_at_utc": "2026-12-21T12:00:00Z",
        "sha256": sha256,
        "notes": "test fixture only",
    }
    with manifest.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=row.keys())
        writer.writeheader()
        writer.writerow(row)
    return manifest


def test_manifest_loads_contract_as_separate_validated_dataset(tmp_path):
    source = tmp_path / "MNQZ26.txt"
    _write_source(source)
    manifest = _manifest(tmp_path)

    datasets = load_contract_manifest(manifest, tmp_path)

    assert len(datasets) == 1
    item = datasets[0]
    assert item.contract.code == "MNQZ26"
    assert item.provenance.instrument == "MNQ"
    assert item.provenance.kind == "EXACT_MNQ"
    assert item.provenance.rows == 5
    assert item.validation.passed
    assert item.source == "authorized local export"
    assert item.frame.index.is_monotonic_increasing


def test_manifest_rejects_sha256_mismatch(tmp_path):
    source = tmp_path / "MNQZ26.txt"
    _write_source(source)
    manifest = _manifest(tmp_path, sha256="0" * 64)

    with pytest.raises(ContractManifestError, match="SHA-256 mismatch"):
        load_contract_manifest(manifest, tmp_path)


def test_manifest_rejects_nq_proxy_and_adjusted_data(tmp_path):
    source = tmp_path / "MNQZ26.txt"
    _write_source(source)
    manifest = _manifest(tmp_path, kind="NQ_PROXY")

    with pytest.raises(ContractManifestError, match="kind"):
        load_contract_manifest(manifest, tmp_path)


def test_manifest_rejects_path_escape(tmp_path):
    source = tmp_path / "MNQZ26.txt"
    _write_source(source)
    manifest = _manifest(tmp_path, path="../outside.txt", sha256="0" * 64)

    with pytest.raises(ContractManifestError, match="escapes project root"):
        load_contract_manifest(manifest, tmp_path)


def test_manifest_rejects_off_tick_exact_mnq(tmp_path):
    source = tmp_path / "MNQZ26.txt"
    _write_source(source, off_grid=True)
    manifest = _manifest(tmp_path)

    with pytest.raises(ContractManifestError, match="tick grid"):
        load_contract_manifest(manifest, tmp_path)


def test_exact_mnq_requires_source_and_license_basis(tmp_path):
    source = tmp_path / "MNQZ26.txt"
    _write_source(source)
    manifest = _manifest(tmp_path, source="unknown")

    with pytest.raises(ContractManifestError, match="documented source"):
        load_contract_manifest(manifest, tmp_path)


def test_unverified_mnq_is_admitted_but_keeps_unverified_label(tmp_path):
    source = tmp_path / "MNQZ26.txt"
    _write_source(source)
    manifest = _manifest(
        tmp_path, kind="UNVERIFIED_MNQ", source="unknown", license_basis="unknown"
    )

    datasets = load_contract_manifest(manifest, tmp_path)

    assert datasets[0].provenance.kind == "UNVERIFIED_MNQ"



def test_manifest_rejects_duplicate_contract_rows(tmp_path):
    source = tmp_path / "MNQZ26.txt"
    _write_source(source)
    manifest = _manifest(tmp_path)
    lines = manifest.read_text(encoding="utf-8").splitlines()
    manifest.write_text("\n".join([*lines, lines[1]]) + "\n", encoding="utf-8")

    with pytest.raises(ContractManifestError, match="duplicate contract"):
        load_contract_manifest(manifest, tmp_path)



def test_manifest_rejects_bid_ask_as_ohlcv_trade_bars(tmp_path):
    source = tmp_path / "MNQZ26.txt"
    _write_source(source)
    manifest = _manifest(tmp_path)
    text = manifest.read_text(encoding="utf-8").replace(",LAST,", ",BID,")
    manifest.write_text(text, encoding="utf-8")

    with pytest.raises(ContractManifestError, match="only Last-trade"):
        load_contract_manifest(manifest, tmp_path)
