# Data integrity: timestamps, sessions, DST and regimes (Phase N)

Phase N task N3. Source: `reports/phase_n/integrity_phase_n.json`, `daily_regimes_MNQU25.csv` and
`daily_regimes_MNQZ26_EXT.csv`, all produced by `tools/phase_n_runs.py integrity`.

## 1. Datasets

| Key | File | SHA-256 (first 12) | Rows | First bar (UTC close) | Last bar (UTC close) |
|---|---|---|---|---|---|
| MNQU25 | `OOS_DATA/MNQ_SEP25_2025_06_TO_09.txt` | f8ecc4658967 | 91,457 | 2025-06-11 21:09 | 2025-09-14 12:33 |
| MNQZ26_EXT | `OOS_DATA/MNQ_DEC26_2026_09_TO_11.txt` | 70e497bca3f5 | 71,582 | 2026-09-09 22:01 | 2026-11-20 22:00 |

Both are genuine single-contract MNQ exports with 1-minute bars stamped at bar **close** (UTC).

## 2. Checks and results

| Check | MNQU25 | MNQZ26_EXT |
|---|---|---|
| Validation errors (high/low bounds, duplicates, ordering, minute alignment, non-finite or non-positive values) | 0 | 0 |
| Prices off the 0.25 tick grid | 0 | 0 |
| Gaps classified MISSING_BARS | 1 (2025-06-19 17:00–17:12 UTC, 12 min, just before the Juneteenth early halt) | 1 (2026-09-09 23:21–23:28 UTC, 7 min) |
| NON_STANDARD_CLOSURE gaps | 4: Jun 19 (Juneteenth), Jul 3 (early close), Jul 4–6 (holiday), Sep 1 (Labor Day). All match the published CME holiday calendar. | 0 (no US holiday in the window) |
| Session first bar (ET open minute) | 18:00 on 67 days; 4 odd values caused by the stray bars below | 18:00 on all 52 days |
| Session last bar (ET open minute) | 16:59 on 63 days; 12:59 on 2 early-close days (correct); 3 odd values caused by stray bars | 16:59 on 51 days, 17:00 on 1 |
| Bars inside the 17:00–18:00 ET halt | 1 | 1 (2026-09-23 21:01 UTC, volume 2) |
| Bars while Globex is closed | **28** (listed below) | 1 (the same halt bar) |
| Candidate outlier bars (flagged, not removed) | 57 | 18 |
| Largest contiguous 1-minute close jump | −33.0 pt (2025-08-05 14:01 UTC) | −78.0 pt (2026-09-11 12:31 UTC = 08:30 ET, a data-release minute) |
| 1-minute range: median / p99 / max | 4.75 / 27.75 / 197.0 pt | 11.25 / 61.0 / 271.75 pt |
| DST state of bars | all daylight time (Jun–Sep) | 50,882 daylight, 20,700 standard (US clocks changed 2026-11-01) |
| Ends on or before the project roll date | no: last bar 2025-09-14, roll date 2025-09-11, expiry 2025-09-19 | yes: last bar 2026-11-20, roll date 2026-12-10 |

**The 28 MNQU25 bars while Globex was closed.**

* They are single prints with volume 1–6, on Saturdays, Sundays before the 18:00 ET open, or at the Friday
  close. Examples: 2025-07-19 05:06 UTC (Saturday), 2025-08-03 12:37 UTC (Sunday) and the 2025-06-11 21:09 UTC
  first bar. Full list: `integrity_phase_n.json`, `MNQU25.bars_while_globex_closed`.
* They are vendor artefacts or off-exchange records, not tradable prices. They fall outside every Phase N
  hypothesis window, which only trades 09:30–16:00 ET on weekdays, plus H01's overnight hold.
* They were left in the file (raw data is not edited).
* **Correction after the independent review (R1).** An earlier version of this page said the only effect was
  the odd "session first/last bar" counts. That was wrong. `sessions.trading_date` gives a Saturday or Sunday
  print its own trading date. That phantom date has no RTH data, and it becomes the "previous day" of the
  following Monday. In N_SAMPLE_2025 this erased the previous-day features of **nine Mondays** (06-16, 06-23,
  07-21, 07-28, 08-04, 08-11, 08-18, 08-25, 09-08). That affected H02, H08, the PDH/PDL levels of H03, H04,
  H11 and H13, the volatility filter of H13 and H14, and H09's 10-day median. The 2026 file is not affected:
  its one closed-market print falls on the same trading date as normal bars.
* The effect on the results is measured in `PHASE_N_RESULTS.md` §5.4 (sensitivity run without these bars).
  No verdict changes.

**Timestamp convention.** A timestamp is the close of the bar, so the 09:30 ET bar is stamped 09:31. A
one-minute offset error would move the opening volume spike by one minute. The check below confirms the
convention.

* **Test:** the RTH-open volume spike should sit on the 09:30 ET bar (open minute).
  * MNQU25: the 09:30 bar has 5.3–8.0× the volume of the 09:29 bar in every week, and is the weekly maximum
    in 10 of 14 weeks.
  * MNQZ26_EXT: the ratio is 4.4–7.3× in every week, including the 3 weeks after the Nov 1 DST change; it is
    the weekly maximum in 5 of 11 weeks.
  * In the other weeks the weekly maximum falls at 09:31–09:45. In four MNQU25 weeks it is at 09:31. That is
    normal around data releases and is not evidence of an offset, because the 09:30 bar is still 5.3× or more
    the 09:29 bar in those weeks.
* **Conclusion:** the opening spike starts on the 09:30 bar in every week; no week shows it starting at 09:29
  or 09:31. The timestamps follow
  the bar-close convention and the UTC→ET conversion handles DST correctly in both directions.

**EXT vs FROZEN copy of MNQZ26.**

* The v2.0 frozen file and the extended export share 62,101 bars.
* 19 bars differ: mostly volume, plus a few highs, lows or opens by 0.25–8.25 pt.
* This is typical of a re-export after late trade corrections. Phase N uses the EXT file and records its hash.

## 3. Market regimes

From the daily RTH table. Realised volatility (RV) is computed from 1-minute RTH returns.

| | MNQU25 (2025) | MNQZ26_EXT (2026) |
|---|---|---|
| RTH days | 63 | 52 |
| First → last close | 22,162 → 24,109.75 (+8.8 %) | 29,423.75 → 25,160.75 (−14.5 %) |
| Mean / sd of RTH return | +0.02 % / 0.60 % | −0.26 % / 1.36 % |
| Median daily range | 0.92 % | 1.32 % |
| Median daily RV | 0.57 % | 0.85 % |
| Up-day share | 56 % | 46 % |
| Days in pooled RV terciles (cut-offs 0.559 % / 0.847 %): LOW / MID / HIGH | 30 / 22 / 11 | 9 / 16 / 27 |

Monthly RTH returns:

| Year | Month | Return |
|---|---|---|
| 2025 | Jun | +1.4 % |
| 2025 | Jul | −1.5 % |
| 2025 | Aug | +0.6 % |
| 2025 | Sep | +1.0 % |
| 2026 | Sep | +2.5 % |
| 2026 | Oct | −1.6 % |
| 2026 | Nov | **−14.5 %**; median daily range 2.17 %, RV 1.43 % |

The two samples are deliberately different regimes:

* **2025** is a calm, mostly low-volatility up-drift.
* **2026** is a high-volatility decline, ending in a sharp sell-off in November.

Replicating a result across both is a meaningful test. It also limits what a failure can mean: a hypothesis
could work in one regime only. The report counts that as "not robust", not as "proven useless".

## 4. Verdict

* Both genuine MNQ files pass the integrity checks for Phase N use:
  * correct timestamp convention;
  * correct DST handling;
  * complete sessions apart from the 2 short documented gaps;
  * holiday closures match the CME calendar;
  * no contract roll inside either file.
* **Known imperfections, documented and left in place:**
  * 28 stray weekend/halt prints in MNQU25;
  * 1 halt print in MNQZ26;
  * flagged candidate outliers, which were not corroborated or removed. None is a contiguous splice; the
    largest jumps are −33 and −78 pt, both at data-release minutes.
* The NQ proxy is not used. See `DATA05_ROLL_INVESTIGATION.md`.
