# Strategy results

**Verdict: no demonstrated edge.** Three candidates went to the pre-registered, one-time holdout. All three lost money
there, and none met the acceptance rule (`PREREGISTRATION.md` §5 and §8). This file reports every hypothesis,
including the losers, as the assignment requires.

All figures: 1 MNQ contract (`RESEARCH_1LOT`), $2 per point, `BASE_COSTS` unless marked stress ($1.00 per side,
1 tick of entry and of stop slippage, 1-tick trade-through for targets, 1-bar latency). Net is in US dollars, after
costs. Source files are in `reports/real/` (`research_<split>.csv` / `.json`, `trades_<split>_<strategy>.csv`,
`screening.json`, `holdout_results.json`). Splits are defined in `DATA_DICTIONARY.md` §4.

## 1. How the hypotheses were judged

1. Before any v2 run on real data, 16 hypotheses with fixed parameters were registered, along with the screening rule
   and the holdout rule (`PREREGISTRATION.md`, commit f5d40f8).
2. Each strategy ran **alone** through the same risk engine, simulated broker and cost model on DEV (about 9 weeks)
   and on VAL (1 week). Each also ran on EXPLORATORY_2025, which is exploratory only because its provenance is
   unverified.
3. Screening on DEV + VAL picked the holdout candidates. The frozen baselines EMA_V5B and EMA_V5C were always going
   to be sent, as prior hypotheses.
4. The holdout (NQ proxy, 2026-11-22 to 12-17) was evaluated **once**, with the A3 warm-up. A lock file records the
   time of that evaluation.

Multiple testing is controlled with Holm (family-wise) and Benjamini–Hochberg adjustments across each split's
family. The p-values are one-sided bootstrap p-values for "mean net P&L per trade > 0".

## 2. DEV (2026-09-10 22:00 → 11-14, MNQ Dec-26)

| Strategy | Trades | Net | PF | Exp. (R) | Win % | Max DD | Net (stress) | WF + share | p raw | p Holm |
|---|---|---|---|---|---|---|---|---|---|---|
| EMA_V5B | 215 | +1,535.50 | 1.36 | +0.01 | 39.1 | 339.50 | +1,122.50 | 0.80 | 0.033 | 0.49 |
| EMA_V5C | 61 | +1,158.00 | 2.24 | +0.19 | 47.5 | 148.00 | +1,079.50 | 0.80 | 0.004 | 0.069 |
| ICT_MTF | 64 | +1,727.00 | 1.26 | +0.12 | 29.7 | 2,533.50 | +1,518.50 | 0.67 | 0.27 | 1.00 |
| ICT_MTF_NYAM | 12 | +369.00 | 1.13 | +0.09 | 33.3 | 2,571.50 | +351.00 | 0.50 | 0.42 | 1.00 |
| LIQ_SWEEP_REVERSAL | 126 | +1,252.00 | 1.41 | +0.15 | 41.3 | 396.00 | +1,078.00 | 1.00 | 0.050 | 0.71 |
| LIQ_SWEEP_CONTINUATION | 8 | +32.50 | 1.10 | +0.09 | 37.5 | 211.00 | +21.00 | 0.67 | 0.42 | 1.00 |
| FVG_RETRACEMENT | 52 | −135.50 | 0.90 | −0.05 | 34.6 | 387.00 | −213.50 | 0.33 | 0.61 | 1.00 |
| MSS | 2 | −132.00 | 0.00 | −1.04 | 0.0 | 132.00 | −136.00 | 0.00 | 1.00 | 1.00 |
| ORB | 1 | +107.00 | — | +1.96 | 100 | 0.00 | +106.50 | 1.00 | — | 1.00 |
| TREND_CONTINUATION | 13 | −371.00 | 0.48 | −0.35 | 23.1 | 493.00 | −392.50 | 0.25 | 0.91 | 1.00 |
| VWAP_MEAN_REVERSION | 12 | +197.50 | 1.34 | +0.65 | 16.7 | 301.50 | +173.50 | 0.40 | 0.33 | 1.00 |
| SESSION_BREAKOUT | 2 | +82.00 | 1.77 | +0.48 | 50.0 | 106.00 | +79.50 | 0.50 | 0.24 | 1.00 |
| SMT_DIVERGENCE | — | blocked | | | | | | | | |
| FAILED_BREAKOUT | 9 | +284.00 | 2.11 | +0.29 | 44.4 | 166.00 | +272.00 | 0.67 | 0.16 | 1.00 |
| MOMENTUM | 4 | +149.00 | 2.04 | +0.47 | 50.0 | 143.00 | +144.00 | 0.50 | 0.31 | 1.00 |
| VOLATILITY_EXPANSION | 43 | −774.50 | 0.62 | −0.27 | 25.6 | 781.00 | −844.00 | 0.17 | 0.94 | 1.00 |

**No strategy is significant after Holm adjustment on DEV.** EMA_V5C comes closest, at 0.069.

* **SMT_DIVERGENCE is blocked:** it needs ES or YM 1-minute bars, and none are available. It was not run on
  substitute data.
* **Exp. (R)** is net P&L divided by the risk at entry. Because of costs, it can be near zero or negative even when
  net P&L is positive. For example, EMA_V5B on DEV is +$1,535.50 but +0.01 R: the winners are the larger-risk
  trades.

## 3. VAL (2026-11-14 → 11-21, MNQ Dec-26)

| Strategy | Trades | Net | PF | Net (stress) | p raw |
|---|---|---|---|---|---|
| EMA_V5B | 38 | +234.50 | 1.27 | +176.50 | 0.26 |
| EMA_V5C | 12 | +73.50 | 1.35 | +54.00 | 0.33 |
| ICT_MTF | 10 | +1,645.00 | 2.13 | +1,629.00 | 0.20 |
| ICT_MTF_NYAM | 3 | +608.00 | 1.72 | +602.00 | 0.26 |
| LIQ_SWEEP_REVERSAL | 6 | −56.50 | 0.73 | −67.00 | 0.66 |
| FVG_RETRACEMENT | 4 | −129.00 | 0.30 | −135.00 | 0.83 |
| VOLATILITY_EXPANSION | 2 | −158.50 | 0.00 | −162.50 | 1.00 |
| all others | 0 | — | | | |

VAL is one week long, so the pre-registration treats it only as a sanity check. Holm-adjusted p = 1.00 for every
strategy.

**ICT_MTF on VAL: most of the +$1,645 is an end-of-data mark.** Of its 10 trades, one was still open at the end of
the window and was closed at the last close (`END_OF_DATA`). The 9 trades that closed on their own net +$187.00, so
$1,458.00 comes from that mark. The paper-parity run shows this directly (`PAPER_TRADING_REPORT.md` §4). ICT_MTF
would still have passed screening rule 4 (VAL net ≥ 0) on the 9 closed trades alone. The same position is in
ICT_MTF_NYAM: without it, its VAL net is −$850 instead of +$608. On DEV the ICT end-of-data mark is +$234; on the
holdout it is −$6, which does not affect the verdict.

## 4. Screening (DEV + VAL → holdout candidates)

| Strategy | Passes screening | Holdout candidate | Reason if not |
|---|---|---|---|
| EMA_V5B | yes | yes (prior hypothesis) | — |
| EMA_V5C | yes | yes (prior hypothesis) | — |
| ICT_MTF | yes | yes | — |
| LIQ_SWEEP_REVERSAL | no | no | VAL net < 0 (−$56.50). It passed every DEV criterion. |
| ICT_MTF_NYAM | no | no | 12 DEV trades (< 30); walk-forward criterion failed |
| all other strategies | no | no | fewer than 30 DEV trades and/or DEV net ≤ 0 |

## 5. Holdout (NQ proxy, 2026-11-22 → 12-17, evaluated once)

| Candidate | Trades | Net | Expectancy per trade [95% CI] | PF | Net (stress) | WF folds + | p raw | p Holm | Accepted |
|---|---|---|---|---|---|---|---|---|---|
| EMA_V5B | 91 | −1,454.00 | −15.98 [−31.38, −2.41] | 0.49 | −1,626.00 | 1 of 4 | 0.977 | 1.00 | **NO** |
| EMA_V5C | 28 | −290.50 | −10.38 [−26.36, +8.25] | 0.59 | −337.50 | 1 of 4 | 0.885 | 1.00 | **NO** |
| ICT_MTF | 25 | −1,597.00 | −63.88 [−233.25, +109.82] | 0.70 | −1,633.00 | 1 of 4 | 0.766 | 1.00 | **NO** |

Diagnostics (`holdout_disclosure_diagnostics.json`; these are descriptive and do not change the verdict):

| | EMA_V5B | EMA_V5C | ICT_MTF |
|---|---|---|---|
| Win rate | 22 % | 21 % | 28 % |
| Net by week (4 weeks) | +62.5 / −528 / −616.5 / −372 | −168.5 / +85.5 / −126 / −81.5 | −1,113 / +258.5 / −543 / −199.5 |
| Longs / shorts net | −275.5 / −1,178.5 | +4.5 / −295 | — |
| Net without trades open across the probable roll jump (12-14 23:01) | −1,005.50 | unchanged | −1,255.50 |

For EMA_V5B, 71 exits were stops and 20 were targets. The losses are spread over most weeks and come from both
directions. They are not explained by one gap or one trade.

## 6. EXPLORATORY_2025 (MNQ Sep-25, 2025-06-12 → 09-11; provenance unverified)

| Strategy | Trades | Net | PF | Net (stress) | WF + share |
|---|---|---|---|---|---|
| EMA_V5B | 446 | −570.00 | 0.91 | −1,477.00 | 0.17 |
| EMA_V5C | 158 | −326.50 | 0.86 | −747.50 | 0.17 |
| ICT_MTF | 97 | +1,066.50 | 1.21 | +771.50 | 0.67 |
| ICT_MTF_NYAM | 21 | +570.50 | 1.32 | +540.50 | 0.50 |
| LIQ_SWEEP_REVERSAL | 293 | −1,122.50 | 0.82 | −1,634.00 | 0.17 |
| LIQ_SWEEP_CONTINUATION | 25 | +169.00 | 1.21 | +178.50 | 0.50 |
| FVG_RETRACEMENT | 80 | −449.00 | 0.71 | −569.00 | 0.17 |
| MSS | 27 | −469.50 | 0.61 | −513.00 | 0.40 |
| ORB | 24 | +408.50 | 1.43 | +375.50 | 0.67 |
| TREND_CONTINUATION | 67 | −319.00 | 0.88 | −369.50 | 0.33 |
| VWAP_MEAN_REVERSION | 38 | −157.50 | 0.88 | −233.50 | 0.67 |
| SESSION_BREAKOUT | 30 | −363.50 | 0.79 | −410.00 | 0.50 |
| FAILED_BREAKOUT | 30 | −412.00 | 0.53 | −457.00 | 0.17 |
| MOMENTUM | 33 | −14.00 | 0.99 | −63.50 | 0.50 |
| VOLATILITY_EXPANSION | 87 | +134.00 | 1.08 | −51.00 | 0.50 |

Holm-adjusted p = 1.00 for every strategy. The two frozen EMA baselines **lose money in 2025**. Taken with the
holdout, this means the DEV results for the EMA family did not generalise to either of the other two periods
tested. ICT_MTF was positive in 2025 but negative on the holdout, and its drawdowns are large in every period
(see `MONTE_CARLO_REPORT.md`).

## 7. Failed experiments and negative findings (kept on record)

| Experiment | Result |
|---|---|
| Frozen V5 / V5B / V5C on new data (holdout, 2025) | Negative in both. The frozen-baseline "edge" did not survive out of sample. |
| ICT_MTF holdout | −$1,597 on 25 trades. The interval is very wide because single trades are large: ICT_MTF keeps the frozen baseline's swing stops, which have no points cap (the research profile does not cap risk either). |
| LIQ_SWEEP_REVERSAL | Best DEV walk-forward (6 of 6 folds positive) but negative on VAL, and −$1,122.50 in 2025. |
| FVG_RETRACEMENT, TREND_CONTINUATION, VOLATILITY_EXPANSION, MSS, FAILED_BREAKOUT | Negative on DEV or in 2025. |
| ORB, MOMENTUM, SESSION_BREAKOUT, VWAP_MEAN_REVERSION | Too few DEV trades (1–13) to judge; mixed in 2025. |
| SMT_DIVERGENCE | Not testable: no correlated-index data. |
| Walk-forward R:R selection in {1.5, 2, 3} on DEV | It chose R:R 3 in 3 of 4 folds. Out-of-sample: V5B 204 trades, +$1,898; V5C 61 trades, +$1,602.50. This is in-sample to the DEV period and was not sent to the holdout, so it is **not** evidence of edge. |
| ML trade filter / setup-quality model (`ml_scoring.json`) | DEV in-sample AUC 0.63. The VAL AUC of 0.77 rests on 38 trades only. In the model comparison, logistic regression lost to the base rate (Brier score 0.261 vs 0.239), so the verdict is NO_PREDICTIVE_SKILL and the base rate is kept. |
| 1-hour directional-bias model | AUC 0.39, has_skill = false. |
| Signal funnel (`strategy_funnel_dev.json`) | For the library strategies, the 40-pt stop cap (60 pt for SESSION_BREAKOUT) is the main reason setups are dropped (e.g. MOMENTUM 173, TREND_CONTINUATION 152 rejected as STOP_TOO_WIDE). The cap is a pre-registered risk rule and was not loosened to obtain trades. |

## 8. What this does and does not show

* It shows that, under realistic costs and with look-ahead removed, none of the 15 testable hypotheses has evidence
  of an edge that survives multiple-testing correction. The three that reached the holdout all lost money there.
* It does not prove that no edge exists. The data covers about 4 months of 2026 plus one unverified 2025 file. That
  is a short, largely single-regime sample. The holdout is an NQ proxy with a probable unadjusted roll inside it
  (`AUDIT_REPORT.md` DATA-05).
* Re-testing on this holdout after changing a strategy would be data snooping. Any new idea needs new, unseen data.
