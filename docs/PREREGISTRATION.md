# Pre-registration of research hypotheses and decision rules

Written and committed **before** any v2 strategy was run on real market data.
The git commit containing this file is the timestamp. Changing anything below after
real-data results exist must be recorded in CHANGELOG.md as a deviation, and the
holdout evaluation is then void.

## 1. Data roles

| Split | Dataset | Window (UTC, end exclusive) | Role |
|---|---|---|---|
| DEV_2026 | MNQZ26_EXT (exact MNQ Dec-26) | 2026-09-10 22:00 → 2026-11-14 00:00 | Development / exploration. **Already heavily examined by V5 research (in-sample for V5).** |
| VAL_2026 | MNQZ26_EXT | 2026-11-14 → 2026-11-21 | Validation. Already used once for the V5 "OOS week 1"; for V5 it is no longer clean. Clean for all new hypotheses. |
| HOLDOUT_NQ_PROXY | NQ_PROXY_DEC26 (NQ1 proxy, price-only) | 2026-11-22 → 2026-12-18 | **Holdout. Never used for design. Evaluated once.** |
| EXPLORATORY_2025 | MNQU25 (provenance unverified) | 2025-06-12 22:00 → 2025-09-11 | Descriptive only; no decision may rest on it. |

Limitations accepted in advance: about 9 weeks of development data, one week of validation,
about 4 weeks of holdout, all in a single market regime (autumn 2026). The holdout is an NQ proxy:
MNQ economics ($2/pt) are applied to NQ prices, and NQ volume is not MNQ volume. Any roll
discontinuity inside the proxy is reported. If one is found, it is not silently adjusted.

## 2. Hypothesis family (16, fixed)

EMA_V5B (causal), EMA_V5C (causal), ICT_MTF (causal, session 4H), ICT_MTF_NYAM,
LIQ_SWEEP_REVERSAL, LIQ_SWEEP_CONTINUATION, FVG_RETRACEMENT, MSS, ORB, TREND_CONTINUATION,
VWAP_MEAN_REVERSION, SESSION_BREAKOUT, SMT_DIVERGENCE (blocked: no correlated-index data),
FAILED_BREAKOUT, MOMENTUM, VOLATILITY_EXPANSION.

Parameters are those in `src/nasdaq_trader/strategies/` at this commit. They are not tuned on DEV.
The only parameter search allowed is the walk-forward R:R selection in {1.5, 2, 3}, reported
separately as its own analysis.

## 3. Costs and execution (base / stress)

- Base: $1.00 per side commission, 1 tick of entry slippage, 1 tick of stop slippage, 0 ticks of target slippage.
  Targets need a 1-tick trade-through. Entry latency is 1 bar. Stops and targets are on the tick grid.
- Stress: $1.50 per side, 2 ticks of entry and stop slippage, 1 tick of target slippage.
- Sizing for research: RESEARCH_1LOT (1 contract).

## 4. Screening rule (DEV + VAL → holdout candidates)

A hypothesis becomes a holdout candidate only if **all** of the following hold:
1. DEV: at least 30 trades, net P&L > 0 under base costs, and profit factor ≥ 1.10.
2. DEV: net P&L > 0 under stress costs.
3. DEV walk-forward (6 equal folds): at least 4 of the folds that have trades are positive.
4. VAL: net P&L ≥ 0 under base costs (one week only, so this is a weak sanity check).

The frozen baselines EMA_V5B and EMA_V5C (causal) are **always** sent to the holdout as prior
hypotheses, whatever they score on screening, because that was the plan before v2.

## 5. Holdout acceptance (evaluated once)

Family size m = number of hypotheses sent to the holdout. A hypothesis is **ACCEPTED as having
evidence of edge** only if every condition below holds on the holdout:
- at least 30 trades;
- net expectancy > 0 under base costs and net P&L > 0 under stress costs;
- profit factor > 1.20;
- Holm-adjusted one-sided bootstrap p-value (mean net P&L per trade > 0) < 0.05 across the m candidates;
- at least 60% of walk-forward folds with trades positive (4 folds).

Anything else is reported as NOT ACCEPTED (insufficient evidence). If no hypothesis is accepted,
the conclusion is **"no demonstrated edge"**. No further holdout looks will be taken on this data.

## 6. ML / scoring

The setup-quality score and ML models are fitted only on DEV trades and evaluated on VAL.
A more complex model is used only if it beats a simpler one out-of-sample (see `ml/compare.py`).
None of these can change risk limits.

## 7. Amendments (recorded before the holdout is evaluated)

**A1 — 2026-12-21, NQ proxy price precision (data format only; no holdout results seen).**
Validation of `NQ_PROXY_DEC26` found 49,705 of 103,012 prices off the 0.25 tick grid. Every one is off by
exactly 0.05 pt (e.g. `25625.2`, `25567.8`): the public source printed quarter-tick prices with one decimal.
Because 0.05 < 0.125 (half a tick) the original price is recovered uniquely by snapping to the grid.
`restore_tick_precision` performs this snap only when every residual fits that explanation and raises
otherwise; the raw file is unchanged and the correction is recorded in the dataset provenance and in
`reports/real/data_validation.json`. The holdout window, hypotheses, costs and acceptance rule are unchanged.
The check that found this computed price residuals only — no returns, signals or trade results.

**A2 — 2026-12-21, disclosure of prior exposure of DEV/VAL (no rule change; no holdout results seen).**
Recorded after the DEV/VAL/screening run and before the holdout:
* `MNQZ26_MAIN_FROZEN` (2026-09-13 → 11-13) lies inside DEV (2026-09-10 → 11-14), and the V5/V5B/V5C rules were
  developed on it. For EMA_V5B and EMA_V5C, DEV is therefore **in-sample**, not a development fit.
* The VAL week (11-14 → 11-21) is the week the original project already used as its "OOS week 1". v2 reproduces
  that project's figure exactly (EMA_V5B at RR 2: 38 trades, +$234.50), which confirms the pipeline but means VAL is
  **not untouched** for the V5 family.
* So the NQ proxy holdout is the only data none of the candidates has been fitted, tuned or checked on. It is
  evaluated once, with the §5 rule as written. The screening result (candidates: EMA_V5B, EMA_V5C, ICT_MTF) is
  recorded in `reports/real/screening.json` and is not changed.

**A3 — 2026-12-21, indicator warm-up for the holdout (evaluation mechanics only; no holdout results seen).**
The holdout dry run (the holdout code path run on the VAL week) started the window cold, as the NQ proxy file
begins at the holdout start. With no warm-up, EMA_V5B and EMA_V5C produced **0 trades** on VAL (38 and 12 with the
suite's 21-day warm-up), and ICT_MTF 8 instead of 10. The cause: the V5 family takes its bias from a 1H EMA200 with
`min_periods=200` (as in the frozen original), so about 200 hourly bars, roughly nine sessions, pass before it can
trade. A cold start would have silenced the EMA candidates for about half of the four-week holdout: a test of the
code's start-up, not of the strategies.
Change: the holdout frame is built by `research.holdout.warmup_frame` from 21 days of `MNQZ26_EXT` bars before
2026-11-22 (DEV/VAL data, already in-sample) followed by the NQ proxy bars in the holdout window. This is the same
21-day warm-up the DEV and VAL suites use. `evaluate_window` and `walk_forward` keep only signals and trades inside
the window, so warm-up bars seed indicators and nothing else. The seam (MNQ to NQ, the same Dec-26 contract month on
the same index) and its price gap are recorded in `holdout_results.json`. The dry run now uses the same function and
must reproduce the VAL suite figures. The holdout window, candidates, costs, folds and the §5 acceptance rule are
unchanged. The frame is built before the holdout lock is written, so a data or frame error cannot use up the holdout.

## 8. Outcome (recorded after the single holdout evaluation)

Evaluated once on 2026-12-21 at 03:55:12 UTC (`reports/real/HOLDOUT_EVALUATED.lock`). The window, candidates, costs
and §5 rule are as pre-registered, with the A3 warm-up.

| Candidate | Trades | Net (base) | Expectancy | PF | Net (stress) | WF folds + | p (Holm) | Accepted |
|---|---|---|---|---|---|---|---|---|
| EMA_V5B | 91 | −$1,454.00 | −$15.98 [95% CI −31.38, −2.41] | 0.49 | −$1,626.00 | 1 of 4 | 1.00 | **NO** |
| EMA_V5C | 28 | −$290.50 | −$10.38 [−26.36, +8.25] | 0.59 | −$337.50 | 1 of 4 | 1.00 | **NO** |
| ICT_MTF | 25 | −$1,597.00 | −$63.88 [−233.25, +109.82] | 0.70 | −$1,633.00 | 1 of 4 | 1.00 | **NO** |

**Conclusion: no demonstrated edge.** No candidate meets any part of the acceptance rule except the trade count (EMA_V5B).
For EMA_V5B the whole 95% interval of expectancy is below zero.

Disclosures found after the evaluation (`reports/real/holdout_disclosure_diagnostics.json`). They do not change
the verdict:
* **Probable unadjusted contract roll in the NQ proxy.** The proxy is an NQ1 *continuous* series. At the
  2026-12-14 23:01 UTC session open it jumps +216.75 pts (about 0.8 %), matching the Dec→Mar calendar spread in the
  roll week before the 2026-12-18 expiry. From that bar on the proxy is most likely the March contract. Two holdout
  trades were open across the jump: EMA_V5B lost $448.50 and ICT_MTF lost $341.50. Without them, EMA_V5B is still
  −$1,005.50 and ICT_MTF −$1,255.50.
* The seam from MNQ warm-up to the NQ proxy has a 273.25-pt gap over the weekend of 2026-11-20 to 11-22.
  Excluding the first holdout session changes nothing for the EMA strategies (0 trades in it); ICT_MTF becomes
  −$1,427.
* This holdout is four weeks of one market regime. "No demonstrated edge" means the evidence does not support an
  edge. It does not prove that none exists.

No further holdout looks will be taken on this data (§5).
