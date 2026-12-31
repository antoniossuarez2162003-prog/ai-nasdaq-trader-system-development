# NASDAQ (MNQ) Strategy Research Plan: JARVIS V2 pre-registration of H15–H19

The commit that adds this file is the registration timestamp. It is committed **before** any of H15–H19 is
evaluated on real data. Code: `src/nasdaq_trader/research/hypotheses_jv2.py`, run tool `tools/jv2_mnq_runs.py`,
evaluator `src/nasdaq_trader/research/eventstudy.py` (unchanged from Phase N). Results go to
`docs/nasdaq/NASDAQ_STRATEGY_RESULTS_JV2.md`, which must quote the SHA-256 of this file and of the code. Any rule
change after this commit creates a new ID labelled *post hoc*. A post-hoc hypothesis cannot be called a candidate
on these samples.

## 1. What is already settled and is NOT re-tested

The assignment lists 12 research themes. Six were tested and rejected in Phase N
(`docs/phase_n/PHASE_N_RESULTS.md`). They stay rejected. Retuned versions are not presented as new discoveries.

| Assignment theme | Phase N ID(s) | Phase N verdict |
|---|---|---|
| ICT liquidity sweep and displacement | H03, H05, H11, H13, H14 | REJECTED (H11: 3 and 0 trades) |
| Opening-range breakout | H07 | REJECTED |
| Session-specific momentum | H02, H10 | REJECTED (H02 passed 2025 only) |
| Volatility expansion | H12, H14 | REJECTED |
| Volatility contraction | H12, H13 | REJECTED |
| Mean-reversion regimes | H06, H08 | REJECTED |

v2.0 strategies (V5B, V5C, ICT_MTF and the 12-strategy library) are rejected as well. ICT_MTF's apparent DEV result
came from an end-of-data mark (`docs/phase_n/ICT_MTF_WEAKNESSES.md`).

The other six themes are registered below. One of them, "time-of-day and weekday effects", is **not** registered
as a hypothesis. With about 115 RTH days, 7 hours × 5 weekdays gives about 35 cells of 3 to 23 days each. Cells
that small cannot support inference, and choosing among them is a textbook multiple-testing trap. Time-of-day and
weekday are therefore reported only as **descriptive breakdowns** of H15–H19 trades (`breakdown` in the run
tool). They cannot create a verdict.

## 2. Data

Same samples as Phase N (`docs/phase_n/HYPOTHESIS_REGISTRY.md` §2, `data/registry.py`):

| Sample | Contract | File | Window (UTC, end exclusive) |
|---|---|---|---|
| N_SAMPLE_2025 | MNQU25 | `OOS_DATA/MNQ_SEP25_2025_06_TO_09.txt` | 2025-06-12 22:00 → 2025-09-11 00:00 |
| N_SAMPLE_2026 | MNQZ26 | `OOS_DATA/MNQ_DEC26_2026_09_TO_11.txt` | 2026-09-10 22:00 → 2026-11-21 00:00 |

* **Locked holdout:** 2026-11-22 → 2026-12-18. It stays locked (`data/registry.guard`). It is not read.
* **Prior exposure (disclosed):** both samples were used in v2.0 (15 strategies, including FVG_RETRACEMENT, MSS
  and TREND_CONTINUATION) and in Phase N (16 event studies). The samples are **not pristine**. FVG and order-block
  ideas were seen on these samples in v2.0. The MNQU25 provenance is a NinjaTrader export whose upstream source
  was never independently verified (Master Audit, DATA-07). The best possible verdict here is therefore
  **"candidate for a prospective forward paper test"**. It is never "validated" or "profitable".
* No new data is bought or downloaded (€0).

## 3. Method (identical to Phase N §3)

* **Decision** at a 1-minute bar close, using data up to that close only. Every detector is tested for prefix
  invariance (`tests/test_hypotheses_jv2.py`).
* **Entry:** market at the next bar's open, at most 5 minutes later and in the same trading date.
* **Exit:** market at the close of the last bar at or before the exit time. Positions are flat by the end of the
  trading date.
* **Stop:** none during evaluation. The question is directional over a fixed horizon, so there are no exit
  parameters to fit. Any candidate needs a separately pre-registered stop and target design before paper trading.
* **Sizing:** 1 MNQ contract ($2 per point). One position at a time; an overlapping event is skipped.
* **Costs per round trip:** BASE 1.5 pt ($1 per side commission, 1 tick of slippage each way). STRESS 2.5 pt
  ($1.50 per side, 2 ticks each way). ZERO cost is reported for diagnosis only.
* **Inference:**
  * one-sided day-block bootstrap (10,000 resamples);
  * random-time null (2,000 runs, same 30-minute ET bucket, same direction and holding time);
  * Holm adjustment across H15–H19 within each sample.
* **Pass rule in a sample:** n ≥ 20, mean net > 0 under BASE and STRESS, bootstrap p < 0.05, null p < 0.05.
* **Verdict CANDIDATE:** passes in **both** samples **and** Holm-adjusted bootstrap p < 0.05 in both samples.
  Otherwise **REJECTED**. Under independence, the family-wise false-pass rate is at most 5 × 0.05² ≈ 1.25 %.
* **Regime and session analysis:** descriptive breakdowns of net points by ET hour, weekday and prior-day
  volatility (above or below its 20-day median). Descriptive only.
* No machine learning. No parameter is tuned. No stage may be skipped: registration → commit → run → results
  doc → independent review (§6).

## 4. Registered hypotheses

ET times are bar-OPEN minutes. "5M" bars come from the existing session-anchored resampler (complete bars only).
"Median range" is the median 5M high−low of the prior 48 complete 5M bars.

| ID | Name | Entry rule (fixed constants) | Direction | Exit | Session | Regime | Rationale | Expected frequency |
|---|---|---|---|---|---|---|---|---|
| H15 | FVG_CONTINUATION_5M | A bullish 5M FVG (low[i] − high[i−2] ≥ 0.15 × median range; three contiguous 5M bars) completes 09:40–14:30 ET. In the next 60 minutes, and before 15:00, the first 1M bar that trades into the gap (low ≤ gap top) while closing above the gap bottom triggers the event. If a 1M close falls below the gap bottom first, there is no event. Bearish is the mirror image. | with the gap | H = 30 | 09:40–15:00 | any | ICT claim: price retests the imbalance and continues | ≈ 2–4/day |
| H16 | FVG_INVERSION_5M | Same FVGs. The first 1M close through the far edge (below the bottom of a bullish gap, above the top of a bearish one) within 60 minutes and before 15:00 triggers the event. | against the gap | H = 30 | 09:40–15:00 | any | "IFVG": a failed imbalance flips | ≈ 1–3/day |
| H17 | ORDER_BLOCK_REACTION | A 5M bar with range ≥ 2 × median range and body ≥ 60 % of range closes 09:40–14:00. The bar before it must be the opposite colour; that bar is the order block. Within 120 minutes and before 15:00, the first 1M bar that trades into the block and closes at or above the block bottom (bullish) or at or below the block top (bearish) triggers the event. A close through the block first means no event. | with the displacement | H = 30 | 09:40–15:00 | any | ICT claim: institutions defend the order block | ≈ 0.3–1/day |
| H18 | MTF_CONFLUENCE | At 10:30, 11:30, 13:30 and 14:30 ET (closes of the 10:29 / 11:29 / 13:29 / 14:29 bars): the sign of (last complete 15M close − its EMA20), (last complete 1H close − its EMA20) and (price − RTH open) are all equal and non-zero. Each needs at least 20 earlier bars of its timeframe. | the common sign | H = 60 | RTH | trend-aligned only | Multi-timeframe confluence filters noise | ≈ 1–3/day |
| H19 | DAILY_TREND_REGIME | At 09:45 ET (close of the 09:44 bar): long if the prior RTH close is above the mean of the 20 prior full-RTH closes **and** the prior 5-day RTH return is positive. Short if both are negative. Otherwise no trade. | the regime sign | 15:55 ET (fixed: decision + 370 min) | RTH | trend regime defines the side | Daily time-series momentum | ≤ 1/day, about 30–45 days per sample |

* **Sample-size warning:** H19 needs 20 prior full days. With about one day of warm-up in each file, it starts
  about four weeks into each sample and may fall below 20 trades. That counts as a failure, as stated in advance.
* H15 and H16 use the same FVG set. For a given gap, at most one of the two events can happen first. They are
  still not independent hypotheses; Holm treats them as separate tests.
* Sizing for any later paper test: 1 MNQ micro, through the existing deterministic risk engine
  (`risk/engine.py`) and the account risk caps. The research does not change that.

## 5. Interpretation in advance

* Failing in either sample → REJECTED. There will be no rescue by subgroup, hour, weekday or regime.
* Passing both but not Holm → REJECTED (multiple testing).
* CANDIDATE → it needs **new** data first: a prospective forward paper record on contracts after the holdout,
  collected by the forward-capture pipeline (`docs/phase_o/FORWARD_DATA_INTAKE.md`), with a pre-registered stop
  design. The locked holdout is never used for this.

## 6. Independent review

After the run, an independent review (a separate pass by a reviewer that did not write the detectors) checks:
registration commit before the run timestamp, code hashes, holdout untouched, pass-rule arithmetic, and that no
post-hoc changes were made. It can reject the results. Recorded in `docs/nasdaq/NASDAQ_STRATEGY_READINESS.md`.
