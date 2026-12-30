# Phase O - Historical Data Acquisition and Source Audit

**Baseline:** AT-REQ-BASELINE-2026-12-21  
**Audit date:** 2026-12-21  
**Budget constraint:** EUR 0  
**Status:** LOCAL INVENTORY AND PUBLIC-SOURCE SCREEN COMPLETE; NO NEW QUALIFYING MULTI-YEAR FREE 1-MINUTE MNQ SOURCE IDENTIFIED  
**Scope:** Read-only inventory and source assessment. No strategy parameters, frozen results, raw source datasets or holdout files were changed.

## 1. Executive conclusion

The recovered machine has a small amount of genuine, single-contract MNQ intraday history, an exploratory MNQ-labelled 2025 file with unverified provenance, one week of continuous ratio-adjusted MNQ sample data, and several unsuitable or proxy feeds.

No source identified in this audit satisfies all four requirements simultaneously:
1. Multi-year 1-minute data;
2. Genuine individual MNQ contract prints (not an adjusted continuous series or NQ proxy);
3. Lawful access for research under a clear no-cost basis;
4. No paid subscription, trial, credit-based usage or metered API charge.

The zero-budget rule is therefore respected: no purchase, paid trial, API credit or metered service was started. Do not treat this source audit as evidence of strategy profitability.

## 2. Local inventory - recovered project

The following data files were checked on the Windows research machine. SHA-256 values are included to make the current source copies identifiable.

| Dataset | Rows | Coverage / identity | Classification | SHA-256 |
|---|---:|---|---|---|
| MNQ_DEC26_2026_09_TO_11.txt | 71,582 | 2026-09-09 22:01 UTC to 2026-11-20 22:00 UTC | MNQ-labelled single contract MNQZ26; source provenance caveat remains | 70E497BCA3F555BDD44402B86ACAAD57A47DF7A2E6C56E2C0F48551A2FF2039F |
| MNQ_OOS_1M_20261115_TO_20261120.txt | 6,900 | 2026-11-15 23:01 UTC to 2026-11-20 22:00 UTC | Strict extraction from the extended source; 6,900 unique timestamps, zero validation errors in the recorded audit | D74B7D826BB4DE8E593C5331ED910D33FC8DADE6BC0FDEBC52E34CF7B05EFA96 |
| MNQ_SEP25_2025_06_TO_09.txt | 91,457 | 2025-06-12 to 2025-09-11 per registry | UNVERIFIED_MNQ; exploratory only, not formal OOS | F8ECC46589670B138078BE718EFC5DDCDCF01A05E28A071975FC7B8ACEF9DD05 |
| MNQ_YAHOO_1M_20261121_TO_20261221.csv | 25,191 data rows plus header | 2026-11-21 to 2026-12-21; Yahoo continuous MNQ=F | REJECT for formal backtesting: roll/adjustment not verified and prior audit found an uncorroborated extreme candle | 0AAC2DFC64ED4F95D11DA79299171EF9EB04434278CF2F8F14E7A295EC069F55 |
| MNQ_SAMPLE_1M_20260406_TO_20260410.csv | 6,540 data rows plus header | 2026-04-06 to 2026-04-10 | Continuous ratio-adjusted sample; format/parser research only | 8CD2384F45F2D675E2FDA443A8AC572241B22507BA9249E19D90B074EA0311C0 |
| NQ_PROXY_1M_20261122_TO_20261217.txt | 25,753 | 2026-11-22 to 2026-12-17 | NQ continuous proxy, not MNQ; never merge into exact MNQ performance | 0916444D5B31B0EBE0E228DF9A339FAB08A0787D7941DF48F6FD64F27020D2BF |

**Important distinctions**
- The 2025 MNQ-labelled file has unverified contract/source provenance and remains exploratory only.
- The Yahoo MNQ=F file is not accepted as a clean source. The earlier audit documented a 753.5-point one-minute candle that was not corroborated by the independent NQ1 source.
- The MarketParquet sample uses continuous ratio-adjusted prices. It is not a raw individual contract series; ratio adjustment can move historical prices off the exchange tick grid and is not suitable for exact tick/stop/fill validation.
- NQ proxy OHLC may be useful for separately labelled price-action sensitivity checks only; its volume is NQ volume and must not be used as MNQ volume.

## 3. Local NinjaTrader investigation

The standard NinjaTrader 8 data and install locations were checked:
- C:\Users\anton\Documents\NinjaTrader 8
- C:\Users\anton\AppData\Local\NinjaTrader
- C:\Users\anton\AppData\Roaming\NinjaTrader 8
- C:\Program Files\NinjaTrader 8
- C:\Program Files (x86)\NinjaTrader 8

No NinjaTrader 8 data directory or install was found in those standard locations. The Windows uninstall registry query returned no NinjaTrader entry, and no NinjaTrader process was running. The user's Documents folder did not contain a NinjaTrader 8 directory.

This is a bounded check of standard locations, not proof that no portable copy exists anywhere on disk. No local NinjaTrader historical database was available to export during this audit.

The project USB contains the preserved original trading project and many JARVIS backups. The known preserved trading project copy contains the older source files and existing MNQ data; this audit did not establish an additional multi-year individual-contract MNQ archive on the USB.

## 4. Public/free source comparison

| Source | Free access identified | Data shape and limitations | Decision under EUR 0 |
|---|---|---|---|
| MarketParquet | One-week 1-minute to 1-hour sample without account; roughly one year of daily files with free account | MNQ page describes a continuous, ratio-adjusted series; full intraday archive is paid | Existing sample retained for format research only. Free daily bars cannot validate intraday entry/stop logic. No paid archive. |
| Yahoo Finance | Short intraday windows; source guide reports 1-minute limited to last 30 days and 8-day requests | Continuous symbols are unadjusted/roll-sensitive; personal-use limitation; this project's MNQ feed had a known anomalous candle | Reject for formal strategy testing; do not extend reliance on this feed. |
| Barchart | Free account offers daily history | Intraday 1-minute history requires paid Premier tier according to source comparison | Daily data not sufficient for the MNQ intraday system; paid tier out of scope. |
| Databento | Signup credit advertised | Credit expires and usage can exceed the credit; no-cost ceiling is not a durable free feed | Do not create an account or consume credit under the strict zero-spend/no-metered-service rule. |
| NinjaTrader | May export historical data already stored by the connected provider or collected live | Requires the platform and a provider with available history; export is end-of-bar UTC | Not locally installed/found in standard locations; no local history to export. Revisit only if an already-authorized no-cost provider feed is available. |
| FinzData | Last 30 days of daily MNQ bars advertised as free | Full intraday and individual contract minute data is paid | Not suitable for free intraday history. |
| FirstRateData / Portara | Public sample views/downloads are advertised | Full individual-contract MNQ intraday histories are paid | Excluded from the approved budget. |

### Source references reviewed

- MarketParquet MNQ coverage and data model: https://marketparquet.com/data/futures/mnq
- MarketParquet free-source comparison and limitations: https://marketparquet.com/guides/free-nq-mnq-futures-historical-data
- MarketParquet data license: https://marketparquet.com/license
- NinjaTrader official historical export instructions: https://static.ninjatrader.com/support/helpGuides/nt8/exporting.htm
- NinjaTrader official historical download instructions: https://static.ninjatrader.com/support/helpGuides/nt8/download.htm
- FinzData MNQ data description: https://finzdata.com/futures/mnq
- FirstRateData MNQ data description: https://firstratedata.com/i/futures/MNQ
- Portara MNQ intraday data description: https://portaracqg.com/futures/int/mnq/

The provider pages are vendor statements, not independent certification. Any future dataset must be checked for contract identity, raw-vs-adjusted prices, timestamps, completeness, roll behavior, licensing and actual costs before use.

## 5. NinjaTrader export format requirements

NinjaTrader's official guide states that data must already be saved in the platform, either supplied by a provider or collected live, before it can be exported. The export can select instrument, interval (including Minute when available), data type (Last/Bid/Ask when available), and date range. Exported timestamps are end-of-bar and UTC.

The existing project importer expects the NinjaTrader one-minute semicolon format:
`YYYYMMDD HHMMSS;open;high;low;close;volume`

Any future NinjaTrader export must record:
- Exact contract identifier (for example, MNQZ26), not just a continuous symbol;
- Last-trade bars for OHLCV; Bid/Ask exports kept as separate quote datasets;
- One-minute interval and full requested date range;
- UTC end-of-bar convention;
- Provider and account/source metadata, download date, merge policy and contract roll settings;
- Original file SHA-256 before any transformation.

Use a no-merge/individual-contract selection where available. Do not let a platform silently stitch contracts into an adjusted series and then label it exact single-contract MNQ.

## 6. Data-source ranking for the current project

1. **Best currently available exact-MNQ research input:** the existing MNQZ26 extended source, with provenance caveat and the existing DEV/VAL restrictions preserved.
2. **Best existing additional exact-MNQ window:** the strict Nov 15-20 extraction, but it is derived from the same extended source and is not independent multi-year evidence.
3. **Exploratory only:** MNQU25 2025 file, due to unverified provenance.
4. **Parser/format only:** MarketParquet one-week continuous ratio-adjusted sample.
5. **Proxy only:** NQ1 continuous series.
6. **Rejected for formal testing:** Yahoo MNQ continuous 1-minute series because of the recorded integrity anomaly and roll uncertainty.

No new dataset from this source audit is promoted to strategy testing.

## 7. Phase O completion matrix

| Work item | Status | Evidence / next action |
|---|---|---|
| Inventory current OOS files and provenance | COMPLETE | Section 2; file sizes, row counts and SHA-256 captured |
| Inspect free sample already downloaded | COMPLETE | README identifies continuous ratio-adjusted series; sample retained for parser research |
| Inspect standard local NinjaTrader installation/data paths | COMPLETE WITH LIMITATION | No standard installation/data directory found; portable/nonstandard copies not exhaustively ruled out |
| Review free and paid source alternatives | COMPLETE | Section 4; all paid sources excluded |
| Identify a free, multi-year, individual-contract 1-minute MNQ source | NOT FOUND | No source meeting all constraints found |
| Build a new multi-contract ingestion adapter | IMPLEMENTED; SYNTHETIC-FIXTURE TESTED | `data/multicontract.py` loads each individual MNQ expiry from a SHA-256 manifest, validates source/licensing metadata and tick-grid OHLCV, and keeps expiries separate; no real source file was admitted in this audit |
| Construct and validate a multi-contract continuous series | DEFERRED | Requires several genuine individual-contract MNQ files and independently checked roll dates |
| Statistical power analysis for longer history | BLOCKED | No qualifying longer exact-MNQ sample currently available |
| Fresh forward MNQ paper data from 2026-12-22 | DATA REQUIRED | Use only a lawful no-cost exact-MNQ source; otherwise log missing feed and remain flat |

## 8. Required controls for any future dataset

Before a file is admitted to research:
1. Preserve raw file read-only and calculate SHA-256.
2. Record source, contract, license/access basis, timezone, timestamp convention, interval, bar type, date range and retrieval time.
3. Check duplicates, monotonic timestamps, missing bars, session/holiday gaps, OHLC consistency, nonnegative volume and exact tick grid.
4. Verify contract month against the actual date range; document expiry and volume-based roll selection.
5. Keep each individual contract separate. Build a continuous series only as a derived dataset with an explicit roll table and documented adjustment method.
6. Keep exact traded prices separate from ratio-adjusted/back-adjusted data. Do not use adjusted prices for dollar stop distances or execution-level fills without a mathematically correct inverse adjustment.
7. Do not use any data already examined in the spent holdout for candidate selection.
8. Pre-register new hypotheses before inspecting fresh forward bars.

## 9. Next action

Continue searching only for already-authorized, no-cost broker/provider historical data and inspect any available NinjaTrader-compatible export path if the platform or data provider is already installed. Do not install a paid data product, start a paid trial, consume metered API credit, or ask the owner to purchase anything. If no qualifying feed exists, keep the data gap explicit and proceed with engineering work that does not require new market data.

**Research conclusion remains unchanged: no demonstrated MNQ edge. Simulation only. No live orders.**


## 10. Preservation and verification

A documentation snapshot was copied to the project USB:

`E:\JARVIS_NASDAQ_PRESERVE\CLEAN_RECOVERY_PACKAGE\AI_NASDAQ_TRADER\PHASE_O_DATA_AUDIT_20261221`

The final snapshot contains the full project documentation tree, README, CHANGELOG, the new multi-contract importer and its tests, and the original-integrity result. **33 files were SHA-256 compared with their source files; zero mismatches were found.** The current USB snapshot includes a SHA256_MANIFEST.csv for repeat verification.


## 11. Engineering verification after the documentation update

- Windows test suite: 184 test cases completed with exit code 0; no failures were reported. Runtime was 440.47 seconds.
- Original project integrity stage: exit code 0. Manifest contains 337 files; changed = 0; missing = 0; verdict = UNCHANGED (`reports/real/original_integrity.json`).
- These checks validate the existing code/test suite and preserved original files. They do not prove a profitable strategy or validate a new market-data source.


## 12. Manifest-gated individual MNQ contract intake

The existing NinjaTrader parser handled one file at a time but did not provide a manifest-level admission boundary for multiple contract expiries. A new module now provides that boundary:

- Module: `src/nasdaq_trader/data/multicontract.py`
- Tests: `tests/test_multicontract.py`
- Header-only template: `docs/phase_o/MNQ_CONTRACT_MANIFEST_TEMPLATE.csv`

The loader requires a valid MNQ expiry code, one-minute NinjaTrader Last bars (the manifest must explicitly declare data_type=LAST), end-of-bar UTC timestamps, a timezone-aware retrieval timestamp, source and license/access basis, and an expected SHA-256 matching the raw file. It validates OHLCV, duplicates, ordering and the MNQ 0.25-point tick grid. It rejects Bid/Ask bars, NQ proxy/adjusted/synthetic kinds, path traversal, duplicate contract entries and hash mismatches. UNVERIFIED_MNQ remains explicitly exploratory.

The API returns one separate frame per expiry with provenance, validation and a front-month diagnostic. It deliberately does not concatenate contracts, infer a volume-based roll, back-adjust prices, repair off-grid prices or alter raw files. A continuous series will require multiple verified individual-contract files and an independently supported roll table.

The focused adapter test file contains 9 tests and passed on the synthetic test fixtures. No real market data has been admitted through this new module yet.


## 13. Final verification after importer implementation

- Focused importer tests: 9 passed on synthetic fixtures.
- Full Windows test suite: 193 tests completed with exit code 0; runtime 452.86 seconds. No failures were reported.
- Python compile check for the new module and tests: passed.
- Ruff was not installed in the existing zero-budget environment, so Ruff linting was not run.
- Original project integrity stage: exit code 0; 337 manifest entries, 0 changed, 0 missing; verdict UNCHANGED (`reports/real/original_integrity.json`).
- No real data was loaded through the new manifest importer. No strategy, raw dataset, holdout or risk policy was changed.
