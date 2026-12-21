# Phase N results: pre-registered hypotheses on genuine MNQ data

Phase N task N6. Every number below is generated from `reports/phase_n/replication_results.json` (produced by
`tools/phase_n_runs.py replicate` on 2026-12-21, on the user's Windows machine). The per-trade lists are
`reports/phase_n/trades_{sample}_{ID}.csv` on that machine.

## 1. Registration and reproducibility

* The rules were registered in commit **2b4f216** *before* any hypothesis was evaluated on real data. The code
  that produced these results has the same hashes as the registered code:

  | File | SHA-256 |
  |---|---|
  | `docs/phase_n/HYPOTHESIS_REGISTRY.md` | 03dba3d14a681c6719441901cf32cfff292799ab953c1d0a9eeaaf83aad866c1 |
  | `src/nasdaq_trader/research/hypotheses.py` | 192073003e00cd0ad6aeaab70dafcbdd7bb2aee8d6d6f9fc9a8ad142c1bf7a7b |
  | `src/nasdaq_trader/research/eventstudy.py` | 14aa1511590fdcac060da8bc5b1e270c0b0aca02ee263505c47a292048ae2f2b |
  | `tools/phase_n_runs.py` | d864386a2949334dcb75e6044df2361110001bb887d8d635b75e4aa151362a55 |

  The hashes cover these four files only. The modules they import (`data/sessions.py`, `data/timeframes.py`,
  `engines/structure.py`, `engines/indicators.py`, `stats/inference.py` and the rest of `src/`) are covered
  by git instead: `git diff 2b4f216 -- src tools` shows no change to any file that existed at registration.
* No rule, constant or threshold was changed after results were seen. Three problems found afterwards are
  reported in §5. The registered results stand as published; §5.4 adds a disclosed sensitivity run.
* The final holdout window (2026-11-22 → 2026-12-18) was not read by this stage. `load()` drops every bar in
  that window and then passes the frame through `registry.guard`; the registered MNQ files end before the
  window anyway. Because the bars are dropped first, the guard is a second line of defence here, not the
  mechanism that excludes them. `tests/test_quarantine.py` tests both.
* **Order of work.** The `data05` and `integrity` stages ran at 12:04 UTC on 2026-12-21, before the
  registration commit at 12:16 (`run_log.txt`). The daily regime statistics of both samples (trend, realised
  volatility, terciles) were therefore seen before H13 and H14, which use a volatility filter, were registered.
  No hypothesis result had been computed at that point.

## 2. Fields common to every experiment

| Field | Value |
|---|---|
| **Data** | Genuine single-contract MNQ 1-minute bars. **2025:** `MNQ_SEP25_2025_06_TO_09.txt` (MNQU25), sha256 f8ecc465…. **2026:** `MNQ_DEC26_2026_09_TO_11.txt` (MNQZ26), sha256 70e497bc…. Integrity: `DATA_INTEGRITY_PHASE_N.md`. No proxy or continuous data. |
| **Sample periods** | **N_SAMPLE_2025:** 2025-06-12 22:00 → 2025-09-11 00:00 UTC, about 63 RTH days, calm up-drift. **N_SAMPLE_2026:** 2026-09-10 22:00 → 2026-11-21 00:00 UTC, about 51 RTH days, high-volatility −14.5 % decline. Plus 40 days of warm-up where available; events outside the window are dropped. |
| **Execution assumptions** | Decision at a bar close. Market entry at the **next** bar's open, which must be ≤ 5 min later and in the same trading date. Exit at the close of the last bar at or before the exit time. Positions close at the end of the CME trading date (except H01). One position at a time: an overlapping event is skipped. No stops or targets. 1 contract. |
| **Costs** | **BASE:** $1.00/side commission + 1 tick entry + 1 tick exit slippage = **1.5 pt = $3.00** per round trip. **STRESS:** $1.50/side + 2 + 2 ticks = **2.5 pt = $5.00**. MNQ is $2/pt; the tick is 0.25 pt. |
| **Statistical uncertainty** | 95 % CI of the mean from the day-block bootstrap (percentile). One-sided trading-day **block bootstrap** p (10,000 resamples). **Random-time null** p (2,000 runs: same 30-minute ET bucket, same direction and holding time). Holm adjustment across the 14 hypotheses in each sample. Minimum detectable effect (MDE) at 80 % power, α = 0.05 one-sided. |
| **Pass rule in one sample** | n ≥ 20; mean net > 0 under BASE **and** STRESS; bootstrap p < 0.05; null p < 0.05. **PROMISING** requires a pass in **both** samples. |

## 3. Results

All means are net points per trade, 1 contract. "$/trade" is BASE. Drawdown is the maximum peak-to-trough of
cumulative BASE net in the sample.

| ID | Sample | n | Mean net pt (BASE) | Mean net pt (STRESS) | Mean $/trade | PF | Hit | Total $ | Max DD $ | 95 % CI mean pt | Bootstrap p | Null p | Holm p | MDE pt | Pass |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| B1 | 2025 | 64 | 1.14 | 0.14 | 2.28 | 1.02 | 0.52 | 146.0 | 1,764.0 | [-33.4, 34.3] | 0.473 | 0.477 | — | 42.9 | no |
| B1 | 2026 | 51 | -76.28 | -77.28 | -152.57 | 0.55 | 0.45 | -7,781.0 | 9,735.0 | [-187.0, 22.3] | 0.915 | 0.493 | — | 135.0 | no |
| B2 | 2025 | 683 | -2.88 | -3.88 | -5.76 | 0.80 | 0.48 | -3,931.5 | 4,610.5 | [-5.9, -0.0] | 0.970 | 0.807 | — | 3.7 | no |
| B2 | 2026 | 561 | -6.03 | -7.03 | -12.05 | 0.80 | 0.46 | -6,761.5 | 8,512.0 | [-12.2, -0.3] | 0.972 | 0.924 | — | 8.2 | no |
| H01 | 2025 | 60 | 31.17 | 30.17 | 62.33 | 2.38 | 0.68 | 3,740.0 | 970.0 | [7.3, 55.0] | 0.006 | 0.495 | 0.080 | 30.7 | no |
| H01 | 2026 | 51 | -13.58 | -14.58 | -27.17 | 0.89 | 0.53 | -1,385.5 | 4,672.5 | [-92.0, 63.1] | 0.636 | 0.207 | 1.000 | 98.5 | no |
| H02 | 2025 | 48 | 8.55 | 7.55 | 17.09 | 2.19 | 0.58 | 820.5 | 226.0 | [-0.3, 18.0] | 0.038 | 0.003 | 0.497 | 11.7 | yes |
| H02 | 2026 | 51 | -10.25 | -11.25 | -20.49 | 0.64 | 0.33 | -1,045.0 | 2,070.5 | [-27.1, 7.3] | 0.879 | 0.871 | 1.000 | 22.1 | no |
| H03 | 2025 | 31 | -18.81 | -19.81 | -37.63 | 0.44 | 0.45 | -1,166.5 | 1,184.5 | [-43.1, 3.5] | 0.944 | 0.958 | 1.000 | 30.3 | no |
| H03 | 2026 | 19 | -24.83 | -25.83 | -49.66 | 0.47 | 0.47 | -943.5 | 1,018.5 | [-68.4, 13.4] | 0.874 | 0.847 | 1.000 | 50.8 | no |
| H04 | 2025 | 24 | 22.57 | 21.57 | 45.15 | 2.66 | 0.54 | 1,083.5 | 484.5 | [-4.7, 55.1] | 0.083 | 0.008 | 0.996 | 39.0 | no |
| H04 | 2026 | 23 | -5.84 | -6.84 | -11.67 | 0.87 | 0.43 | -268.5 | 936.0 | [-61.9, 51.1] | 0.601 | 0.627 | 1.000 | 67.4 | no |
| H05 | 2025 | 98 | 2.92 | 1.92 | 5.85 | 1.12 | 0.54 | 573.0 | 499.0 | [-9.3, 16.0] | 0.327 | 0.234 | 1.000 | 17.3 | no |
| H05 | 2026 | 68 | 1.82 | 0.82 | 3.63 | 1.04 | 0.43 | 247.0 | 2,295.0 | [-22.8, 27.2] | 0.446 | 0.421 | 1.000 | 44.0 | no |
| H06 | 2025 | 57 | -3.22 | -4.22 | -6.45 | 0.82 | 0.46 | -367.5 | 597.0 | [-13.6, 6.4] | 0.739 | 0.667 | 1.000 | 13.7 | no |
| H06 | 2026 | 51 | -15.13 | -16.13 | -30.25 | 0.64 | 0.49 | -1,543.0 | 2,010.0 | [-42.8, 9.6] | 0.862 | 0.876 | 1.000 | 31.8 | no |
| H07 | 2025 | 64 | 5.76 | 4.76 | 11.52 | 1.14 | 0.55 | 737.0 | 899.0 | [-22.1, 33.9] | 0.344 | 0.285 | 1.000 | 35.7 | no |
| H07 | 2026 | 49 | -12.55 | -13.55 | -25.10 | 0.89 | 0.47 | -1,230.0 | 4,079.5 | [-106.3, 79.7] | 0.607 | 0.543 | 1.000 | 117.9 | no |
| H08 | 2025 | 24 | 5.43 | 4.43 | 10.85 | 1.20 | 0.50 | 260.5 | 635.5 | [-24.5, 35.6] | 0.354 | 0.347 | 1.000 | 39.6 | no |
| H08 | 2026 | 42 | -40.17 | -41.17 | -80.33 | 0.57 | 0.45 | -3,374.0 | 4,445.5 | [-106.6, 18.8] | 0.890 | 0.917 | 1.000 | 81.5 | no |
| H09 | 2025 | 116 | -9.17 | -10.17 | -18.33 | 0.48 | 0.34 | -2,126.5 | 2,619.0 | [-17.7, -2.1] | 0.982 | 1.000 | 1.000 | 8.2 | no |
| H09 | 2026 | 96 | 3.48 | 2.48 | 6.96 | 1.20 | 0.49 | 668.5 | 1,019.5 | [-6.5, 14.1] | 0.244 | 0.153 | 1.000 | 14.2 | no |
| H10 | 2025 | 62 | 7.83 | 6.83 | 15.66 | 1.19 | 0.47 | 971.0 | 1,157.0 | [-20.4, 37.3] | 0.300 | 0.241 | 1.000 | 36.5 | no |
| H10 | 2026 | 51 | -15.61 | -16.61 | -31.23 | 0.85 | 0.47 | -1,592.5 | 3,549.0 | [-86.6, 54.0] | 0.677 | 0.623 | 1.000 | 89.7 | no |
| H11 | 2025 | 3 | -32.25 | -33.25 | -64.50 | 0.23 | 0.33 | -193.5 | 250.0 | — | — | 0.775 | 1.000 | 102.5 | no |
| H11 | 2026 | 0 | — | — | — | — | — | — | — | — | — | — | 1.000 | — | no |
| H12 | 2025 | 3 | 2.50 | 1.50 | 5.00 | 1.30 | 0.33 | 15.0 | 49.5 | — | — | 0.384 | 1.000 | 41.0 | no |
| H12 | 2026 | 9 | -2.67 | -3.67 | -5.33 | 0.86 | 0.56 | -48.0 | 189.5 | [-31.2, 27.2] | 0.562 | 0.476 | 1.000 | 39.4 | no |
| H13 | 2025 | 6 | -27.50 | -28.50 | -55.00 | 0.28 | 0.50 | -330.0 | 442.5 | [-69.5, 13.4] | 0.893 | 0.887 | 1.000 | 59.3 | no |
| H13 | 2026 | 1 | 62.75 | 61.75 | 125.50 | — | 1.00 | 125.5 | 0.0 | — | — | — | 1.000 | — | no |
| H14 | 2025 | 31 | 18.04 | 17.04 | 36.08 | 1.86 | 0.61 | 1,118.5 | 443.5 | [-14.6, 50.2] | 0.136 | 0.023 | 1.000 | 39.3 | no |
| H14 | 2026 | 44 | 3.63 | 2.63 | 7.26 | 1.07 | 0.43 | 319.5 | 1,324.0 | [-30.2, 38.1] | 0.426 | 0.382 | 1.000 | 61.6 | no |

### Verdict

* **No hypothesis passed in both samples. All 14 are REJECTED. The verdict "PROMISING" was not reached.**
* **H02 (intraday momentum)** passed the per-sample rule in 2025:
  * +8.55 pt, bootstrap p 0.038, null p 0.003;
  * Holm-adjusted p within 2025 was 0.50, so even that single pass does not survive the multiple-testing
    correction;
  * in 2026 it lost 10.25 pt per trade (hit rate 33 %).
* **H01 (overnight long)** had a bootstrap p of 0.006 in 2025 but failed its null in 2025 (see §5.1) and
  lost in 2026.
* **H04 (break and hold)** and **H14 (displacement on high-volatility days)** had null p < 0.05 in 2025 but
  bootstrap p > 0.05, and nothing in 2026.
* **H09 (relative volume surge)** was *significantly negative* in 2025 (CI −17.7 to −2.1 pt) and slightly
  positive in 2026. Its sign is not stable.
* **The benchmarks:**
  * B1 (RTH long) simply reflects each sample's trend: +1.1 pt in 2025, −76.3 pt in 2026.
  * B2 (30-minute momentum) loses in both years, by −2.9 and −6.0 pt.
* Under independence, the probability that at least one of 14 null hypotheses passes both samples by chance
  is at most about 4 %. So a pass would have been meaningful, and the absence of a pass is informative only up
  to the power limits in §4.

## 4. What the data could and could not detect

The pooled values below are **descriptive only**; pooling was not part of the pass rule. The MDE is the true
mean per trade that the pooled sample would detect with 80 % power.

| ID | Pooled n | Pooled mean net pt | sd pt | PF | Pooled bootstrap p | MDE pt (80 % power) |
|---|---|---|---|---|---|---|
| B1 | 115 | -33.20 | 279.2 | 0.68 | 0.894 | 64.7 |
| B2 | 1244 | -4.30 | 60.0 | 0.80 | 0.994 | 4.2 |
| H01 | 111 | 10.61 | 204.4 | 1.16 | 0.292 | 48.2 |
| H02 | 99 | -1.13 | 51.6 | 0.94 | 0.582 | 12.9 |
| H03 | 50 | -21.10 | 75.8 | 0.46 | 0.972 | 26.6 |
| H04 | 47 | 8.67 | 106.0 | 1.29 | 0.316 | 38.4 |
| H05 | 166 | 2.47 | 106.9 | 1.07 | 0.355 | 20.6 |
| H06 | 108 | -8.84 | 69.7 | 0.70 | 0.897 | 16.7 |
| H07 | 113 | -2.18 | 233.9 | 0.97 | 0.544 | 54.7 |
| H08 | 66 | -23.59 | 176.3 | 0.66 | 0.863 | 54.0 |
| H09 | 212 | -3.44 | 46.1 | 0.80 | 0.856 | 7.9 |
| H10 | 113 | -2.75 | 192.5 | 0.96 | 0.560 | 45.0 |
| H11 | 3 | -32.25 | 71.4 | 0.23 | — | 102.5 |
| H12 | 12 | -1.38 | 42.4 | 0.92 | 0.541 | 30.4 |
| H13 | 7 | -14.61 | 63.3 | 0.56 | 0.739 | 59.5 |
| H14 | 75 | 9.59 | 137.5 | 1.24 | 0.228 | 39.5 |

* **What can be ruled out, and how weakly.** The pooled MDEs of the best-powered tests (B2 4.2, H09 7.9,
  H02 12.9, H06 16.7 pt) describe the pooled sample, but the decision rule needs a pass in **each** sample.
  Per-sample MDEs are larger (2025 / 2026: B2 3.7 / 8.2, H09 8.2 / 14.2, H02 11.7 / 22.1, H06 13.7 / 31.8).
  A true effect equal to the pooled MDE would pass the bootstrap leg of the rule in both samples only about
  **31–36 %** of the time, before the null test is counted.
* These MDEs also assume independent trades. B2 makes about 11 trades a day, which are correlated within the
  day, so its true MDE is larger than shown.
* An effect needs about 90 % power in *each* sample to pass both with about 80 % probability. The 2026
  sample is the binding one; that level is reached at roughly B2 10, H09 17, H02 26 and H06 37 pt per trade
  (more for B2 once clustering is allowed for). Only effects of that size or larger are reasonably ruled
  out; effects of 4–17 pt are not.
* **What cannot be ruled out:**
  * smaller edges, e.g. 2–5 pt per trade on H05 or H14 (pooled means +2.5 and +9.6 pt);
  * any effect in H11, H12 or H13, which had too few trades to say anything.
* **"Not detected" is therefore not the same as "proven absent".** The honest statement is: *no edge large
  enough to survive MNQ costs and to be visible in about 115 trading days across two regimes was found.*

## 5. Specification problems found after evaluation (not fixed; disclosed)

1. **The random-time null is uninformative for pure time-of-day rules (B1, H01).**
   * These rules always trade at the same clock time. Redrawing the decision bar from the same 30-minute
     bucket barely changes the trade, so the null p is about 0.5 by construction.
   * H01 could therefore not pass even if overnight drift were real. It does not change the verdict: H01
     also failed in 2026 on the bootstrap (mean −13.6 pt, p 0.64) and on its sign.
   * A future registration should test time-of-day effects against a day-shuffled or sign-randomised null.
2. **H12 (volatility squeeze) almost never triggers.**
   * It produced 3 and 9 trades against a registered expectation of about 0.5 per day. The bandwidth must sit
     at its 100-bar (about 8-hour) low. That window includes the quiet overnight session, so the low is almost
     never reached during the cash session.
   * This is a consequence of the registered rule, not a code bug (`hypotheses.py` `h12_squeeze_breakout`).
   * A time-of-day-normalised bandwidth would have to be registered as a new hypothesis and tested on new
     data.
3. **H11 and H13 were too rare.** They had 3/0 and 6/1 trades; the registry warned that H11 might give fewer
   than 20. Their rejection means "untestable on this data", not "tested and false".
4. **Phantom trading dates in MNQU25 (independent review R1; a data-handling defect, not a rule change).**
   * The file has 28 prints while Globex is closed, mostly on weekends (`DATA_INTEGRITY_PHASE_N.md`).
     `trading_date` gives a weekend print its own date. That date has no RTH data and becomes the previous day
     of the next Monday, so nine 2025 Mondays lost their previous-day features. For example, H02 had 48 events
     instead of 57.
   * **Sensitivity run (not registered; disclosed).** `tools/phase_n_sensitivity.py` reruns the unchanged
     registered pipeline after dropping bars printed while Globex is closed (28 in 2025, 1 halt print in
     2026; `data/cleaning.py`, tested in `tests/test_cleaning.py`). Output:
     `reports/phase_n/sensitivity_closed_bars/`. The code hashes recorded in that run equal the registered
     ones.
   * **2026: every number is identical.** In 2025 only these rows change:

     | ID | Registered n / mean / boot p / null p | Without closed-market bars | Pass 2025? |
     |---|---|---|---|
     | H02 | 48 / +8.55 / 0.038 / 0.003 | 57 / +9.14 / 0.018 / 0.001 (Holm 0.237) | yes → yes |
     | H03 | 31 / −18.82 / 0.944 / 0.958 | 32 / −17.80 / 0.933 / 0.950 | no → no |
     | H06 | 57 / −3.22 / 0.739 / 0.667 | 56 / −0.62 / 0.542 / 0.444 | no → no |
     | H08 | 24 / +5.43 / 0.354 / 0.347 | 28 / −6.83 / 0.666 / 0.596 | no → no |
     | H09 | 116 / −9.17 / 0.982 / 1.000 | 123 / −7.47 / 0.972 / 0.998 | no → no |
     | H13 | 6 / −27.50 / 0.893 / 0.887 | 8 / −33.13 / 0.969 / 0.951 | no → no |
     | H14 | 31 / +18.04 / 0.136 / 0.023 | 41 / +13.43 / 0.154 / 0.038 | no → no |

   * **No verdict changes.** H02 still passes 2025 and still fails 2026 (−10.25 pt). Every hypothesis is still
     REJECTED. H08's 2025 sign flips, which shows how fragile 24–28-trade samples are.
   * For future work, closed-market prints should be removed (and counted) before trading dates are built.

## 6. Per-experiment detail

The fields not repeated here (data, execution, costs, uncertainty methods) are in §2. The numbers are in §3.
The independent review is in §7.


### B1 RTH_LONG (buy 09:30, sell 16:00)

* **Rule:** decide 09:30 (close of the 09:29 bar). **Direction:** long. **Exit:** 16:00.
* **Rationale (registered):** buy-and-hold over the cash session. **Expected frequency (registered):** 1/day.
* **Verdict:** BENCHMARK (reference only).
* **2025:** events 64, trades 64; zero-cost mean 2.64 pt; direction flipped -4.14 pt; hold ×0.5 -4.54 pt, ×2 4.95 pt; 4 chronological folds $ [602.0, 140.5, -1471.5, 875.0]; long share 1.00. Failed because: bootstrap p=0.473 >= 0.05; random-time null p=0.477 >= 0.05.
* **2026:** events 51, trades 51; zero-cost mean -74.78 pt; direction flipped 73.28 pt; hold ×0.5 -38.14 pt, ×2 -76.17 pt; 4 chronological folds $ [1375.0, -1251.0, -664.0, -7241.0]; long share 1.00. Failed because: mean net (base) <= 0; mean net (stress) <= 0; bootstrap p=0.915 >= 0.05; random-time null p=0.493 >= 0.05.

### B2 MOM30 (sign of last 30 min, hold 30 min)

* **Rule:** at 10:00, 10:30 … 15:00: sign of the last 30 minutes. **Direction:** with. **Exit:** H=30.
* **Rationale (registered):** simplest intraday momentum benchmark. **Expected frequency (registered):** 11/day.
* **Verdict:** BENCHMARK (reference only).
* **2025:** events 686, trades 683; zero-cost mean -1.38 pt; direction flipped -0.12 pt; hold ×0.5 -2.13 pt, ×2 -2.81 pt; 4 chronological folds $ [-738.5, -625.5, -2035.5, -532.0]; long share 0.51. Failed because: mean net (base) <= 0; mean net (stress) <= 0; bootstrap p=0.970 >= 0.05; random-time null p=0.807 >= 0.05.
* **2026:** events 561, trades 561; zero-cost mean -4.53 pt; direction flipped 3.03 pt; hold ×0.5 -3.85 pt, ×2 -1.96 pt; 4 chronological folds $ [1017.5, -2832.0, -795.5, -4151.5]; long share 0.49. Failed because: mean net (base) <= 0; mean net (stress) <= 0; bootstrap p=0.972 >= 0.05; random-time null p=0.924 >= 0.05.

### H01 OVERNIGHT_LONG 16:00 -> 09:30

* **Rule:** decide at 16:00. **Direction:** long. **Exit:** next weekday 09:30 (held over the halt and weekends).
* **Rationale (registered):** overnight drift (Cooper-Cliff-Gulen 2008; Lou-Polk-Skouras 2019). **Expected frequency (registered):** 1/day.
* **Verdict:** REJECTED - did not pass in both samples.
* **2025:** events 60, trades 60; zero-cost mean 32.67 pt; direction flipped -34.17 pt; hold ×0.5 12.54 pt, ×2 9.89 pt; 4 chronological folds $ [1134.0, 852.0, 971.5, 782.5]; long share 1.00. Failed because: random-time null p=0.495 >= 0.05.
* **2026:** events 51, trades 51; zero-cost mean -12.08 pt; direction flipped 10.58 pt; hold ×0.5 -15.90 pt, ×2 -191.75 pt; 4 chronological folds $ [519.0, -671.0, -2567.5, 1334.0]; long share 1.00. Failed because: mean net (base) <= 0; mean net (stress) <= 0; bootstrap p=0.636 >= 0.05; random-time null p=0.207 >= 0.05.

### H02 INTRADAY_MOMENTUM first half-hour -> last half-hour

* **Rule:** r = close 10:00 vs prior RTH close; decide 15:30. **Direction:** sign(r). **Exit:** 16:00.
* **Rationale (registered):** first half hour predicts last half hour (Gao-Han-Li-Zhou 2018). **Expected frequency (registered):** 1/day.
* **Verdict:** REJECTED - did not pass in both samples.
* **2025:** events 48, trades 48; zero-cost mean 10.05 pt; direction flipped -11.55 pt; hold ×0.5 1.59 pt, ×2 14.72 pt; 4 chronological folds $ [378.5, -143.5, 254.0, 331.5]; long share 0.58. **Passed in this sample.**
* **2026:** events 51, trades 51; zero-cost mean -8.75 pt; direction flipped 7.25 pt; hold ×0.5 5.39 pt, ×2 6.55 pt; 4 chronological folds $ [495.5, -641.5, -967.0, 68.0]; long share 0.59. Failed because: mean net (base) <= 0; mean net (stress) <= 0; bootstrap p=0.879 >= 0.05; random-time null p=0.871 >= 0.05.

### H03 SWEEP_REVERSAL of PDH/PDL/ONH/ONL

* **Rule:** 09:35–15:00: first trade ≥ 1 tick beyond an untouched level, close back inside within 5 bars. **Direction:** against the sweep. **Exit:** H=30.
* **Rationale (registered):** ICT/SMC premise: stop runs reverse. **Expected frequency (registered):** ≈ 0.5–1/day.
* **Verdict:** REJECTED - did not pass in both samples.
* **2025:** events 32, trades 31; zero-cost mean -17.31 pt; direction flipped 15.81 pt; hold ×0.5 -14.77 pt, ×2 -17.39 pt; 4 chronological folds $ [-239.5, -420.0, 343.0, -850.0]; long share 0.39. Failed because: mean net (base) <= 0; mean net (stress) <= 0; bootstrap p=0.944 >= 0.05; random-time null p=0.958 >= 0.05.
* **2026:** events 21, trades 19; zero-cost mean -23.33 pt; direction flipped 21.83 pt; hold ×0.5 -13.84 pt, ×2 -18.36 pt; 4 chronological folds $ [-484.0, -122.0, 351.5, -689.0]; long share 0.37. Failed because: n=19 < 20; mean net (base) <= 0; mean net (stress) <= 0; bootstrap p=0.874 >= 0.05; random-time null p=0.847 >= 0.05.

### H04 BREAK_AND_HOLD of PDH/PDL/ONH/ONL

* **Rule:** 09:35–15:00: first close ≥ 2 ticks beyond an untouched level, next 5 closes stay beyond. **Direction:** with the break. **Exit:** H=30.
* **Rationale (registered):** the opposite claim: real breaks continue. **Expected frequency (registered):** ≈ 0.3–0.7/day.
* **Verdict:** REJECTED - did not pass in both samples.
* **2025:** events 25, trades 24; zero-cost mean 24.07 pt; direction flipped -25.57 pt; hold ×0.5 14.29 pt, ×2 31.19 pt; 4 chronological folds $ [265.0, 59.5, -369.0, 1128.0]; long share 0.46. Failed because: bootstrap p=0.083 >= 0.05.
* **2026:** events 24, trades 23; zero-cost mean -4.34 pt; direction flipped 2.84 pt; hold ×0.5 11.68 pt, ×2 -11.56 pt; 4 chronological folds $ [143.5, -268.0, 154.0, -298.0]; long share 0.43. Failed because: mean net (base) <= 0; mean net (stress) <= 0; bootstrap p=0.601 >= 0.05; random-time null p=0.627 >= 0.05.

### H05 DISPLACEMENT_5M continuation

* **Rule:** 5-minute bar range ≥ 2.5 × median of the prior 48 bars, body ≥ 70 % of range, closing 09:40–15:00. **Direction:** bar direction. **Exit:** H=30.
* **Rationale (registered):** displacement / momentum ignition. **Expected frequency (registered):** ≈ 1/day.
* **Verdict:** REJECTED - did not pass in both samples.
* **2025:** events 154, trades 98; zero-cost mean 4.42 pt; direction flipped -5.92 pt; hold ×0.5 2.90 pt, ×2 -4.37 pt; 4 chronological folds $ [-9.0, 365.0, -157.5, 374.5]; long share 0.43. Failed because: bootstrap p=0.327 >= 0.05; random-time null p=0.234 >= 0.05.
* **2026:** events 116, trades 68; zero-cost mean 3.32 pt; direction flipped -4.82 pt; hold ×0.5 -1.36 pt, ×2 11.49 pt; 4 chronological folds $ [127.5, -969.5, 33.5, 1055.5]; long share 0.50. Failed because: bootstrap p=0.446 >= 0.05; random-time null p=0.421 >= 0.05.

### H06 VWAP_EXTENSION_FADE

* **Rule:** 10:30–15:00: close − RTH VWAP beyond ±0.25 × median prior-20-day RTH range; first per side per day. **Direction:** toward VWAP. **Exit:** H=30.
* **Rationale (registered):** intraday mean reversion to VWAP. **Expected frequency (registered):** ≈ 0.5/day.
* **Verdict:** REJECTED - did not pass in both samples.
* **2025:** events 57, trades 57; zero-cost mean -1.72 pt; direction flipped 0.22 pt; hold ×0.5 -2.57 pt, ×2 5.87 pt; 4 chronological folds $ [-149.5, -196.0, 179.0, -201.0]; long share 0.49. Failed because: mean net (base) <= 0; mean net (stress) <= 0; bootstrap p=0.739 >= 0.05; random-time null p=0.667 >= 0.05.
* **2026:** events 52, trades 51; zero-cost mean -13.63 pt; direction flipped 12.13 pt; hold ×0.5 -15.41 pt, ×2 -3.80 pt; 4 chronological folds $ [-27.5, -376.0, -702.5, -437.0]; long share 0.47. Failed because: mean net (base) <= 0; mean net (stress) <= 0; bootstrap p=0.862 >= 0.05; random-time null p=0.876 >= 0.05.

### H07 OPENING_RANGE_BREAKOUT 15m, exit 15:55

* **Rule:** OR = 09:30–09:44; first close outside it 09:45–10:59. **Direction:** with the break. **Exit:** 15:55.
* **Rationale (registered):** classic ORB (Crabel; Zarattini-Aziz 2023). **Expected frequency (registered):** ≈ 0.9/day.
* **Verdict:** REJECTED - did not pass in both samples.
* **2025:** events 64, trades 64; zero-cost mean 7.26 pt; direction flipped -8.76 pt; hold ×0.5 8.94 pt, ×2 11.12 pt; 4 chronological folds $ [280.0, -101.0, 926.0, -368.0]; long share 0.47. Failed because: bootstrap p=0.344 >= 0.05; random-time null p=0.285 >= 0.05.
* **2026:** events 49, trades 49; zero-cost mean -11.05 pt; direction flipped 9.55 pt; hold ×0.5 13.54 pt, ×2 14.63 pt; 4 chronological folds $ [1764.5, -1693.0, -2157.0, 855.5]; long share 0.55. Failed because: mean net (base) <= 0; mean net (stress) <= 0; bootstrap p=0.607 >= 0.05; random-time null p=0.543 >= 0.05.

### H08 GAP_FADE >= 0.25 %, exit 10:30

* **Rule:** gap = 09:30 open − prior RTH close, \|gap\| ≥ 0.25 %; decide at 09:31. **Direction:** against the gap. **Exit:** 10:30.
* **Rationale (registered):** opening gaps partially fill. **Expected frequency (registered):** ≈ 0.5/day.
* **Verdict:** REJECTED - did not pass in both samples.
* **2025:** events 24, trades 24; zero-cost mean 6.93 pt; direction flipped -8.43 pt; hold ×0.5 -8.21 pt, ×2 9.32 pt; 4 chronological folds $ [-332.5, -154.0, 258.5, 488.5]; long share 0.38. Failed because: bootstrap p=0.354 >= 0.05; random-time null p=0.347 >= 0.05.
* **2026:** events 42, trades 42; zero-cost mean -38.67 pt; direction flipped 37.17 pt; hold ×0.5 -15.48 pt, ×2 -43.51 pt; 4 chronological folds $ [-831.0, 915.0, -1603.5, -1854.5]; long share 0.45. Failed because: mean net (base) <= 0; mean net (stress) <= 0; bootstrap p=0.890 >= 0.05; random-time null p=0.917 >= 0.05.

### H09 RELATIVE_VOLUME_SURGE continuation

* **Rule:** 09:45–15:29: volume ≥ 4 × median of the same minute over the prior 10 days, body ≥ 50 % of range. **Direction:** bar direction. **Exit:** H=15.
* **Rationale (registered):** informed flow continues. **Expected frequency (registered):** ≈ 0.5–2/day.
* **Verdict:** REJECTED - did not pass in both samples.
* **2025:** events 263, trades 116; zero-cost mean -7.67 pt; direction flipped 6.17 pt; hold ×0.5 -4.91 pt, ×2 -8.65 pt; 4 chronological folds $ [422.0, -910.5, -487.0, -1151.0]; long share 0.37. Failed because: mean net (base) <= 0; mean net (stress) <= 0; bootstrap p=0.982 >= 0.05; random-time null p=1.000 >= 0.05.
* **2026:** events 196, trades 96; zero-cost mean 4.98 pt; direction flipped -6.48 pt; hold ×0.5 -6.91 pt, ×2 -8.30 pt; 4 chronological folds $ [-59.0, 549.5, -211.5, 389.5]; long share 0.58. Failed because: bootstrap p=0.244 >= 0.05; random-time null p=0.153 >= 0.05.

### H10 LONDON_DIRECTION -> NY first 2 h

* **Rule:** sign of London return 02:00→07:00; decide 09:30. **Direction:** with. **Exit:** H=120.
* **Rationale (registered):** session hand-off of order flow. **Expected frequency (registered):** 1/day.
* **Verdict:** REJECTED - did not pass in both samples.
* **2025:** events 62, trades 62; zero-cost mean 9.33 pt; direction flipped -10.83 pt; hold ×0.5 0.77 pt, ×2 20.16 pt; 4 chronological folds $ [576.5, -73.0, 263.0, 204.5]; long share 0.61. Failed because: bootstrap p=0.300 >= 0.05; random-time null p=0.241 >= 0.05.
* **2026:** events 51, trades 51; zero-cost mean -14.11 pt; direction flipped 12.61 pt; hold ×0.5 -16.18 pt, ×2 -2.66 pt; 4 chronological folds $ [576.5, -493.5, -650.0, -1025.5]; long share 0.53. Failed because: mean net (base) <= 0; mean net (stress) <= 0; bootstrap p=0.677 >= 0.05; random-time null p=0.623 >= 0.05.

### H11 SMC_COMPOSITE sweep + displacement + structure shift

* **Rule:** after an H03 sweep: within 15 bars a 1-minute displacement (body ≥ 2 × ATR14) in the reversal direction, then a close through the latest confirmed 1-minute swing (strength 2). **Direction:** reversal. **Exit:** H=30.
* **Rationale (registered):** ICT/SMC combination: liquidity + displacement + structure shift. **Expected frequency (registered):** low (may be < 20).
* **Verdict:** REJECTED - did not pass in both samples.
* **2025:** events 3, trades 3; zero-cost mean -30.75 pt; direction flipped 29.25 pt; hold ×0.5 -47.00 pt, ×2 -24.75 pt; 4 chronological folds $ —; long share 0.33. Failed because: n=3 < 20; mean net (base) <= 0; mean net (stress) <= 0; bootstrap p=None >= 0.05; random-time null p=0.775 >= 0.05.
* **2026:** events 0, trades 0; zero-cost mean — pt; direction flipped — pt; hold ×0.5 — pt, ×2 — pt; 4 chronological folds $ —; long share —. Failed because: n=0 < 20; mean net (base) <= 0; mean net (stress) <= 0; bootstrap p=None >= 0.05; random-time null p=None >= 0.05.

### H12 VOLATILITY_SQUEEZE_BREAKOUT 5M

* **Rule:** 5-minute Bollinger(20, 2) bandwidth at a 100-bar low arms; first close outside the bands within 12 bars, 09:40–15:00. **Direction:** with. **Exit:** H=60.
* **Rationale (registered):** volatility compression precedes expansion. **Expected frequency (registered):** ≈ 0.5/day.
* **Verdict:** REJECTED - did not pass in both samples.
* **2025:** events 3, trades 3; zero-cost mean 4.00 pt; direction flipped -5.50 pt; hold ×0.5 -4.58 pt, ×2 -48.58 pt; 4 chronological folds $ —; long share 1.00. Failed because: n=3 < 20; bootstrap p=None >= 0.05; random-time null p=0.384 >= 0.05.
* **2026:** events 9, trades 9; zero-cost mean -1.17 pt; direction flipped -0.33 pt; hold ×0.5 -5.61 pt, ×2 -4.11 pt; 4 chronological folds $ [-29.0, 98.0, -59.5, -57.5]; long share 0.67. Failed because: n=9 < 20; mean net (base) <= 0; mean net (stress) <= 0; bootstrap p=0.562 >= 0.05; random-time null p=0.476 >= 0.05.

### H13 SWEEP_REVERSAL on low-volatility days

* **Rule:** H03 events on days whose prior-day RTH realised volatility is below its prior-20-day median. **Direction:** as H03. **Exit:** H=30.
* **Rationale (registered):** stop runs reverse in calm, range-bound conditions. **Expected frequency (registered):** ≈ half of H03.
* **Verdict:** REJECTED - did not pass in both samples.
* **2025:** events 7, trades 6; zero-cost mean -26.00 pt; direction flipped 24.50 pt; hold ×0.5 -34.25 pt, ×2 -8.54 pt; 4 chronological folds $ [-156.0, -77.5, -196.0, 99.5]; long share 0.67. Failed because: n=6 < 20; mean net (base) <= 0; mean net (stress) <= 0; bootstrap p=0.893 >= 0.05; random-time null p=0.887 >= 0.05.
* **2026:** events 1, trades 1; zero-cost mean 64.25 pt; direction flipped -65.75 pt; hold ×0.5 79.50 pt, ×2 87.25 pt; 4 chronological folds $ —; long share 0.00. Failed because: n=1 < 20; bootstrap p=None >= 0.05; random-time null p=None >= 0.05.

### H14 DISPLACEMENT continuation on high-volatility days

* **Rule:** H05 events on days whose prior-day realised volatility is above its prior-20-day median. **Direction:** as H05. **Exit:** H=30.
* **Rationale (registered):** momentum persists when volatility is high. **Expected frequency (registered):** ≈ half of H05.
* **Verdict:** REJECTED - did not pass in both samples.
* **2025:** events 53, trades 31; zero-cost mean 19.54 pt; direction flipped -21.04 pt; hold ×0.5 10.54 pt, ×2 23.20 pt; 4 chronological folds $ [153.0, 70.0, 2.5, 893.0]; long share 0.29. Failed because: bootstrap p=0.136 >= 0.05.
* **2026:** events 80, trades 44; zero-cost mean 5.13 pt; direction flipped -6.63 pt; hold ×0.5 -0.91 pt, ×2 15.91 pt; 4 chronological folds $ [-391.0, -0.5, -233.0, 944.0]; long share 0.43. Failed because: bootstrap p=0.426 >= 0.05; random-time null p=0.382 >= 0.05.

## 7. Independent review

See `PHASE_N_REPORT.md` §4. The findings of the independent review, and how each was resolved, are recorded
there.
