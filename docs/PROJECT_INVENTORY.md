# Project inventory: original research (read-only)

Source: `audit/ORIGINAL_FILE_MANIFEST_SHA256.csv` (columns `relative_path, bytes, last_write_utc, sha256`), produced
at the start of this assignment before any change. It covers **337 files, 39,645,590 bytes** under
`AI_NASDAQ_TRADER_RECOVERED_20261219\` (excluding `unified_trader\`). The originals were never modified.
`real_data_runs.py integrity` re-hashes every listed file and reports any drift.

## 1. File types

| Extension | Files | | Extension | Files |
|---|---|---|---|---|
| .py | 174 | | .zip | 7 |
| .csv | 72 | | .json | 5 |
| .md | 21 | | .log | 3 |
| .parquet | 20 | | .js / .html / .jsonl / .backup | 1 each |
| .txt | 16 | | | |
| .ps1 | 15 | | | |

## 2. Top-level areas

| Area | Files | Bytes | What it is |
|---|---|---|---|
| `OOS_DATA\` | 48 | 19.3 MB | All later-collected market data (see §3) and earlier OOS / exploratory reports |
| root `*.py` | 52 | — | The original single-folder research code: `backtester.py`, `market_structure.py`, `liquidity.py`, `fvg.py`, `order_blocks.py`, `timeframes.py`, `decision_engine.py`, `ai_engine.py`, `main.py`, `precision_*`, `ict_backtester.py`, `orb_backtester.py`, `vwap_backtester.py`, `ema_v1..v5c` backtesters, cost/slippage/commission stress scripts, OOS validation scripts |
| root `*.csv` | 37 | — | Trade lists and summaries the scripts above produced (e.g. `ema_v5_sweep_rr_trades.csv`, `ema_v2_continuous_trades.csv`, `ict_trades.csv`) |
| `strategies\` | 20 | 131 KB | Strategy modules: `ema_experimental_v2..v5c`, `ema_nda_v1.py` (30.7 KB), `ict_smc.py`, `opening_range.py`, `trend_following.py`, `vwap.py`, and backups |
| `baseline_original\` | 5 | 33 KB | Frozen copy of the first ICT/SMC baseline: `backtester.py`, `decision_engine.py`, `liquidity.py`, `market_structure.py`, `timeframes.py` |
| `staging_dec03\` | 9 | 34 KB | A small package (`data_quality.py`, `execution.py`, `risk.py`) with 27 unit tests |
| `NDA_V2_STAGE1_EXTRACTED\nda_v2_repair\` | 19 | 153 KB | "NDA v2" repair stage 1, with 14 pytest tests and `POLICY_DECISIONS.md` / `STAGE1_RESULTS.md` |
| `NDA_CODE_AUDIT\`, `NDA_AUDIT_RUNTIME\` (+ zips) | 12 | 3.4 MB | Earlier code-audit bundles; `NDA_AUDIT_RUNTIME` contains a copy of `mnq_dec26_1m_extended.txt` |
| `CLAUDE_AUDIT\`, `CLAUDE_REVIEW\`, `CLAUDE_REVIEW_2\`, `CLAUDE_REVIEW_CHECK\`, `CLAUDE_NDA_AUDIT_UPLOAD\` (+ zips) | 63 | 7.6 MB | Earlier review/upload bundles (largely copies of root code + `PROJECT_STATE.md`) |
| `review_tools\` | 39 | 75 KB | Review scripts and notes, incl. `EXECUTION_AUDIT_20261219.md`, `USB_ARCHIVE_AUDIT_20261221.md` |
| `agent_dashboard\` | 13 | 37 KB | A local dashboard that logs agent activity (`dashboard_server.py`, `index.html`, PowerShell launchers, logs). Not part of trading. |
| `precision_results\` | 7 | 5 KB | Output of the "precision entry" experiment. `rr_2R..rr_5R_trades.csv` are **empty** (2 bytes). |
| `.claude-flow\` | 2 | 4 KB | Tooling state, not research |
| `PROJECT_STATE.md` | 1 | 6.6 KB | The project's own status notes (frozen V5/V5B/V5C figures quoted in §5 come from here and the sweep CSVs) |

## 3. Market data found

| File | Content | Used in v2 as |
|---|---|---|
| `mnq_dec26_1m_extended.txt` (3.3 MB) | MNQ Dec-26, 1-minute, NinjaTrader format (identical copies in `CLAUDE_REVIEW_2\` and `NDA_AUDIT_RUNTIME\`) | `MNQZ26_MAIN_FROZEN`: the dataset the frozen V5 figures were produced on |
| `OOS_DATA\MNQ_DEC26_2026_09_TO_11.txt` (3.8 MB) | MNQ Dec-26, Sep–Nov 2026 (identical copy in `CLAUDE_REVIEW_2\OOS_DATA\`) | `MNQZ26_EXT`: source of the DEV (2026-09-10 22:00 → 11-14) and VAL (11-14 → 11-21) splits |
| `mnq_dec26_1m.txt` (295 KB) | Shorter MNQ Dec-26 1-minute file | not used |
| `OOS_DATA\MNQ_SEP25_2025_06_TO_09.txt` (4.8 MB) | MNQ Sep-25, Jun–Sep 2025 | `MNQU25`: EXPLORATORY only (it was already looked at in the original project) |
| `OOS_DATA\NQ_PROXY\NQ_PROXY_1M_20261122_TO_20261217.txt` (1.3 MB) | NQ continuous 1-minute, used as an MNQ proxy | `NQ_PROXY_DEC26`: the untouched holdout |
| `OOS_DATA\MNQ_OOS_1M_20261115_TO_20261120.txt` | 1 week MNQ | covered by `MNQZ26_EXT` VAL window |
| `OOS_DATA\MNQ_YAHOO_1M_*.csv`, `YAHOO_CONTRACT\*.json`, `NQ_PROXY\NQ1_*.csv` | Free-source downloads (partial, mixed quality) | not used; provenance weaker than the NinjaTrader exports |
| `OOS_DATA\FREE_MNQ_SAMPLE\` | 5-day vendor sample (Apr 2026), parquet by timeframe + CSV | not used (5 days; no overlap with any split) |
| `mnq_synthetic_test.csv` | Synthetic bars | not used for any result |

No paid data was bought or downloaded during this assignment.

## 4. Duplicates and empty files (by identical sha256)

The manifest has 50 groups of byte-identical files. The review/audit bundles are mostly copies of root files. Examples:

* `backtester.py` = `backtester_backup.py` = `baseline_original\backtester.py` = the copies in `CLAUDE_NDA_AUDIT_UPLOAD\`,
  `CLAUDE_REVIEW_2\`, `NDA_CODE_AUDIT\` and `nda_v2_repair\reference\backtester_original.py` (7 copies).
* `baseline_original\{decision_engine,liquidity,market_structure}.py` equal the root files of the same name, so the root
  ICT/SMC code is still the frozen baseline.
* `strategies\ict_smc.py` = `ict_smc_backup.py`; `trend_following.py` = `trend_following_v1_backup.py`;
  `ema_experimental_v2.py` = `ema_experimental_v3_baseline.py`; `ema_backtester.py` = `ema_backtester_v1_backup.py`;
  `ema_v3_backtester.py` = `ema_v3_backtester_baseline.py`; `precision_engine.py` = `precision_engine_backup.py`.
* `strategies\rsi_divergence.py`, `rsi_divergence_backup.py`, `volume_profile.py` (and `nda_v2\__init__.py`) are
  **0 bytes**: those strategies never existed beyond a file name.
* `precision_results\rr_2R..rr_5R_trades.csv` are identical 2-byte files: that experiment produced no trades.
* `test_liquidity.py` has three identical copies (root, `CLAUDE_NDA_AUDIT_UPLOAD\`, `NDA_CODE_AUDIT\`).
* `OOS_DATA\reports_20261115_20\*` = `reports_20261115_20_v2\*` = `CLAUDE_AUDIT\oos_ema_*.csv`.
* The `CLAUDE_REVIEW_2\ema_v5*_sweep_*.csv` files equal the root sweep CSVs (the source of the frozen figures).

## 5. Frozen baselines (preserved, never edited)

| Baseline | Original files | v2 port | Reproduction status |
|---|---|---|---|
| EMA V5 / V5B / V5C | `strategies\ema_experimental_v5*.py`, `ema_v5*_backtester.py` | `strategies/ema_v5.py` (`mode="faithful"` and `mode="causal"`) | V5B and V5C reproduced exactly at RR 2 and 3; V5 off by 1 trade (see BASELINE_AUDIT §4) |
| ICT/SMC baseline | `baseline_original\*`, `strategies\ict_smc.py` | `strategies/ict_mtf.py` | Signal parity on the first 12 days of data (see `reports/real/legacy_parity.json`) |

Verbatim copies of the legacy execution and signal code used for parity live in `tests/legacy_reference/`, with the
copied lines unchanged.
