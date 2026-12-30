# MNQ MASTER AUDIT — `MNQ_MASTER_AUDIT_20261228`

Date: 2026-12-28. Scope: research and paper simulation only. Budget used: €0. No live trading, broker routing, purchases, trials or paid credits. The locked final holdout was not used for tuning or selection.

Machine-readable evidence is in `reports/master_audit/` (USB and project inventories, data audit JSON, manifest verification) and `data/forward_mnq/manifests/`.

---

## 1. Executive summary

- **What we have.** Only **two genuine exact-contract MNQ blocks** exist outside the locked holdout:
  - **MNQU25**: 2025-06-11 → 2025-09-14, 91,457 one-minute bars.
  - **MNQZ26**: 2026-09-09 → 2026-11-20, 71,582 bars.
  - Every other file on the USB and in the project is one of these:
    - a subset or copy of those two;
    - NQ, not MNQ;
    - continuous or ratio-adjusted;
    - synthetic;
    - inside the consumed holdout.
- **The USB.** The data USB is mounted at **`<USB_ROOT>`** (exFAT, 117 GB). It holds about 18 GB of JARVIS/NASDAQ backups, but **only 6 unique market-data files**. There is no multi-year archive.
  - All 3 backup SHA-256 manifests on the USB verify: **479/479 entries, 0 mismatches, 0 missing**.
  - The USB was **missing** several important project data files (section 3.3).
- **Sufficiency.** The data are enough for data-quality work and for *rejecting* hypotheses, which Phase N did. They are **not** enough for walk-forward or for a new out-of-sample test.
  - **Six contract-quarters are missing**: MNQH25, MNQM25, MNQZ25, MNQH26, MNQM26 and MNQU26.
  - Neither genuine file has recorded provenance (source, licence, retrieval time).
- **Free export.**
  - NinjaTrader is **not installed** on this PC, so no local provider exists.
  - Historical exact-contract MNQ cannot be obtained here for free.
  - I captured **forward** exact-contract data for **MNQH27, 2026-12-22 → 2026-12-28 20:55 UTC: 4,564 bars**. Source: Yahoo's free chart API, no account or key. It is admitted as **UNVERIFIED_MNQ**, with raw responses, a manifest and SHA-256.
- **Safety.**
  - The outstanding crash-recovery/compliance replay test **passes**.
  - I found and fixed two real gaps, each with regression tests:
    - **C-1:** recovery reported "consistent" for a truncated bar log or a tampered checkpoint.
    - **C-2:** prop-firm templates could reach the paper engine through the CLI or direct construction.
  - Full suite: **233 passed, 0 failed, 0 errors, 0 skipped**. `compileall` is clean. Originals: **337 files UNCHANGED**.
- **Strategy.** Phase N's 14 rejected hypotheses stand unchanged. **No defensible MNQ edge** exists, so there is nothing to paper-validate yet.
- **JARVIS.**
  - The observe layer works, but automatic dispatch is off and the supervisor task fails (0x8007042B on 12-28).
  - The reviewer is unreliable, and JARVIS has **no task, record or integration** for this trader.
  - Claude/ChatGPT coordination is human-mediated.
- **Readiness.** Safety (simulation scope): **PASS**. Data acquisition: **BLOCKED**, pending the owner. Strategy research: **FAIL**. Paper validation: **BLOCKED**. JARVIS integration: **FAIL**. Controlled deployment: **BLOCKED**. **No live trading authorization is granted.**

## 2. Baseline and paths

| Item | Value |
|---|---|
| Project root (originals, read-only) | `<PROJECT_ROOT>` (on the owner's Windows PC) |
| Working implementation | `...\unified_trader` (Python 3.13 `.venv`, pandas 3.x) |
| Original-file integrity | `tools\real_data_runs.py integrity` → `reports\real\original_integrity.json`: **files_in_manifest 337, verdict UNCHANGED** (2026-12-28) |
| Locked holdout | `registry.QUARANTINE_WINDOWS` FINAL_HOLDOUT_2026 `2026-11-22 00:00Z → 2026-12-18 00:00Z` (consumed once, v2.0). Yahoo was read to 12-21, so research must treat **< 2026-12-22** after 11-21 as consumed. `guard(frame,"RESEARCH")` raises on quarantined bars. |
| Clean forward period | starts **2026-12-22 00:00 UTC** |
| Other workers' changes since my last sync | Phase O (12-21, multicontract importer and forward intake) and Phase 1 (12-26, prop-compliance gate). Audited in place on Windows. The container mirror (commit c700425) is stale and was not used for results. |
| Drives | The system drive; a second removable drive (58.6 GB, empty); **the data USB at `<USB_ROOT>` (exFAT 117 GB, about 18 GB used).** The USB's own manifests record a different drive letter, so the letter has changed since they were written. |

## 3. USB inventory (`<USB_ROOT>`)

### 3.1 Top-level contents (PowerShell counts, all files)

| Folder | Files | Size |
|---|---:|---:|
| `<USB_ROOT>\JARVIS_NASDAQ_PRESERVE\JARVIS_BACKUPS` | 57,566 | 800.5 MB |
| `<USB_ROOT>\JARVIS_NASDAQ_PRESERVE\JARVIS_BRAIN_BACKUP` | 33 | — |
| `<USB_ROOT>\JARVIS_NASDAQ_PRESERVE\JARVIS_MASTER_BACKUP_20261128_164021` | 271 | 27.7 MB |
| `<USB_ROOT>\JARVIS_NASDAQ_PRESERVE\ALL_PROJECTS_BACKUP_20261128_164616` | 16,608 | 3,741.9 MB |
| `<USB_ROOT>\JARVIS_NASDAQ_PRESERVE\JARVIS_AUTOBACKUP` | 459 | 20 MB |
| `<USB_ROOT>\JARVIS_NASDAQ_PRESERVE\JARVIS_FULL_RECOVERY_BACKUP_20261203_154622` | 775 | 11.3 MB |
| `<USB_ROOT>\JARVIS_NASDAQ_PRESERVE\CLEAN_RECOVERY_PACKAGE` | 17,085 | 392.2 MB |
| `<USB_ROOT>\JARVIS_BACKUPS\JARVIS_V2_V3_2_AUDIT_20261208_1953` | 406 | 1.9 MB |

The `tools/usb_inventory.py` walk skipped virtual-environment, `.git`, `node_modules` and `__pycache__` trees. It counted **44,524 files, 4,412,396,135 bytes, 0 read errors**. Outputs are in `reports/master_audit/usb/`.

- **Market-data candidates:** 130 hits, of which **19 are unique by SHA-256**.
- **Zip archives:** 12 contain data-like member names. All are copies of the files below.
- **`.db` files:** the 13 unique `.db` hits are JARVIS SQLite databases (tasks, events, memories). They were opened read-only and contain **no OHLC tables**.

### 3.2 Unique market-data files on the USB

| File | SHA-256 (prefix) | Rows | Range | Nature |
|---|---|---:|---|---|
| `MNQ_SEP25_2025_06_TO_09.txt` | F8ECC46589670B13 | 91,457 | 2025-06-11 → 2025-09-14 | MNQU25, NinjaTrader format |
| `MNQ_DEC26_2026_09_TO_11.txt` | 70E497BCA3F555BD | 71,582 | 2026-09-09 → 2026-11-20 | MNQZ26, NinjaTrader format |
| `mnq_dec26_1m_extended.txt` | AA0A0B9D1E768A1F | 62,101 | 2026-09-13 → 11-13 | subset of MNQZ26 |
| `mnq_dec26_1m.txt` | 16AA0A5DB40988E4 | 5,520 | 2026-11-09 → 11-13 | subset of MNQZ26 |
| `mnq_data_sample.txt` | 69FB0C2F69EA5277 | 101 | — | sample |
| `mnq_synthetic_test.csv` | 13D22CE81958DFAC | 4,321 lines | — | **synthetic**, no volume column |

The USB copies hash-match the project copies.

### 3.3 Backup verification and gaps

The three `*_NASDAQ_SHA256.json` manifests were re-hashed against `<USB_ROOT>`, remapping only the old drive letter to the current one (`reports/master_audit/usb/manifest_verification.json`):

| Manifest | Entries | Verified | Mismatch | Missing |
|---|---:|---:|---:|---:|
| JARVIS_MASTER_BACKUP_20261128_164021 | 235 | 235 | 0 | 0 |
| ALL_PROJECTS_BACKUP_20261128_164616 | 235 | 235 | 0 | 0 |
| JARVIS_FULL_RECOVERY_BACKUP_20261203_154622 | 9 | 9 | 0 | 0 |

Phase O and Phase 1 snapshots under `<USB_ROOT>\JARVIS_NASDAQ_PRESERVE\CLEAN_RECOVERY_PACKAGE\AI_NASDAQ_TRADER\` exist (33 and 489 files). Their own reports state 0 mismatches.

**Backup gap: these project files were not on the USB** before this audit. They are now copied in section 15.

- `OOS_DATA\MNQ_OOS_1M_20261115_TO_20261120.txt` (D74B7D82…)
- `OOS_DATA\NQ_PROXY\NQ_PROXY_1M_20261122_TO_20261217.txt` (0916444D…; holdout proxy)
- `OOS_DATA\MNQ_YAHOO_1M_20261121_TO_20261221.csv` (0AAC2DFC…)
- `OOS_DATA\NQ_PROXY\NQ1_1M_*.csv` (1EB43BCE…, 6929F3F0…, 408BB743…)
- `OOS_DATA\FREE_MNQ_SAMPLE\*` (8CD2384F…)
- `OOS_DATA\YAHOO_CONTRACT\MNQZ26_chunk_*.json` (raw)

## 4. MNQ data inventory and sufficiency

Produced by `tools/mnq_data_audit.py` → `reports/master_audit/data/mnq_data_audit.json`.

- **Method.** Validation is `validate(require_tick_grid=False)`, so off-grid prices are counted rather than raised. Session coverage is measured against the expected market-open minute grid (ET bar-open; sessions from `data/sessions.py`).
- **Holdout data.** Files that overlap the holdout were read only through `guard(..., "DATA_INTEGRITY")`. No research statistic was computed on them.
- **Timestamp convention.** The project convention is **bar-close UTC** (NinjaTrader end-of-bar export).

### 4.1 Per-dataset findings

**MNQZ26_MAIN** (`OOS_DATA/MNQ_DEC26_2026_09_TO_11.txt`)
- Contract: MNQ Dec-26, expiry 2026-12-18, front window 2026-09-10 → 2026-12-10.
- Bars: **71,582** across 52 trading dates (09-10 → 11-20); 51 dates are ≥95 % complete.
- Format: NinjaTrader `;` format, bar-close UTC.
- Validation: **0 errors**. Warnings: 1 bar while the market was closed (2026-09-23 21:01Z), 1 MISSING_BARS gap, 18 outlier candidates.
- Gaps: NO_TRADE 135, MAINTENANCE 41, WEEKEND 10.
- Coverage: ASIA 99.56 %, LONDON 99.69, NY_PRE 99.95, NY_AM 100, NY_LUNCH 100, NY_PM 99.97, CLOSE 99.52.
- Front-month fraction 0.996 (292 bars before the front window).
- Raw exact contract; **provenance unrecorded**.
- **Suitable** for formal backtesting as exact-contract data once the owner records its provenance.

**MNQU25** (`OOS_DATA/MNQ_SEP25_2025_06_TO_09.txt`)
- Contract: MNQ Sep-25, expiry 2025-09-19, front window 2025-06-12 → 2025-09-11.
- Bars: **91,457** across 81 dates; 62 dates are ≥95 % complete.
- Validation: **0 errors**. Warnings: 28 bars while closed (weekend prints), 1 MISSING_BARS gap, 4 NON_STANDARD_CLOSURE (holidays), 57 outliers.
- Coverage: NY_LUNCH 98.28 %, **NY_PM 94.04 %, CLOSE 93.83 %**; other sessions ≥ 99.86 %.
- Front fraction 0.97: 332 bars before the front window, 2,408 after the roll.
- **Provenance unrecorded.**
- **Suitable**, with caveats: weekend prints create phantom dates (Phase N R1), and post-roll bars must be excluded.

**MNQZ26_EXT, MNQZ26_WEEK, MNQZ26_SAMPLE and MNQZ26_OOS_1115_1120**
- These are subsets or derivatives of MNQZ26 (62,101 / 5,520 / 101 / 6,900 bars).
- 100 % session coverage in their ranges; the 1115–1120 file has 0 warnings.
- **No additional information.**

**YAHOO_MNQ_CONT** (`MNQ=F`, 2026-11-21 → 12-21)
- Continuous symbol, 25,191 bars, of which 23,878 are in the holdout.
- **1 validation error**: an unaligned last row.
- Recurring 10-minute holes at 04:59→05:10 and 21:19→21:30Z (18 MISSING_BARS). 21 zero-volume bars.
- An uncorroborated 753.5-point range bar (11-23 04:18Z). Coverage 89–95 %.
- **REJECT.** Not exact-contract, and in the consumed region.

**NQ_PROXY_HOLDOUT** (derived `.txt`)
- **NQ, not MNQ.** 25,753 bars, all in the holdout.
- **49,705 prices are off the 0.25 tick grid** because the file stores one-decimal prices. This **contradicts its AUDIT.txt** claim "Off-quarter-tick bars: 0". The raw NQ1 CSV is on-grid.
- Consumers must apply `restore_tick_precision`. The file was **not modified** (holdout).
- **Not MNQ evidence.**

**NQ1 raw CSVs** (1121_1218 / 1114_1118 / 0406_0408)
- **NQ continuous.** 25,814 / 2,821 / 2,761 bars.
- The April file has **all-zero volume**.
- **Not MNQ evidence.**

**MARKETPARQUET_MNQ sample** (2026-04-06 → 04-10)
- Continuous **ratio-adjusted** series: 6,540 bars, 25,274 off-grid prices.
- **Not exact-contract.**

**YAHOO_MNQZ26_JSON** (`MNQZ26.CME`)
- Exact symbol, 6,850 bars, of which 6,849 are in the holdout.
- Thin coverage after 12-14 (about 55 %).
- A 1,024-point close jump at 12-18 05:00Z, after expiry. Front fraction 0.645.
- **Holdout / unsuitable.**

**SYNTHETIC** (`mnq_synthetic_test.csv`)
- Synthetic test data; the file has no volume column.
- **Never for research.**

**MNQH27 forward capture** (`data/forward_mnq/raw/MNQH27_YAHOO_1M_20261222T0001_TO_20261228T2055_20261228T210402Z.txt`)
- Exact symbol `MNQH27.CME`, expiry 2027-03-19. **4,564 bars**, 2026-12-22 00:01 → 12-28 20:55Z.
- Validation: 0 errors. Warnings: 6 zero-volume bars, and 2 MISSING_BARS gaps (the Yahoo 04:59→05:10Z holes on 12-22 and 12-23).
- 2 NON_STANDARD_CLOSURE gaps (the Christmas Eve early close and Christmas), 0 outliers, front fraction 1.0.
- Classified **UNVERIFIED_MNQ** (section 6).

### 4.2 Sufficiency (no minimum bar count is invented; each verdict states what the data can and cannot support)

| Purpose | Verdict | Reason |
|---|---|---|
| Data-quality validation | **Sufficient** | Done above; all defects are located and categorised. |
| Strategy development (hypothesis screening) | **Limited** | Two non-adjacent contract-quarters: 62 + 51 complete days in two opposite regimes. Phase N showed this can *reject* hypotheses, but the one single-sample pass (H02, 2025) could not be confirmed. |
| Walk-forward | **Insufficient** | Walk-forward needs successive contiguous train/test windows. We have two isolated ~3-month blocks 12 months apart, which gives at most one meaningful fold per block. Any walk-forward result would rest on one or two folds. |
| Out-of-sample | **Insufficient (historical)** | The only untouched historical period was the final holdout, which is now consumed. New OOS can only come from **forward data ≥ 2026-12-22** or from missing quarters obtained *and* frozen before evaluation. |
| Statistical evaluation | **Limited** | Enough to reject large effects. It cannot establish the small per-trade effects typical of intraday MNQ after costs, or per-session effects (`docs/phase_n/PHASE_N_RESULTS.md`). |
| Monte Carlo | **Not applicable yet** | Monte Carlo resamples a strategy's trades and adds no new market information. It is only meaningful once a frozen candidate exists, and none does. |
| Prospective paper trading | **Possible on UNVERIFIED data only** | 4,564 forward bars over about 4.5 sessions, including holidays. A corroborated exact-contract feed is still needed for formal evidence. |

## 5. Missing-data report

Front windows follow `roll_date = expiry − 8 days` (expiry = third Friday). For formal research we need **exact MNQ, one-minute, Last, bar-close UTC, per contract**.

| Contract | Front window (UTC dates) | What exists | Missing |
|---|---|---|---|
| MNQH25 | 2024-12-12 → 2025-03-13 | nothing | **all** |
| MNQM25 | 2025-03-13 → 2025-06-12 | nothing | **all** |
| MNQU25 | 2025-06-12 → 2025-09-11 | full (provenance unrecorded) | provenance record; NY_PM/CLOSE coverage 94 % (verify against a 2nd source) |
| MNQZ25 | 2025-09-11 → 2025-12-11 | nothing | **all** |
| MNQH26 | 2025-12-11 → 2026-03-12 | nothing | **all** |
| MNQM26 | 2026-03-12 → 2026-06-11 | 5 days of ratio-adjusted continuous data and 3 days of NQ1 (neither usable) | **all exact MNQ** |
| MNQU26 | 2026-06-11 → 2026-09-10 | nothing | **all** |
| MNQZ26 | 2026-09-10 → 2026-12-10 | 09-09 → 11-20 exact | 11-21 → 12-10 (exact data in this range is inside the consumed holdout; usable only for data-integrity checks) |
| MNQH27 | 2026-12-10 → 2027-03-11 | 12-22 → 12-28 forward (Yahoo, UNVERIFIED) | continuing forward capture; a corroborating second source |

**What the owner must do to obtain the missing quarters (I could not do this):**

1. Install **NinjaTrader 8** (free for charting and simulation) on this PC. It is not installed now: I checked the uninstall registry, Program Files and Documents.
2. Connect a historical data connection that the owner **already has, or that NinjaTrader states is free** for simulation use. Do **not** start a paid trial or subscription.
3. For each contract (`MNQ 03-25`, `MNQ 06-25`, `MNQ 12-25`, `MNQ 03-26`, `MNQ 06-26`, `MNQ 09-26`), use *Tools → Historical Data → Export*: **1 Minute, Last**, covering at least the front window plus one week either side.
   - NinjaTrader's export writes the bar-close-stamped `yyyyMMdd HHmmss;o;h;l;c;v` format that `data/multicontract.py` expects.
4. Put the files in `data/forward_mnq/drop/`. Add one manifest row per file from `docs/phase_o/MNQ_CONTRACT_MANIFEST_TEMPLATE.csv`, filling in source, licence basis and retrieval time.
   - The importer admits each contract separately. It never concatenates, rolls, fills or back-adjusts.
5. Record the provenance of the two existing files (`MNQ_SEP25…`, `MNQ_DEC26…`): which platform and data feed, and when. They can then be admitted as `EXACT_MNQ` instead of unverified.

Excluded sources and why: CME DataMine (paid), the MarketParquet full archive ($79), and vendor APIs that only offer trial or starter credits (the assignment forbids consuming credits). Yahoo's one-minute data reaches back only about 30 days, so it **cannot** supply any missing historical quarter.

## 6. Exports completed

| Export | Result |
|---|---|
| **MNQH27 forward, Yahoo chart API `MNQH27.CME`** (free, no account, no key; personal-use terms) | **Done.** 2 raw JSON responses preserved byte-for-byte in `data/forward_mnq/drop/` (SHA-256 `4ee3969e…dff3c2`, `5a40e082…46ec7bfc`). Normalised NinjaTrader-format file in `data/forward_mnq/raw/` (SHA-256 `f36423771e30316d6b06bc4853e4a2bd16751c25593e6c4d5db17d8d07d865a8`). Manifest and capture record in `data/forward_mnq/manifests/`. Admitted through `load_contract_manifest` as **UNVERIFIED_MNQ**. |
| First attempt of the same capture | **Quarantined, not deleted**: `data/forward_mnq/quarantine/MNQH27_..._20261228T210221Z.txt`. Reason: "1 timestamps not minute-aligned", which was Yahoo's still-forming live bar. The tool now excludes bars that have not yet closed and records the count (`excluded_forming_bars: 1`). Nothing was rounded or repaired. |
| Any historical MNQ quarter | **Not exported. No free legitimate source is available on this machine** (section 5). |

Tool: `tools/yahoo_forward_capture.py`.
- The Yahoo bar-**open** epoch is converted to bar-**close** UTC by adding 60 s.
- All-null minutes are left as gaps. Prices are written exactly as received.
- Duplicate minutes that disagree across chunks abort the run.
- Files are created exclusively, so nothing is ever overwritten. The symbol is checked against the request.

The capture contains no bars before 2026-12-22, and no strategy was run on it.

## 7. Data-quality findings

| ID | Severity | Finding | Action |
|---|---|---|---|
| D-1 | Major (documentation) | The `NQ_PROXY_1M_20261122_TO_20261217.txt` audit claims 0 off-tick bars, but the file has 49,705 off-grid prices (one-decimal storage). | Reported; file untouched (holdout). Use `restore_tick_precision` on any read. |
| D-2 | Major | Neither genuine MNQ file has recorded provenance, licence or retrieval time. | Owner action 5 (section 5). |
| D-3 | Minor | MNQU25 has 28 weekend/closed-market bars, plus 2,408 bars after its roll date. | Existing loaders flag them; research must use the front window only (Phase N did). |
| D-4 | Minor | MNQU25 NY_PM and CLOSE coverage is about 94 %. | Corroborate with an independent export when available. |
| D-5 | Major | Yahoo one-minute data has recurring 10-minute holes (04:59→05:10Z), zero-volume bars and an uncorroborated spike (11-23). | All Yahoo data stays **UNVERIFIED_MNQ**. A second free source is needed for corroboration. |
| D-6 | Info | The synthetic test CSV has no volume column. | The audit reader now handles this in memory; the file is unchanged. |

## 8. Safety findings

### 8.1 The outstanding crash-recovery/compliance replay test

`tests/test_prop_compliance.py::test_prop_compliance_state_rebuilds_identically_after_crash_replay` **passes**:
- focused run before my changes: 52 tests, 0 failures, 36.0 s;
- full suite after my changes: 25.9 s.

`test_crash_recovery_is_deterministic` also passes (33.6 s).

### 8.2 Findings

**C-1 — Major — FIXED: recovery could report "consistent" when it was not.**
- **Problem.** `PaperTrader.recover()` set `consistent` to `saved["bars"] < now["bars"] or saved == now`. Reproduced before the fix in `work/repro_recover.py`:
  - **(a)** a bar log truncated to 700 lines against a checkpoint taken at bar 900 gave `consistent True`;
  - **(b)** a tampered checkpoint gave `consistent True` whenever later bars existed.
- **Fix** (`src/nasdaq_trader/live/paper.py`). The checkpoint is now read before replay. During replay the engine snapshot is captured *at the checkpoint's own bar* and compared field-by-field. The outcomes are:
  - `CHECKPOINT_UNREADABLE`;
  - `CHECKPOINT_AHEAD_OF_BAR_LOG`;
  - `CHECKPOINT_STATE_MISMATCH` with `mismatched_fields`;
  - `checkpoint_verified`.
- **Fail-closed.** An inconsistent recovery triggers the journaled kill switch `RECOVERY_INCONSISTENT:<reason>`, so the halt survives the next restart.
- **Tests.** 5 new tests were added and no existing assertion was changed:
  - `test_recovery_verifies_checkpoint_state_at_its_bar`
  - `..._flags_bar_log_shorter_than_checkpoint`
  - `..._flags_checkpoint_that_disagrees_with_replay`
  - `..._flags_unreadable_checkpoint`
  - `test_inconsistent_recovery_stays_halted_after_a_second_restart`

**C-2 — Major — FIXED: prop-firm templates could reach the paper engine.**
- **Problem.** `assert_paper_ready()` blocks PROP_FIRM profiles, but the CLI `paper-replay --profile EVAL_50K_TEMPLATE` built a `PaperTrader` directly from the template and bypassed it.
- **Fix.**
  - `PaperTrader.__init__` refuses any risk profile that `risk/profiles.is_prop_template` recognises (`EVAL_*`, `*_TEMPLATE`, names containing `PROP`), raising `PermissionError`.
  - The CLI `--profile` now only accepts `PERSONAL_MICRO` and `RESEARCH_1LOT` (`PAPER_PRESETS`).
- **Tests.** 3 new tests.
- **Limitation (stated honestly).** The name check stops accidental use, not deliberate misuse. Python code can still build a `RiskConfig` under another name. The authoritative control for prop-firm trading remains the verified `AccountProfile` / `assert_paper_ready`, which always blocks PROP_FIRM today.

**C-3 — Minor — open, fails closed.** `PropFirmRuleSet` accepts `news_policy="NO_TRADING_NEAR_NEWS"`, but `RiskConfig` supports only `BLOCK_ON_BLACKOUT` and `IGNORE`. A firm with that rule can therefore never validate. That is safe, but it is a gap to close before any prop firm is approved.

**C-4 — Minor — open, by design.** The consistency rule is recorded and reported (`PropFirmComplianceGate`) but **not enforced**. This is one reason prop-firm paper trading must stay blocked.

**C-5 — Info — confirmed.**
- The Tradovate adapter raises on construction.
- `assert_simulation_only()` refuses any non-simulation mode and cannot be overridden by environment variables.
- Secrets come only from environment variables, and `redact()` masks them in logs.

### 8.3 Coverage by area

Each area below has passing tests (`tests/`, 233 total):

| Area | Coverage |
|---|---|
| Account separation and owner approval | `test_accounts.py`: separate run directories, verified-requires-owner-approval, profile validation, non-HTTPS sources rejected |
| Daily, weekly, maximum and trailing drawdown | `test_risk_execution.py`: `test_daily_weekly_drawdown_limits`, `test_trailing_drawdown` |
| Contracts, open positions, trades per day, consecutive losses | `MAX_OPEN_POSITIONS`, `MAX_TRADES_PER_DAY`, `MAX_CONSECUTIVE_LOSSES` reason codes, asserted in the risk and prop-compliance tests |
| Instrument and session gate | `test_entry_gate_rejects_disallowed_instrument_and_engine_mismatch`, `test_paper_trader_compliance_gate_blocks_disallowed_sessions` |
| News | `test_news_calendar_blackout`, `test_news_generic_and_none_modes` |
| Emergency stop | `test_kill_switch_file_flattens_and_blocks` |
| Stale data | `test_stale_feed_blocks_new_entries`, `test_stale_state_rejects_signal` |
| Order authorization | Signed, single-use, expiring `AuthorizedOrder`: `BAD_SIGNATURE`, `AUTHORIZATION_ALREADY_USED`, `AUTHORIZATION_EXPIRED` paths |
| Journal integrity | `test_corrupted_journal_refuses_resume`, `test_backtest_end_to_end_and_journal_integrity` |
| Crash recovery | Section 8.1 and C-1 |

## 9. Strategy findings

Phase N results stand and are **not reinterpreted**. All **14 registered hypotheses were rejected**, and there is **no defensible MNQ edge**. Sources (all in `docs/phase_n/`):
- `HYPOTHESIS_REGISTRY.md` (frozen before evaluation)
- `PHASE_N_RESULTS.md`
- `PHASE_N_REPORT.md`
- `FAILURE_ANALYSIS.md`
- `ICT_MTF_WEAKNESSES.md`
- `DATA_INTEGRITY_PHASE_N.md`

The single one-sample pass (H02 on 2025) did not survive multiple-testing correction and lost money in the other sample. EMA V5, V5B and V5C and ICT_MTF all failed after costs (see the failure analysis).

**Backtester realism** (`execution/sim_broker.py`, reviewed):

| Property | How it is modelled |
|---|---|
| Delay | One-bar latency |
| Fills | Limit orders must trade through by 1 tick; stops fill at the worse of the stop price and the bar open (gap-aware) |
| Same-bar ambiguity | When stop and target fall in the same bar, the **stop is assumed first** (conservative) |
| Partial fills | Capped by bar-volume participation |
| Rejects | Seeded rejection probability and a price-band check |
| Costs | Commission $1.00 per side plus 1 tick entry and stop slippage. BASE 1.5 points and STRESS 2.5 points per round trip were used in research |
| Order path | Every order needs a risk-engine `AuthorizedOrder` |

| Risk | Status |
|---|---|
| Roll handling | Per-contract front windows, no back-adjustment |
| Look-ahead | Bar-close stamps; next-bar entry |
| Leakage | Quarantine guard on the holdout |
| Multiple testing | Correction applied in Phase N |
| Survivorship | Not applicable (single instrument) |

**Remaining limits:**
- Spread is modelled as 0 beyond slippage (`spread_ticks=0.0`). This is acceptable for MNQ's typical one-tick spread inside the stress cost, but not modelled per session.
- Walk-forward and OOS are data-limited (section 4.2).
- The holdout is consumed and must **never** be used for tuning.

**Rule going forward:** any new hypothesis must be written into the registry and frozen (with a hash) **before** it touches forward data. A positive backtest alone declares nothing profitable.

## 10. Paper-trading findings and validation plan

**What is verified by tests today:**
- deterministic signals and crash-replay determinism;
- risk checks before every authorization (the broker rejects anything without a signed authorization);
- protected brackets (stops are placed with the entry);
- restart and recovery with checkpoint verification (C-1);
- a hash-chained decision journal that refuses to resume when corrupted;
- stale and invalid data fail closed;
- session labels are recorded per trade.

**Not yet done:** backtest-versus-paper reconciliation **on fresh MNQ data with a real candidate**. There is no candidate (section 9), so a paper run now would only test plumbing.

**Plan (each step must pass before the next starts):**

1. **Data feed.** Run `tools/yahoo_forward_capture.py` at least every 5 days, since Yahoo keeps about 30 days of one-minute data.
   - Add a consolidation step that checks overlapping files agree minute-for-minute and quarantines disagreements.
   - Add a second free source for corroboration when one is identified.
2. **Candidate.** Pre-register a hypothesis and its parameters with a frozen hash, developed only on MNQU25 and MNQZ26 (pre-holdout). Nothing may be derived from holdout or forward data.
3. **Shadow replay.** Run the identical frozen strategy through `backtest` and `paper-replay` (`PERSONAL_MICRO`) on the same forward file.
   - Pass criterion: an identical sequence of intents, risk decisions, fills and P&L. Any difference is a defect.
4. **Restart drills.** Kill the process at random bars, recover, and require `checkpoint_verified=True` and an identical final state. Corrupt the checkpoint and bar log, and require a halt.
5. **Prospective accumulation.** Record decisions and per-session results on forward bars only. Evaluate only at the sample size fixed in step 2, never by peeking.
6. **Personal account only.** PROP_FIRM stays blocked (C-3, C-4, and no verified firm rules). No broker routing at any step.

## 11. JARVIS findings (read-only audit)

| Capability | Actual state (evidence) | Status |
|---|---|---|
| Coordinate Claude implementation | `claude_launch_enabled = false`, `auto_dispatch = false` (`<JARVIS_ROOT>\config\settings.toml`). No dispatch happens. | **Not active (by owner setting)** |
| ChatGPT reviews | No ChatGPT integration found. The configured reviewer is local `llama3.2:3b`, which is unreliable (malformed verdicts and timeouts, `<USER_DOWNLOADS>\INTEGRATION_FAILURES_AND_FIXES.md`). `sv_reviews`: 26 BLOCKED, 10 FAIL, 5 PASS. | **FAIL** |
| Run tests | Prior JARVIS suite runs are recorded (218 passed, 2 skipped on 12-15, in its own report). JARVIS does not run this trader's tests. | Not integrated |
| Assignment tracking | `jarvis.db` (opened read-only): `tasks` 0 rows. `sv_assignments` 40 (23 cancelled, 8 passed, 3 queued, 2 failed, 2 quarantined, 2 repairing). **0 tasks mention NASDAQ or MNQ.** | **Not tracking this project** |
| Audit reports and handoffs | `audit_log` has 8,191 rows; handoffs are markdown reports in `<USER_DOWNLOADS>\` and `<JARVIS_DEV_ROOT>\`, written by agent sessions. | Partial (manual) |
| Command Centre status | Dashboard shows live read data behind a token (12-15 report: readiness index 40/100 "LIMITED"). It does not show this trader's status. Any "autonomous" state shown is **simulated or off**. | Observe-only |
| Supervisor | Scheduled task "JARVIS V2 Supervisor" last ran 2026-12-28 00:00, **result 0x8007042B** (failed). Last integration-supervisor run 12-16 19:39Z → 12-18 14:18Z, ended `lease_lost`, `dispatch_enabled 0`. | **FAIL** |
| Escalation and approval | Emergency stop present, not engaged (set by owner 12-09). `approval_requests` 0. Approval and gate code is preserved. | Controls intact |

Live JARVIS checkout: HEAD `5a7da6a`, 45 uncommitted entries from other agents. **Nothing in JARVIS was changed, started or stopped by this audit.**

## 12. Readiness matrix

| Step | Status | Evidence |
|---|---|---|
| 1. Safety (simulation and personal paper) | **PASS** | 233/233 tests (section 14); C-1 and C-2 fixed with regression tests; live adapter and simulation-only guards (C-5); originals 337 UNCHANGED |
| 1b. Prop-firm paper trading | **BLOCKED** (by design) | `assert_paper_ready` always blocks PROP_FIRM; C-2 guard; C-3 and C-4 open; no firm's current official rules verified or approved |
| 2. Data acquisition | **BLOCKED** (owner action) | 6 contract-quarters missing; no free historical source on this machine; provenance missing (D-2). Forward pipeline works (4,564 bars admitted UNVERIFIED) |
| 3. Strategy research | **FAIL** | 14/14 hypotheses rejected; no candidate (Phase N) |
| 4. Paper validation | **BLOCKED** | Mechanics pass in tests; no candidate strategy and no corroborated fresh data; backtest/paper reconciliation on fresh data NOT TESTED |
| 5. JARVIS integration | **FAIL** | Supervisor failing; reviewer unreliable; no assignment for this project; dispatch off |
| 6. Controlled deployment readiness | **BLOCKED** | Depends on 2–5. **No live trading authorization is granted by this assignment.** |

## 13. Files changed

Originals of every modified file were backed up first, with hashes verified, to `unified_trader\work\patch_backup_MA_20261228\`.

| File | Change | Original SHA-256 |
|---|---|---|
| `src/nasdaq_trader/live/paper.py` | C-1 recovery verification and fail-closed halt; C-2 prop-template guard | `B528456C94344BC05671E7E3098BFF5B8E17990E9DD48C2E6424CC678BBC4FB7` |
| `src/nasdaq_trader/risk/profiles.py` | C-2 `PAPER_PRESETS`, `is_prop_template` (additive) | `C2B71B8104633775…` (full value in the backup manifest) |
| `src/nasdaq_trader/cli.py` | C-2 `paper-replay --profile` choices | `713E6D0447EA8F94…` (full value in the backup manifest) |
| `tests/test_paper_reliability.py` | Appended 8 tests (C-1: 5; C-2: 3 including parametrisation) | `F3BA251C6638E15F902E55345CE3E11DBB98F7C0F2F15559DA8F3417005B91A4` |
| `tests/test_forward_capture.py` | New: 3 offline tests | — |
| `tools/usb_inventory.py`, `tools/mnq_data_audit.py`, `tools/yahoo_forward_capture.py` | New: read-only audit tools and the forward-capture tool | — |
| `data/forward_mnq/{drop,raw,quarantine,manifests}/` | New captured data (section 6) | — |
| `reports/master_audit/**` | Audit outputs | — |
| `docs/audits/MNQ_MASTER_AUDIT_20261228.md`, `CHANGELOG.md` | This report and a changelog entry | — |

No original dataset, holdout file, frozen baseline or JARVIS file was modified.

## 14. Tests and actual results

| Run | Command | Result |
|---|---|---|
| Focused, before changes | `pytest tests/test_paper_reliability.py tests/test_prop_compliance.py tests/test_accounts.py tests/test_multicontract.py tests/test_session_metrics.py --junitxml work/ma_focused_junit.xml` | **tests=52 failures=0 errors=0 skipped=0**, 232.1 s |
| Focused, after C-1 | `pytest tests/test_paper_reliability.py tests/test_prop_compliance.py tests/test_accounts.py --junitxml work/ma_c1_junit.xml` | **tests=44 failures=0 errors=0 skipped=0**, 258.6 s |
| Focused, C-2 and capture | `pytest tests/test_paper_reliability.py -k "prop_firm_templates or non_prop_presets"` (3 tests); `pytest tests/test_forward_capture.py` (3 tests) | 3 passed; 3 passed |
| **Full suite** | `pytest -q tests --junitxml work/ma_full_junit.xml` | **tests=233 failures=0 errors=0 skipped=0**, 326.95 s (2026-12-28 23:07 +02:00) |
| Compile | `python -m compileall -q src tests tools` | exit 0, no output |
| Originals integrity | `tools/real_data_runs.py integrity` | files_in_manifest 337, **verdict UNCHANGED** |

## 15. Backup verification and hashes

Destination: `<USB_ROOT>\JARVIS_NASDAQ_PRESERVE\MNQ_MASTER_AUDIT_20261228\`.

Contents:
- the changed source, test and tool files;
- this report and the CHANGELOG;
- `reports/master_audit/`;
- `data/forward_mnq/`;
- the pre-change backups;
- the OOS_DATA files that were missing from the USB (section 3.3).

The SHA-256 manifest written there is `SHA256SUMS.txt`. Each file was re-hashed **from the USB after copying**; the verification result is in `VERIFY.txt` in the same folder.

## 16. Remaining blockers

1. **Missing historical MNQ quarters and provenance** (owner: NinjaTrader 8 plus a free data connection, section 5).
2. **No strategy candidate.** New research must be pre-registered and frozen.
3. **Forward data is single-source and unverified.** It needs a corroborating free source and capture at least every 5 days.
4. **Prop-firm path.** C-3 news-policy gap; C-4 consistency not enforced; the firm's current rules are not verified or owner-approved.
5. **JARVIS.** Supervisor failing (0x8007042B), reviewer unreliable, no project assignment. Owner decisions are pending in `<USER_DOWNLOADS>\JARVIS_OWNER_ACTIONS_REQUIRED.md`.

## 17. Next assignments, in priority order

1. **Data provenance and acquisition** (owner and Claude): record provenance of MNQU25 and MNQZ26; install NinjaTrader 8; export the six missing quarters; admit them through the manifest; re-run `tools/mnq_data_audit.py`.
2. **Forward capture routine:** a consolidation/overlap checker for `data/forward_mnq/raw/`, a documented every-5-days capture, and a search for a second free corroborating source.
3. **Re-baseline research on the expanded data:** re-run the frozen Phase N registry *unchanged* on the new quarters (confirmation only). Then register any new hypothesis, frozen before evaluation.
4. **Paper validation (section 10)**, only if step 3 yields a candidate that passes in at least two independent quarters.
5. **Prop-firm completion (optional):** close C-3 and C-4; have the owner select a firm and verify its official rules; approve explicitly. PROP_FIRM stays blocked until then.
6. **JARVIS:** fix the supervisor task, choose a reliable reviewer, and register this project's assignments as tracked tasks with dispatch kept off.
