# Phase N — Hypothesis Registry (pre-registration)

This file is committed **before** any Phase N hypothesis is evaluated on real data. The git commit that adds
it is the registration timestamp. Results are recorded in `PHASE_N_RESULTS.md` and must quote the SHA-256 of
this file and of the code (`replication_results.json → code_sha256`). Any change to a rule after that point
creates a **new** hypothesis ID, labelled *post hoc*. A post-hoc hypothesis can never be called promising on
Phase N data; it needs new data.

## 1. Question

Is there a robust, cost-surviving, intraday MNQ effect in the available genuine data, or does the evidence not
support one? The goal is to **reject** bad hypotheses cheaply and to find any that deserve a prospective test.
It is not to make any strategy profitable.

## 2. Data (see `PHASE_N_PLAN.md` §2 and `DATA_INTEGRITY_PHASE_N.md`)

| Sample | Dataset | Window (UTC, end exclusive) | RTH days | Character |
|---|---|---|---|---|
| N_SAMPLE_2025 | MNQU25, `OOS_DATA/MNQ_SEP25_2025_06_TO_09.txt` | 2025-06-12 22:00 → 2025-09-11 00:00 | ≈ 63 | calm uptrend, low volatility |
| N_SAMPLE_2026 | MNQZ26, `OOS_DATA/MNQ_DEC26_2026_09_TO_11.txt` | 2026-09-10 22:00 → 2026-11-21 00:00 | ≈ 52 | sell-off (−21 % peak to trough), high volatility |

* Both files are single-contract 1-minute MNQ exports. Neither crosses a roll, so no back-adjustment is needed.
* Detectors receive up to 40 days of earlier bars from the same file as warm-up. In practice there is about
  one day, because both files start just before their windows. Events and trades outside the window are discarded.
* **Quarantine:** 2026-11-22 → 2026-12-18 (the evaluated holdout) is locked permanently
  (`data/registry.guard`). No Phase N research reads it.
* **Disclosure, prior exposure:** both samples were used in v2.0 for 15 library strategies (STRATEGY_RESULTS.md
  §2, §6). Related prior results include LIQ_SWEEP_REVERSAL (DEV +$1,252, 2025 −$1,122), ORB (2025 +$408, 24
  trades), VWAP_MEAN_REVERSION, MOMENTUM and VOLATILITY_EXPANSION. The definitions below are new and fixed (fixed
  holding times, no stops or targets), but the samples are **not pristine**. That is one more reason a
  replicated result still needs a prospective forward test (§7).

## 3. Evaluation method (identical for every hypothesis)

Code: `src/nasdaq_trader/research/eventstudy.py`, `hypotheses.py`, stage `replicate` in `tools/phase_n_runs.py`.

* **Decision** at the close of a 1-minute bar, using only data up to that close. Every detector is tested for
  prefix invariance (`tests/test_phase_n.py`).
* **Entry:** market order at the next bar's open. **Exit:** market order at the close of the last bar at or
  before the hypothesis' exit time. Positions are flattened at the end of the CME trading date, except for H01.
  There are no stops or targets, so there are no exit parameters to fit.
* **One position at a time:** an event that would overlap an open trade is skipped.
* **Costs per round trip:**

  | Model | Commission per side | Entry slippage | Exit slippage | Total |
  |---|---|---|---|---|
  | BASE | $1.00 | 1 tick | 1 tick | 1.5 pt ($3.00) |
  | STRESS | $1.50 | 2 ticks | 2 ticks | 2.5 pt ($5.00) |

  ZERO-cost results are reported for diagnosis only.
* **Primary metric:** mean net points per trade under BASE costs.
* **Inference:**
  * one-sided trading-day block bootstrap p-value for mean > 0 (10,000 resamples);
  * a **random-time null** with 2,000 runs: each trade's decision bar is redrawn from the same 30-minute ET
    time-of-day bucket in the same sample, keeping its direction and holding time. It asks whether the event's
    timing beats time-of-day drift plus the sample's trend;
  * t-test, 95 % CI, minimum detectable effect at 80 % power, profit factor, max drawdown, 4 chronological
    folds, results with the direction flipped, and holding time ×0.5 and ×2 (descriptive only).
* **Pass rule in one sample:** all of the following must hold.
  * n ≥ 20 trades
  * mean net > 0 under BASE **and** under STRESS
  * bootstrap p < 0.05
  * random-time null p < 0.05
* **Verdict:** **PROMISING** only if the hypothesis passes in **both** samples (replication across two years
  and two opposite regimes). Otherwise **REJECTED**.
  * Under independence, a false pass needs a false positive in both samples: at most 0.05² = 0.0025 per
    hypothesis, and at most 16 × 0.0025 = 4 % for the whole registry (Bonferroni).
  * Holm-adjusted p-values within each sample are reported as well.
* **Benchmarks** (B1, B2) are evaluated the same way and reported as reference points, not as candidates.
* **Insufficient data:** fewer than 20 trades in a sample counts as a failure in that sample. The registry
  states expected frequencies in advance so this is not a surprise.

## 4. Registered hypotheses and benchmarks

ET times refer to bar **open** minutes. "Levels" means PDH/PDL (prior RTH high/low, only if that day had a full
RTH session) and ONH/ONL (high/low from 18:00 ET to 09:29 ET). A level is *untouched* if price has not traded
through it earlier in the trading date (for ON levels: not in 09:30–09:34). H = holding time.

| ID | Name | Rule (fixed constants) | Direction | Exit | Rationale | Expected frequency |
|---|---|---|---|---|---|---|
| B1 | RTH_LONG | decide 09:30 (close of the 09:29 bar) | long | 16:00 | buy-and-hold over the cash session | 1/day |
| B2 | MOM30 | at 10:00, 10:30 … 15:00: sign of the last 30 minutes | with | H=30 | simplest intraday momentum benchmark | 11/day |
| H01 | OVERNIGHT_LONG | decide at 16:00 | long | next weekday 09:30 (held over the halt and weekends) | overnight drift (Cooper-Cliff-Gulen 2008; Lou-Polk-Skouras 2019) | 1/day |
| H02 | INTRADAY_MOMENTUM | r = close 10:00 vs prior RTH close; decide 15:30 | sign(r) | 16:00 | first half hour predicts last half hour (Gao-Han-Li-Zhou 2018) | 1/day |
| H03 | SWEEP_REVERSAL | 09:35–15:00: first trade ≥ 1 tick beyond an untouched level, close back inside within 5 bars | against the sweep | H=30 | ICT/SMC premise: stop runs reverse | ≈ 0.5–1/day |
| H04 | BREAK_AND_HOLD | 09:35–15:00: first close ≥ 2 ticks beyond an untouched level, next 5 closes stay beyond | with the break | H=30 | the opposite claim: real breaks continue | ≈ 0.3–0.7/day |
| H05 | DISPLACEMENT_5M | 5-minute bar range ≥ 2.5 × median of the prior 48 bars, body ≥ 70 % of range, closing 09:40–15:00 | bar direction | H=30 | displacement / momentum ignition | ≈ 1/day |
| H06 | VWAP_EXTENSION_FADE | 10:30–15:00: close − RTH VWAP beyond ±0.25 × median prior-20-day RTH range; first per side per day | toward VWAP | H=30 | intraday mean reversion to VWAP | ≈ 0.5/day |
| H07 | OPENING_RANGE_BREAKOUT | OR = 09:30–09:44; first close outside it 09:45–10:59 | with the break | 15:55 | classic ORB (Crabel; Zarattini-Aziz 2023) | ≈ 0.9/day |
| H08 | GAP_FADE | gap = 09:30 open − prior RTH close, \|gap\| ≥ 0.25 %; decide at 09:31 | against the gap | 10:30 | opening gaps partially fill | ≈ 0.5/day |
| H09 | RELATIVE_VOLUME_SURGE | 09:45–15:29: volume ≥ 4 × median of the same minute over the prior 10 days, body ≥ 50 % of range | bar direction | H=15 | informed flow continues | ≈ 0.5–2/day |
| H10 | LONDON_TO_NY | sign of London return 02:00→07:00; decide 09:30 | with | H=120 | session hand-off of order flow | 1/day |
| H11 | SMC_COMPOSITE | after an H03 sweep: within 15 bars a 1-minute displacement (body ≥ 2 × ATR14) in the reversal direction, then a close through the latest confirmed 1-minute swing (strength 2) | reversal | H=30 | ICT/SMC combination: liquidity + displacement + structure shift | low (may be < 20) |
| H12 | VOLATILITY_SQUEEZE_BREAKOUT | 5-minute Bollinger(20, 2) bandwidth at a 100-bar low arms; first close outside the bands within 12 bars, 09:40–15:00 | with | H=60 | volatility compression precedes expansion | ≈ 0.5/day |
| H13 | SWEEP_REVERSAL_LOW_VOL | H03 events on days whose prior-day RTH realised volatility is below its prior-20-day median | as H03 | H=30 | stop runs reverse in calm, range-bound conditions | ≈ half of H03 |
| H14 | DISPLACEMENT_HIGH_VOL | H05 events on days whose prior-day realised volatility is above its prior-20-day median | as H05 | H=30 | momentum persists when volatility is high | ≈ half of H05 |

Notes:
* The 20-day-median conditions (H06, H13, H14) need 10 earlier days, so they start about two weeks into each
  sample. H09 needs 5 earlier days.
* No hypothesis uses machine learning. None has a parameter that will be tuned.

## 5. Diagnostics that are not hypotheses

These run after registration. They explain failures and inform future registrations. They are not
candidates and cannot produce a "promising" verdict.

* **`failure`:** decomposes the existing V5B, V5C and ICT_MTF trades (DEV, VAL and 2025; never the holdout)
  into gross P&L, costs, win rate versus break-even, exit reasons, sessions and MFE. It also re-simulates
  counterfactuals with the same exits:
  * random entries in the same time-of-day bucket (200 runs);
  * the same entries with the direction flipped;
  * entries delayed by 1, 3 and 5 bars;
  * stops widened by 2, 4 and 8 ticks;
  * the share of stopped trades whose target was reached within 4 hours.
* **`ict`:** ICT_MTF building blocks tested on their own:
  * swing confirmation lag;
  * the 5-minute sweep definition (30-minute reversal);
  * 4H/1H bias agreement (next 60 minutes);
  * a 1-minute structure event in the bias direction (next 30 minutes).

## 6. What would change the conclusion

* **PROMISING:** a hypothesis passes in both samples.
* **"No supported edge":** no hypothesis passes in both samples. In that case the minimum detectable effects
  are reported, so that "not detected" is not misread as "proven absent".

## 7. After Phase N (registered now)

A PROMISING hypothesis is frozen by its code hash and evaluated **once** on genuine MNQ data recorded after
2026-12-18. The evaluation needs at least max(100 trades, the n required for 80 % power at half the pooled
Phase N effect). It must pass the same rule. Until then it may not be called an edge and may not trade. The
forward data must be exported from the user's NinjaTrader; this is a blocker recorded in `PHASE_N_PLAN.md`.
