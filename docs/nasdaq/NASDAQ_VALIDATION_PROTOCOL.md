# NASDAQ (MNQ) Validation Protocol (Phase I)

This protocol applies to every MNQ hypothesis from JARVIS V2 onwards. It extends the Phase N protocol
(`docs/phase_n/HYPOTHESIS_REGISTRY.md` §3) and the v2.0 pre-registration (`docs/PREREGISTRATION.md`).

## 1. Fixed rules

1. **The previous 14 rejected hypotheses (H01–H14) stay rejected,** and so do H15–H19. A retuned variant of any of
   them gets a new ID, is labelled as a variant of its parent, and must be tested on new data only.
2. **The final holdout 2026-11-22 → 2026-12-18 is permanently locked.**
   * `data/registry.guard` raises `QuarantineError` for any research read.
   * `tests/test_quarantine.py` and `tests/test_holdout_warmup.py` enforce this.
   * The JV2 reviewer checks every trade against it.
3. **No tuning on consumed data.** N_SAMPLE_2025, N_SAMPLE_2026, DEV, VAL and EXPLORATORY_2025 have all been
   used. Any new parameter choice is made **before** seeing data the hypothesis has not been evaluated on.
4. Registration is committed and pushed before the first run. The results quote the code hashes, and the reviewer
   compares them with the registration commit.

## 2. Pipeline stages (none may be skipped)

| # | Stage | Tool | Gate |
|---|---|---|---|
| 1 | Data integrity | `phase_n_runs.py integrity`, `data/validation.py` | no unhandled gaps; tick grid; no roll inside a sample; provenance class recorded |
| 2 | Registration | `docs/nasdaq/*RESEARCH_PLAN*.md` + detector code + prefix-invariance test | committed before the run |
| 3 | In-sample / out-of-sample | two independent samples (discovery, confirmation) | pass in both |
| 4 | Costs | BASE 1.5 pt, STRESS 2.5 pt per round trip, ZERO for diagnosis | mean > 0 under BASE **and** STRESS |
| 5 | Inference | day-block bootstrap, random-time null, t-test, MDE | p < 0.05 for both |
| 6 | Multiple testing | Holm within each sample across the family | Holm p < 0.05 in both samples |
| 7 | Robustness (descriptive) | direction flipped, holding time ×0.5 and ×2, four chronological folds | reported; a fragile result is flagged |
| 8 | Regime and session analysis (descriptive) | breakdown by ET hour, weekday and volatility regime | never used to rescue a failure |
| 9 | Monte Carlo (strategy level, if a candidate gets stops) | `stats/montecarlo.py` | drawdown distribution inside the account limits |
| 10 | Walk-forward (strategy level, if parameters exist) | `research/runner.py` (walk-forward folds) | positive share of folds ≥ the pre-registered value |
| 11 | Independent review | `tools/jv2_mnq_review.py` (deterministic) | must not reject |
| 12 | Forward paper test | paper trader on **new** contracts, through the risk engine | pre-registered duration and criteria |

The best verdict before stage 12 is **CANDIDATE**. Only stage 12 can produce **PAPER-VALIDATED**. No stage produces
"live ready". Live trading is prohibited.

## 3. Free and lawful exact-contract MNQ data (from Phase O; €0)

| Source | Usable? | Notes |
|---|---|---|
| Forward capture of individual MNQ contracts from an already-authorised, no-cost platform feed, exported to the manifest intake (`data/multicontract.py`, `docs/phase_o/FORWARD_DATA_INTAKE.md`) | **Yes, the only path to new evidence** | Needs the user to export. Contract identity and SHA-256 go in a manifest. |
| Existing MNQU25 / MNQZ26 files | consumed | exploratory or confirmation only |
| Yahoo MNQ=F | no | continuous, roll-unverified; an anomalous candle was found |
| MarketParquet free sample | format research only | ratio-adjusted continuous series |
| Barchart, FinzData free tiers | no | daily bars only |
| Databento credit, FirstRateData, Portara | no | metered or paid; outside the €0 rule |

There is **no free, multi-year, individual-contract 1-minute MNQ archive** (Phase O §7). Statistical power will grow
only as forward data accumulates. That is roughly 21 RTH days a month, so detecting a 5-point effect at the
observed standard deviation needs several months.

## 4. Metrics reported (Phase J)

Per hypothesis and sample:
* n, trading days;
* mean, median and SD of net points; hit rate; profit factor; total $; max drawdown $;
* 95 % bootstrap CI; t-statistic; MDE at 80 % power;
* long share; fold results;
* BASE, STRESS and ZERO means;
* bootstrap p, null p, Holm p.

At strategy level, add expectancy in R, average win and loss, the consecutive-loss distribution, time in market,
and compliance with the account rules.
