# NASDAQ (MNQ) JARVIS V2: Root Causes of Defects A (H19) and B (Volatility Breakdown)

Phase Q4, 2027-01-01. Research only.

**Nothing here changes the JARVIS V2 result.**

* H15–H19 stay **REJECTED**, as do the 14 Phase N hypotheses.
* `hypotheses_jv2.py` (H19 frozen) and `tools/jv2_mnq_runs.py` are unchanged. The second file's hash is recorded
  in the run, and the independent review checks it.
* The published `jv2_results.json` (SHA-256 `ce6293ad…`) was hashed before and after every Phase Q step on the
  data machine. It is unchanged.

Evidence (real data, produced on the data machine):

| File | SHA-256 | What it is |
|---|---|---|
| `docs/studies/JV2_DEFECT_DIAG_20270101.json` | `80d3a174…` | output of `tools/jv2_defect_diag.py` on both samples |
| `docs/studies/MNQ_CYCLE_Q4_20270101_stages.jsonl` | `c43fcc1f…` | stage log of the MNQ research cycle (see below) |
| `docs/studies/MNQ_CYCLE_Q4_20270101_review.json` | `d993532c…` | independent review of the reproduced run |
| `docs/studies/MNQ_CYCLE_Q4_20270101_report.json` | `3c80e3c8…` | cycle report (written only because reproduction and review passed) |

Regression tests: `tests/test_jv2_defects.py` (4 tests, synthetic data).

---

## Defect A: H19 produced no trades in the 2025 sample

### What the data shows (`JV2_DEFECT_DIAG_20270101.json`)

| Sample | Trading dates | Full-RTH dates | Partial-session dates | Dates with H19's 20-day mean | H19 events |
|---|---|---|---|---|---|
| N_SAMPLE_2025 (MNQU25) | 78 | 61 | **17** | **0** | **0** |
| N_SAMPLE_2026 (MNQZ26_EXT) | 52 | 52 | 0 | 32 | 26 |

The 17 partial-session dates in the 2025 file fall into three kinds:

| Kind | Dates (trading date, ET bars) | Count |
|---|---|---|
| Exchange holidays and early closes, where RTH ends at about 13:00 ET | 06-19 (Juneteenth), 07-03, 07-04, 09-01 (Labor Day) | 4 |
| Stray 1–4-minute bars on weekends or overnight in the export itself | 06-15, 06-22, 07-19, 07-20, 07-27, 08-03, 08-09, 08-17, 08-24, 08-30, 09-07 | 11 |
| First and last file days (partial by construction) | 06-11 (1 bar at 17:09 ET), 09-11 (globex evening only; the sample window ends) | 2 |

### Root cause

The three candidate causes were the data calendar, indicator warm-up and strategy logic. The cause is the
**strategy logic**, triggered by the **data calendar**. It is **not warm-up**.

* **Strategy logic.** H19 builds `closes = rth_close.where(full_rth)` over *every trading date in the day table*,
  then `closes.shift(1).rolling(20, min_periods=20).mean()`.
  * Any date without a full RTH session becomes a blank.
  * That blank is inside the next 20 rows' windows, so none of them can have 20 values.
  * One partial date therefore removes itself and the following 19 dates from eligibility.
* **Data calendar.** In 2025, the 17 partial dates are spread so that no 20 consecutive rows are all full sessions.
  * The longest run between partial dates is shorter than 20 rows, for example 06-22 to 07-03 and 07-04 to 07-19.
  * So the mean is never defined (0 dates), and H19 never fires.
  * The stray weekend bars are real rows in the owner's export. They were not created by the loader. Under the
    standing rule (never fill, never silently drop or fabricate data), they are reported here and were not removed.
* **Not warm-up.**
  * The run loaded 40 warm-up days before each window.
  * The 2026 sample has the same code and warm-up, but 0 partial dates. There the mean is defined on 32 dates and
    H19 produced 26 events.
  * If warm-up were the cause, 2026 would fail too.

### What was done, and what was not

* H19 is frozen and was **not** changed. Its 2025 result (0 trades, REJECTED) stands as recorded.
* Its 2026 result also fails the pre-registered rule on its own (bootstrap p 0.075, null p 0.160, n = 26).
* The regression test `test_defect_a_partial_session_dates_starve_frozen_h19` reproduces the mechanism on synthetic
  data:
  * the clean data has H19 events;
  * the same data with every fifth session's RTH removed (overnight bars kept) gives 0 dates with a 20-day mean
    and 0 events;
  * H19 itself is unchanged.
* `nasdaq_trader.research.breakdown.h19_window_diagnostics` counts eligible dates. It computes no returns for any
  H19 variant.
* A corrected definition would skip non-full-RTH dates instead of treating them as gaps. It may only be registered
  as a **new** hypothesis, tested on **new** forward data. It cannot be rescored on these consumed samples.

---

## Defect B: every trade's prior-day volatility regime was UNKNOWN

### Root cause

This is a key-type mismatch, not a data problem.

* `evaluate_events` stores each trade's trading date as an integer day number.
  * It comes from `BarArrays.td = trading_date(index).astype("int64")`, for example 20734 = 2026-10-09.
* `Ctx.day`, the per-day table, is indexed by `datetime64[D]` dates.
* `tools/jv2_mnq_runs.py` looked rows up with `d in x.day.index`, which is always False for an integer.
  * So every label fell through to UNKNOWN.

### The classification is supported by the data

* The regime compares `prev_rv` (realised volatility of the previous full RTH session) with `rv_med20` (median of
  the 20 sessions before that, at least 10 required).
  * Both are shifted by one day, so they are causal.
  * The regression test `test_defect_b_label_is_causal` checks that a date's label does not change when later data
    is removed.
* The fix only converts the key: `nasdaq_trader.research.breakdown.vol_regime_labels` uses
  `np.datetime64(int(d), "D")`.
* UNKNOWN remains, correctly, for days with fewer than 10 prior sessions.
  * `test_defect_b_integer_trading_dates_missed_the_day_table` checks this day by day.
* The frozen run tool is **not** modified: its hash is part of the registered run.
* The corrected labels were computed separately by `tools/jv2_defect_diag.py` from the **preserved trade files**.
  * Each trade file's SHA-256 is recorded in the output.
  * The output went to a new directory.

### Corrected breakdown (descriptive only)

**Not used to select, rescue or tune anything.** It is post hoc on consumed samples. Values are mean net points per
trade, with n in brackets.

| Hypothesis | Sample | HIGH prior-day vol | LOW prior-day vol | UNKNOWN (< 10 prior sessions) |
|---|---|---|---|---|
| H15 | 2025 | +5.86 (77) | −5.30 (80) | −3.68 (64) |
| H16 | 2025 | −8.37 (60) | +6.16 (71) | +0.31 (53) |
| H17 | 2025 | −0.76 (26) | −13.38 (33) | +3.21 (23) |
| H18 | 2025 | −0.55 (63) | +0.56 (67) | −3.81 (51) |
| H15 | 2026 | −1.03 (137) | −15.33 (38) | +6.65 (35) |
| H16 | 2026 | −17.20 (99) | +10.86 (31) | −2.02 (24) |
| H17 | 2026 | −48.06 (38) | −3.32 (11) | −4.92 (9) |
| H18 | 2026 | +17.53 (98) | −19.29 (18) | +5.84 (23) |
| H19 | 2026 | +141.70 (22) | −35.06 (4) | — |

The signs flip between samples for every hypothesis that traded in both (H15–H18). This is the same
regime-dependence seen in Phase N. It is not evidence of a conditional edge.

---

## MNQ research cycle (Phase Q4), run on the data machine

`tools/mnq_research_cycle.py` ran on 2027-01-01 with repository commit 15437cf, registration commit 60c138a, and the
published run `jv2_20261231`.

| # | Stage | Result |
|---|---|---|
| 1 | validate_data | both samples loaded through the holdout quarantine guard. Index monotonic, no duplicates, UTC, no bar in the locked holdout. 2025: 78 dates with 17 partial sessions. 2026: 52 dates with 0 partial. Dataset hashes `f8ecc465…` (MNQU25) and `70e497bc…` (MNQZ26_EXT) |
| 2 | regime | 2025 prior-day regimes: HIGH 25, LOW 26, UNKNOWN 25. 2026: HIGH 33, LOW 9, UNKNOWN 10 |
| 3 | structure_ict | setup intelligence at 10:00 ET on 60 and 51 full RTH days: CONTEXT_ONLY 56/49, NO_TRADE 4/2. Liquidity sweeps 29/18, active FVG 50/48, active order block 41/38. Advisory only; `authorizes_trade` was False every time |
| 4 | backtest | frozen H15–H19 via `tools/jv2_mnq_runs.py` in a subprocess |
| 5 | reproduce | **0 mismatches**: every statistic, verdict, code hash and dataset hash equals the published run, and all 10 trade files are byte-identical. The results file hash differs only because it records its own runtime (`seconds`, excluded by design) |
| 6 | independent_review | `tools/jv2_mnq_review.py` in a separate process: all six checks passed, **RUN ACCEPTED AS VALID EVIDENCE** |
| 7 | publish | cycle report written, because stages 5 and 6 passed |

Total: 100.9 s. All five verdicts are REJECTED. There are no candidates, so no paper trading.
