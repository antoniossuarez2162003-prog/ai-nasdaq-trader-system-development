# Monte Carlo report

## Method

* Implementation: `stats/montecarlo.py::simulate`, tested in `tests/test_stats.py`.
* **10,000 runs** per strategy and split, seed 7, 1 contract, `BASE_COSTS` trade P&L.
* Method: **iid bootstrap** of the observed per-trade net P&L, with the horizon equal to the number of trades.
  This models uncertainty in the outcome, not only path order.
  * `shuffle` (path risk only) and `block` (moving-block bootstrap, which keeps short-range dependence) are also
    implemented.
  * `cost_stress` adds extra cost per side.
* **Ruin** means a drawdown of at least **$1,000** from the running peak at any point. That is roughly the size of a
  small prop-firm trailing drawdown for one MNQ contract. P(loss) is P(final P&L < 0).
* Sources: `reports/real/research_<split>.json` (the `monte_carlo` field of each strategy) and
  `reports/real/monte_carlo_summary.json`. The holdout runs were produced after the holdout by
  `tools/post_holdout/mc_summary.py`. They are **descriptive only**; the holdout verdict is the pre-registered rule.

**Limitation.** A bootstrap resamples the trades that were observed. If those trades come from a period with an
apparent edge, the Monte Carlo inherits it. A low P(loss) on DEV is therefore **not** evidence of a future edge;
the holdout and 2025 rows show what happened out of sample.

## DEV (in-sample)

| Strategy | Trades | P(loss) | P(ruin ≥ $1k DD) | Final P&L P5 / P50 / P95 | Max DD P50 / P95 / P99 |
|---|---|---|---|---|---|
| EMA_V5B | 215 | 0.031 | 0.028 | 183 / 1,531 / 2,890 | 487 / 895 / 1,184 |
| EMA_V5C | 61 | 0.005 | 0.000 | 441 / 1,166 / 1,891 | 190 / 354 / 464 |
| ICT_MTF | 64 | 0.295 | **0.965** | −2,946 / 1,596 / 6,660 | 2,098 / 4,344 / 5,749 |
| ICT_MTF_NYAM | 12 | 0.438 | 0.829 | −2,947 / 331 / 4,245 | 1,640 / 3,418 / 4,210 |
| LIQ_SWEEP_REVERSAL | 126 | 0.045 | 0.024 | 42 / 1,247 / 2,530 | 456 / 864 / 1,146 |
| FVG_RETRACEMENT | 52 | 0.628 | 0.045 | −838 / −146 / 603 | 501 / 985 / 1,195 |
| VOLATILITY_EXPANSION | 43 | 0.924 | 0.524 | −1,623 / −796 / 122 | 1,024 / 1,727 / 1,997 |

## VAL (1 week)

| Strategy | Trades | P(loss) | P(ruin) | Final P5 / P50 / P95 | Max DD P50 / P95 / P99 |
|---|---|---|---|---|---|
| EMA_V5B | 38 | 0.264 | 0.0005 | −371 / 231 / 869 | 279 / 580 / 756 |
| EMA_V5C | 12 | 0.367 | 0.000 | −222 / 62 / 385 | 126 / 266 / 328 |
| ICT_MTF | 10 | 0.212 | 0.420 | −1,357 / 1,583 / 5,043 | 888 / 1,997 / 2,513 |
| LIQ_SWEEP_REVERSAL | 6 | 0.729 | 0.000 | −278 / −62 / 310 | 177 / 278 / 298 |

## EXPLORATORY_2025 (out of sample in time; provenance unverified)

| Strategy | Trades | P(loss) | P(ruin) | Final P5 / P50 / P95 | Max DD P50 / P95 / P99 |
|---|---|---|---|---|---|
| EMA_V5B | 446 | 0.776 | 0.597 | −1,803 / −581 / 695 | 1,115 / 2,083 / 2,539 |
| EMA_V5C | 158 | 0.793 | 0.106 | −994 / −344 / 359 | 612 / 1,133 / 1,380 |
| ICT_MTF | 97 | 0.273 | 0.727 | −1,654 / 1,030 / 3,966 | 1,290 / 2,673 / 3,408 |
| ICT_MTF_NYAM | 21 | 0.337 | 0.387 | −1,378 / 537 / 2,722 | 873 / 1,838 / 2,332 |
| LIQ_SWEEP_REVERSAL | 293 | 0.913 | 0.838 | −2,459 / −1,146 / 252 | 1,568 / 2,679 / 3,177 |
| FVG_RETRACEMENT | 80 | 0.887 | 0.110 | −1,038 / −468 / 173 | 647 / 1,123 / 1,342 |
| VOLATILITY_EXPANSION | 87 | 0.374 | 0.007 | −519 / 129 / 806 | 364 / 739 / 958 |
| ORB | 24 | 0.216 | 0.005 | −414 / 401 / 1,233 | 343 / 716 / 927 |

## HOLDOUT (descriptive, after the one-time evaluation)

| Strategy | Trades | P(loss) | P(ruin) | Final P5 / P50 / P95 | Max DD P50 / P95 / P99 |
|---|---|---|---|---|---|
| EMA_V5B | 91 | **0.990** | 0.843 | −2,611 / −1,427 / −388 | 1,579 / 2,702 / 3,213 |
| EMA_V5C | 28 | 0.881 | 0.0003 | −674 / −302 / 134 | 416 / 712 / 831 |
| ICT_MTF | 25 | 0.771 | **0.980** | −5,089 / −1,623 / 2,012 | 2,859 / 5,591 / 6,852 |

## Reading

* **EMA_V5B / V5C.** DEV made them look safe (P(loss) 3% and 0.5%). The 2025 data and the holdout reverse that
  (P(loss) 78–99%). This is the classic in-sample versus out-of-sample gap.
* **ICT_MTF.** P(ruin) is above 40% in every split, and 97–98% on DEV and the holdout. Its trade outcomes are too
  large and too dispersed for a $1,000 drawdown budget on one contract. Even if it had an edge, it would not be
  tradable at that risk budget without a stop cap, which would change the strategy.
* **LIQ_SWEEP_REVERSAL.** It looks robust on DEV (P(ruin) 2.4%) but fails in 2025 (P(loss) 91%, P(ruin) 84%).
* **None of the strategies** has a low P(loss) and a low P(ruin) in more than one independent period.

## Cost stress

Stress costs ($1.50 per side, 2-tick slippage on entry and stop, 1 tick on targets) were run as a full re-simulation,
not a Monte Carlo adjustment. On the holdout they make every candidate worse: V5B −$1,626, V5C −$337.50 and
ICT −$1,633. For DEV and 2025 see the `stress_net` column in `research_<split>.csv` and `STRATEGY_RESULTS.md`.
