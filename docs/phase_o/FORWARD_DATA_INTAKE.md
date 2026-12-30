# Forward MNQ data intake - Phase O follow-through

**Created:** 2026-12-22  
**Purpose:** Prepare a controlled intake path for genuinely new MNQ data after the Phase N inspection boundary.  
**Status:** READY FOR SOURCE; NO QUALIFYING LIVE/HISTORICAL FEED IS CURRENTLY CONNECTED.

## 1. Current blocker

The local audit did not find a standard NinjaTrader 8 installation, NinjaTrader data directory, running NinjaTrader process or uninstall-registry entry. The current research environment therefore has no verified NinjaTrader feed/export available. The project must remain flat until a lawful, no-cost, exact-MNQ data source is connected.

A source comparison found only short free intraday samples and daily data from the currently identified free sources. The available MarketParquet one-week sample is continuous ratio-adjusted data, not an individual traded MNQ expiry, and is for parser/format inspection only. Do not promote it to exact-MNQ backtesting. Yahoo continuous MNQ=F remains rejected for formal research because the earlier audit found an uncorroborated extreme candle and unresolved roll handling.

## 2. Intake folder contract

- `data/forward_mnq/drop/` - place a newly exported source file here. Do not edit it.
- `data/forward_mnq/raw/` - immutable copy of an admitted raw file, named by exact expiry and date range.
- `data/forward_mnq/quarantine/` - files that fail provenance, contract, time, hash or market-data validation.
- `data/forward_mnq/manifests/` - dated CSV manifest files for the fail-closed loader.

No file is considered accepted merely because it appears in the drop folder. Preserve the original and calculate SHA-256 before any transformation. Never overwrite an earlier capture; use a new filename.

## 3. Minimum acceptable feed/export

1. Exact individual MNQ contract (e.g. MNQH27), not MNQ=F, NQ proxy or continuous adjusted symbol.
2. One-minute Last-trade OHLCV bars. Keep Bid/Ask as separate datasets if later available.
3. End-of-bar UTC timestamps, matching the current NinjaTrader importer convention.
4. Explicit provider/source name and a clear no-cost lawful access basis. No paid trial, purchase, metered API or expiring credit.
5. Exact start/end timestamps, download/export timestamp, contract identity, timezone, bar interval and merge/roll settings recorded.
6. Raw file SHA-256 recorded before processing.

If any requirement is unknown, classify the file as unverified or quarantine it; do not mark it EXACT_MNQ.

## 4. Manifest and validation

Use `docs/phase_o/MNQ_CONTRACT_MANIFEST_TEMPLATE.csv` as the schema. The manifest importer at `src/nasdaq_trader/data/multicontract.py` requires:
- contract, path, kind, data_type, source, license_basis, timestamp_convention, interval, retrieved_at_utc and sha256;
- `kind=EXACT_MNQ` only with verified source and access basis;
- `data_type=LAST`, 1-minute bars, and NinjaTrader end-of-bar UTC convention;
- matching SHA-256 and valid MNQ OHLCV on the 0.25-point tick grid.

The importer returns one separate frame per expiry. It intentionally does not concatenate, roll, back-adjust, fill missing bars or repair prices. Do not bypass these gates.

## 5. Forward-test integrity

- Phase N's consumed inspection boundary is preserved. New prospective collection begins only from the first minute actually received after a verified source is configured; do not backdate missing observations.
- Record outages, missed sessions, holidays, contract changes and feed disconnects. Missing data means no simulated trade, not an interpolated bar.
- Include all sessions in descriptive coverage: Asia, London, New York pre-market, NY AM and NY PM, with timezone-aware ET labels and UTC raw timestamps.
- Existing strategy time filters remain unchanged. An all-session strategy variant is a new preregistered hypothesis.
- Do not inspect forward outcomes to tune strategy rules. Freeze hypotheses, parameters, costs and evaluation criteria before the first prospective bar is scored.
- Run in replay/paper only. No broker order routing, live trading, paid services or API credits.

## 6. Next gate

Phase P can begin only after a no-cost exact-MNQ source is identified and verified. Until then, work is limited to engineering, documentation, importer tests and data-source discovery. A user-side export is not currently available from the inspected machine because NinjaTrader was not found in standard install/data locations.

**Current decision:** no verified feed -> no forward trades -> preserve capital and data integrity.
