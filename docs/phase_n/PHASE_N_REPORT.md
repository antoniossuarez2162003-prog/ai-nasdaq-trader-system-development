# Phase N report: is there a defensible MNQ edge?

## 1. Answer

**The available evidence does not support a defensible MNQ edge.**

* 14 hypotheses were registered in advance. They cover these families:
  * market structure: H03, H04, H11;
  * liquidity sweeps: H03, H11, H13;
  * displacement: H05, H11, H14;
  * volatility: H12, H13, H14;
  * volume: H09;
  * session behaviour: H01, H02, H07, H08, H10;
  * mean reversion: H06.
* They were compared against 2 simple benchmarks, using costs, fixed exits and two kinds of null test.
* **None passed in both genuine MNQ samples**, which are two different years and opposite regimes.
* The single one-sample pass (H02, 2025) does not survive a multiple-testing correction, and it lost money in
  the other sample.
* The existing strategies failed for identifiable reasons:
  * **EMA_V5B / V5C:** expectancy before costs is smaller than MNQ costs. Their entries beat random entries
    only on the split they were selected on.
  * **ICT_MTF:** entries are indistinguishable from random entries with the same direction and stops. Where
    it made money, the result came from trade geometry and the sample's trend, not from its direction choice:
    in 2025 the mirror-image trades do better.

**This is not proof that no edge exists.** With about 115 trading days of genuine MNQ data, smaller effects
could not be detected reliably. The detection limit at 80 % power depends on the hypothesis:

* pooled, about 8–17 pt per trade for the best-powered ones (H09, H02, H06) and 20–60 pt for most others;
* but the rule needs a pass in each sample, and an effect of that pooled size would pass both only about a
  third of the time. Only effects of roughly 10–40 pt or more per trade, depending on the test, are reasonably
  ruled out;
* see `PHASE_N_RESULTS.md` §4. The defensible
statement is: *no edge large enough to beat realistic costs and to replicate across two regimes was found.*

**Nothing in Phase N was traded or connected to a broker.** The system stays simulation-only and is **not**
ready for live use.

## 2. What was done, against the brief

| # | Brief | Done | Where |
|---|---|---|---|
| 1 | Preserve results, sources, commits, baselines | Tag `v2.0-final`. Originals 337/337 unchanged. New work only in `unified_trader/`. Every patch backed up (`work/patch_backup_*`). | `PHASE_N_PLAN.md` §1 |
| 2 | Keep the final holdout locked | Research loads drop every bar in 2026-11-22 → 12-18 and then pass `registry.guard`, which raises on any such bar. The only exemption is DATA_INTEGRITY (price comparison, logged twice), whose `data05` stage read raw NQ1/Yahoo files directly, including Yahoo MNQ=F up to 12-21. The holdout trade lists were read only to measure the roll impact, never to shape a hypothesis. | `test_quarantine.py`; `quarantine_exemptions.jsonl` |
| 3 | DATA-05 and a reliable genuine MNQ dataset | Confirmed across 4 sources: the proxy = raw NQ1, which rolled Z26→H27 unadjusted at 2026-12-14 23:01 UTC (+272.6 pt spread). Phase N uses only the 2 genuine single-contract MNQ files, which contain no roll. A longer roll-adjusted history needs data the project does not have (BLK-1). | `DATA05_ROLL_INVESTIGATION.md` |
| 4 | Timestamps, sessions, regimes | Bar-close convention verified with the 09:30 volume fingerprint, including across the DST change. Holidays match the CME calendar. Stray prints are listed. Regimes are characterised: 2025 is a calm up-drift, 2026 a high-volatility −14.5 % decline. | `DATA_INTEGRITY_PHASE_N.md` |
| 5 | Why the existing strategies failed | Cost decomposition, random-entry controls, flipped direction, entry delays, stop buffers. | `FAILURE_ANALYSIS.md` |
| 6 | ICT_MTF weaknesses | 12 weaknesses (W1–W12) from code review, plus component tests of swing lag, sweeps, bias and the 1M trigger. | `ICT_MTF_WEAKNESSES.md` |
| 7–8 | Different hypotheses; combinations of structure, liquidity, displacement, volatility, volume, session | H01–H14, including the composites H11, H13 and H14. | `HYPOTHESIS_REGISTRY.md` §4 |
| 9 | Compare with simple benchmarks | B1 (RTH long) and B2 (30-minute momentum) evaluated identically, plus a random-time null for every hypothesis. | `PHASE_N_RESULTS.md` §3 |
| 10 | Register before testing | Commit `2b4f216` came before any real-data evaluation. The evaluated code hashes equal the registered ones. | `PHASE_N_RESULTS.md` §1 |
| — | Per-experiment record | Hypothesis, data, period, rules, execution, costs, n, expectancy, PF, drawdown, uncertainty, failure reasons, independent review. | `PHASE_N_RESULTS.md` §2–§6; §4 here |

No machine learning was used. Nothing was purchased. No data was fabricated: every number in the Phase N
documents comes from the JSON outputs in `reports/phase_n/`.

## 3. Evidence in brief

* **Hypotheses** (`PHASE_N_RESULTS.md` §3):

  | ID | Result |
  |---|---|
  | H02 | Passed 2025 only (Holm p 0.50; 0.24 in the R1 sensitivity run); lost 10.25 pt per trade in 2026 |
  | H01 | Strong in 2025 (bootstrap p 0.006) but negative in 2026. Its null is uninformative by design (§5.1 of the results). |
  | H04, H14 | Positive in 2025 with null p < 0.05, but bootstrap p > 0.05; no effect in 2026 |
  | H09 | Significantly *negative* in 2025 |
  | H03 (sweep reversal of key levels) | Negative in both years (pooled −21.1 pt per trade) |
  | H11, H12, H13 | Too rare to test (≤ 12 trades in total each) |

* **Benchmarks:**
  * B1 tracks each sample's trend.
  * B2 loses in both years.
* **ICT components** (`ICT_MTF_WEAKNESSES.md` §2):
  * The 5M sweep predicts no reversal: −0.39 pt in 2025 and −3.86 pt in 2026, n ≈ 1,400–1,700.
  * The 4H/1H bias and the 1M trigger are positive only in the trending 2026 sample and negative in 2025.

## 4. Independent review

A separate agent reviewed the code, the outputs and the documents read-only after the results were written.
It reran the tests (26 passed), ran a denser look-ahead check (30 random cut points, no violations) and
spot-checked about 50 numbers against the JSON. Its verdict: no issue changes "no hypothesis passes in both
samples", because every 2026 result fails on its mean or has bootstrap p ≥ 0.24.

| # | Severity | Finding | Resolution |
|---|---|---|---|
| R1 | Major | Weekend prints in MNQU25 create phantom trading dates and wipe the previous-day features of nine 2025 Mondays. The integrity page said they had no effect. | **Confirmed** (mechanism in `sessions.trading_date`; reproduced in `tests/test_cleaning.py`). Disclosed as a third post-evaluation problem (`PHASE_N_RESULTS.md` §5.4). Sensitivity run without closed-market bars: 2026 identical; 2025 numbers shift (H02 n 48→57, still passes 2025 only; H08 changes sign). **No verdict changes.** Integrity page corrected. |
| R2 | Note | No look-ahead found in any detector. The shipped prefix test checks only 2 cut points and time/direction. | Accepted. The denser check passed; the shipped test is weak but not wrong. |
| R3 | Major (design) | The random-time null cannot test B1/H01. Its p is not exactly 0.5 because holding time mixes weekdays. H02's null bucket is 15:00–15:29. | Already disclosed (§5.1 of the results); detail added. H01 fails 2026 on its mean anyway. |
| R4 | Minor | "Would have detected 4–17 pt" overstated power: those are pooled MDEs, the rule needs both samples (power about 31–36 %), and the MDE ignores within-day clustering. | **Confirmed** by recomputing from the JSON. Wording corrected here and in results §4. Bootstrap and Holm verified correct. |
| R5 | Note | Low counts of H11, H12, H13 follow from the registered rules, not bugs. | Accepted; matches §5.2–5.3 of the results. |
| R6 | Minor | Event mechanics and costs correct. Edge effects: the last H01 trade per sample is cut at the window end; one H01 exit falls on Labor Day morning; phantom dates entered H09's median window. | Accepted as disclosed limitations; the H09 effect is covered by the R1 sensitivity run. |
| R7 | Minor | The guard cannot fire for research loads because bars are dropped first; `data05` read raw files outside the guard, including MNQ=F to 12-21, and re-marked holdout trades although its docstring says "no strategy result"; `data05`/`integrity` ran before the registration commit, so regime statistics were seen before H13/H14 were registered. | **Confirmed.** Disclosed in results §1, `DATA05_ROLL_INVESTIGATION.md` and §2 above. No strategy was re-run on holdout data. Because MNQ=F prices to 2026-12-21 were looked at, a forward test should use data from **2026-12-22** onward. |
| R8 | Minor | Seven doc misquotes: 65–81 % (VAL V5C is 100 %); "every other session loses" (CLOSE +44.5); "simply the trend" (2025 flipped entries do better); H11/H13 called "negative"; an unsupported "more often than not"; "no week at 09:31"; the DATA-05 sign wording; "t-based" CI. | **All corrected** in the respective documents. |
| R9 | Note | The code hashes cover only 4 files. | Accepted; git diff against `2b4f216` shows no change in `src/` or `tools/`. Stated in results §1. |

The pre-registered code and its outputs were left as they are. The fix for R1 is a separate, tested cleaning
step plus a separately stored sensitivity run, so the registered result and the corrected one can both be
inspected.

## 5. Limitations

* **Short samples.** About 63 + 51 RTH days. The minimum detectable effects are large compared with costs.
* **Provenance.**
  * The MNQU25 file has no source record (audit DATA-06). It passes every integrity check, including the CME
    holiday closures and the opening-volume fingerprint, which supports but does not prove that it is genuine.
  * The MNQZ26 file is the project's own export.
* **Cost model.** Fixed slippage of 1 tick (BASE) or 2 ticks (STRESS) per side. Without tick or bid/ask data
  (BLK-4), real fills around fast markets and swing levels cannot be measured. Real costs could be higher.
* **Three problems were found after evaluation** and disclosed rather than fixed in the registered code:
  * the time-of-day null is uninformative for B1 and H01;
  * H12 almost never triggers;
  * weekend prints removed nine Mondays from the 2025 previous-day features (sensitivity run: no verdict
    changes).

  None changes a verdict.
* **Prior exposure.** The 2026 sample overlaps the v2.0 DEV and VAL splits, which had been seen before (see
  the registry's disclosure). Prior exposure can only inflate apparent performance. It cannot explain a
  failure to find an edge.

## 6. What would change the conclusion, and the next steps

The work is blocked on data, not on code. All blockers are in `PHASE_N_PLAN.md` §4.

1. **BLK-1: a longer genuine MNQ/NQ history.**
   * Years of history, with per-contract files or documented rolls.
   * With 500+ trading days, the MDEs fall by about half or more, and small effects become testable.
   * The pipeline runs unchanged on new data. `data/rollover.py` back-adjusts per-contract files.
   * Source: a NinjaTrader historical export by the user. No purchase is made.
2. **BLK-2: forward MNQ data after 2026-12-18.**
   * This is the only clean out-of-sample test left; the holdout is spent. Because Yahoo MNQ=F prices up to
     2026-12-21 were looked at during DATA-05, the clean forward period starts on **2026-12-22**.
   * Any future candidate must be registered **before** that data is opened, then tested once.
3. **New registrations, for new data only.** Each must be written into a new registry *before* the data is
   seen. Candidates:
   * time-of-day effects (overnight drift; first-half-hour momentum) tested against a day-shuffled or
     sign-randomised null instead of a same-bucket null;
   * a time-of-day-normalised volatility squeeze;
   * ICT ideas rebuilt to the design requirements in `ICT_MTF_WEAKNESSES.md` §4, each benchmarked against a
     plain trend filter.

   These are not claims that they will work. The 2025-only results for H01, H02, H04 and H14 are
   **not** evidence for them. Those results were selected out of 14 tests, and reusing the same samples
   would be snooping.
4. **Until a candidate passes a prospective test**, there is nothing to trade. The risk engine, the paper
   trader and the live-trading lock stay as they are.
