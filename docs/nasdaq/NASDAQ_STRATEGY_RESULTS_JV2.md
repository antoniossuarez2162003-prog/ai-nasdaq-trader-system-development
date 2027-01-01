# NASDAQ (MNQ) JARVIS V2 Results: H15–H19

**Verdict: all five pre-registered hypotheses are REJECTED.** None passed the rule in either sample, so the
question of passing in both samples never arises. Nothing advances to a forward paper test. No result here is
a profitability claim.

## 1. Provenance

| Item | Value |
|---|---|
| Registration commit | `60c138a`, 2026-12-31 17:53:52 UTC (pushed before the run) |
| Run | Windows data machine, results written 2026-12-31 17:55:10 UTC, 17.3 s, exit 0 |
| Run tool | `tools/jv2_mnq_runs.py` |
| Code and plan hashes (recorded in the results; equal to the registration commit) | `hypotheses_jv2.py` b5769918…f2cd168; `eventstudy.py` 14aa1511…048ae2f2b; `NASDAQ_STRATEGY_RESEARCH_PLAN.md` c904a0db…eabf4752106; `jv2_mnq_runs.py` 58c94a77…f9df53 |
| Results file | `jv2_results.json`, SHA-256 `ce6293ad4ccf9d4542c1419f0726e916dde926c661ea89b09dc9763d9ef6670f`, 33,245 bytes, plus 10 trade CSVs. Kept on the data machine (`NASDAQ_JV2/runs/jv2_20261231/`) and on the USB backup. |
| N_SAMPLE_2025 data | MNQU25 file, SHA-256 f8ecc465…ef9dd05, 88,808 bars in frame |
| N_SAMPLE_2026 data | MNQZ26 file, SHA-256 70e497bc…ff2039f, 71,582 bars in frame |
| Locked holdout | not read. The reviewer checked that no decision or exit falls in 2026-11-22 → 12-18. |
| Independent review | `tools/jv2_mnq_review.py` (commit `91ba509`): 6/6 checks passed, run **accepted as valid evidence** (§4) |

## 2. Results (BASE costs 1.5 pt per round trip; mean in points per trade, 1 MNQ = $2 per point)

| ID | Sample | Events | Trades | Mean net | Mean STRESS | Mean zero cost | Hit % | PF | Total $ | 95 % CI mean | MDE 80 % | p boot | p null | p Holm | Pass |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| H15 FVG continuation | 2025 | 344 | 221 | −0.94 | −1.94 | +0.56 | 48.0 | 0.94 | −417 | [−5.9, 4.4] | 6.8 | 0.625 | 0.311 | 1.00 | no |
| H15 | 2026 | 326 | 210 | −2.34 | −3.34 | −0.84 | 52.4 | 0.93 | −982 | [−13.3, 8.9] | 15.8 | 0.658 | 0.515 | 1.00 | no |
| H16 FVG inversion | 2025 | 261 | 184 | −0.26 | −1.26 | +1.24 | 52.2 | 0.98 | −97 | [−6.3, 5.6] | 7.8 | 0.540 | 0.424 | 1.00 | no |
| H16 | 2026 | 227 | 154 | −9.19 | −10.19 | −7.69 | 49.4 | 0.76 | −2,830 | [−32.0, 8.8] | 21.9 | 0.816 | 0.868 | 1.00 | no |
| H17 order-block reaction | 2025 | 111 | 82 | −4.73 | −5.73 | −3.23 | 37.8 | 0.75 | −775 | [−15.7, 6.2] | 14.2 | 0.806 | 0.765 | 1.00 | no |
| H17 | 2026 | 80 | 58 | −32.88 | −33.88 | −31.38 | 43.1 | 0.49 | −3,814 | [−68.8, 3.0] | 45.8 | 0.964 | 0.983 | 1.00 | no |
| H18 MTF confluence | 2025 | 181 | 181 | −1.06 | −2.06 | +0.44 | 49.2 | 0.93 | −383 | [−7.6, 5.0] | 7.9 | 0.636 | 0.435 | 1.00 | no |
| H18 | 2026 | 139 | 139 | +10.83 | +9.83 | +12.33 | 51.1 | 1.34 | +3,009.50 | [−7.7, 29.6] | 21.7 | 0.128 | 0.081 | 0.51 | no |
| H19 daily trend regime | 2025 | 0 | 0 | — | — | — | — | — | — | — | — | — | — | 1.00 | no (n < 20) |
| H19 | 2026 | 26 | 26 | +114.51 | +113.51 | +116.01 | 53.8 | 2.25 | +5,954.50 | [−33.1, 273.3] | 200.1 | 0.075 | 0.160 | 0.38 | no |

Fewer trades than events: overlapping events are skipped (one position at a time), and stale entries are dropped.

## 3. Interpretation

* **H15, H16 and H17 (ICT FVG and order-block ideas):** negative after costs in both samples. Before costs, H15 and H16 are
  within about ±1.3 points of zero in 2025. H17 is negative even before costs, and all three are negative before
  costs in 2026. The random-time null p values (0.31 to 0.98)
  say the event timing carries no information beyond time-of-day drift. This adds to the Phase N rejection of
  the sweep and displacement ideas. Under this protocol, none of the tested ICT/SMC constructs shows an edge on
  MNQ.
* **H18 (multi-timeframe confluence):** positive in the 2026 sell-off (+10.8 points, not significant: p 0.128,
  null 0.081), negative in 2025. This is the same regime-dependence pattern as Phase N's H02, H04 and H14. It is
  rejected.
* **H19 (daily trend regime):**
  * 2026: 26 trades, 88 % short, during a −21 % sell-off. It made +114.5 points per trade, but the 95 % CI
    includes zero (bootstrap p 0.075, null 0.160). The minimum detectable effect is 200 points, so 26 trades
    cannot distinguish an edge from riding one trend.
  * 2025: **0 events**. A diagnostic after the run (`h19_diag.py`, which changes nothing) found the cause. The
    2025 file contains bar rows dated on weekend and holiday trading dates, such as 2025-06-15, 07-19 and 08-09.
    Those 17 trading dates have no RTH session. H19's 20-day mean needs 20 *consecutive* full-RTH days in its
    day table, and those rows break every window. This is a detector design defect: it should skip non-RTH
    dates rather than treat them as missing days.
  * The defect **does not change the verdict**. H19 also fails on its own in 2026. Any corrected version would
    be post hoc on these samples, so it could not become a candidate here. A corrected definition may be
    registered only for new forward data.
* **Descriptive breakdowns:**
  * By ET hour and weekday: recorded in `jv2_results.json`. They are descriptive only and are not used to rescue
    anything.
  * By prior-day volatility: this breakdown is **not usable**. Every trade was labelled UNKNOWN, because the run
    tool looks up the day table with the trade file's integer trading date (days since 1970, for example 20734)
    while the table uses timestamps as keys. This was checked in the trade file. Fixing it would
    change the registered tool, so the fix is deferred to the next registration.
* **Costs:** STRESS is exactly 1 point per trade worse than BASE, as pre-registered. For H15, H16 and H18 in
  2025, the zero-cost mean is slightly positive (+0.4 to +1.2 points). Realistic costs remove that.

## 4. Independent review (Phase K)

The review ran `tools/jv2_mnq_review.py <run> 60c138a` on the data machine. It is a deterministic reviewer,
separate from the run tool, and it can only reject. Its output file is `independent_review.json`, which is
write-once (SHA-256 `2f5e5f6832fba28c249aa945f73f514fdc058613147f991e78705399f628b82d`).

| Check | Result |
|---|---|
| Registration committed before the results were written | PASS (17:53:52 UTC < 17:55:10 UTC; the clocks are on different machines and the gap is 78 s) |
| Code and plan hashes equal the registration commit | PASS |
| All trades inside their sample windows, none touching the holdout | PASS |
| n, BASE mean and STRESS mean recomputed from the trade files | PASS |
| Pass flags and verdicts follow the pre-registered rule | PASS |
| No unearned CANDIDATE | PASS |

The reviewer's own negative test, run before it was used: a trade exit moved into the holdout produced **RUN
REJECTED**, exit code 2.

The review also recorded these defects: the H19 2025 non-RTH-dates problem and the unusable volatility breakdown.
Neither affects any verdict.

## 5. What this means for the department

* MNQ has no strategy with evidence of an edge. Paper trading of any MNQ *strategy* stays off as an edge claim.
  The existing paper infrastructure can still record forward data and benchmarks.
* Every new MNQ idea needs **new data** (forward capture of contracts after the holdout) and its own
  registration. These samples are exhausted for discovery.

---

## Addendum, 2027-01-01 (Phase Q4)

The text above is preserved as written. Both recorded defects have been investigated on the real data, without
changing H19, the run tool or the published results (hash `ce6293ad…`, verified before and after). The full
account is in `docs/nasdaq/NASDAQ_JV2_DEFECTS_ROOT_CAUSE.md`.

* **H19, 2025:** the cause is H19's handling of non-full-RTH dates (strategy logic), triggered by the 2025 file's
  calendar. It is not warm-up. The 17 partial dates are 4 exchange holidays and early closes, 11 stray weekend bars
  in the export, and the 2 partial first and last file days. The diagnosis above ("weekend and holiday trading
  dates") was right but incomplete.
* **Volatility breakdown:** fixed in a new library function. The corrected, descriptive-only labels were computed
  from the preserved trade files. Signs flip between samples, so there is no conditional edge.
* **Reproduction:** the staged MNQ research cycle reproduced this run exactly (10/10 trade files byte-identical),
  and the independent review accepted it again. Verdicts are unchanged: H15–H19 REJECTED.
