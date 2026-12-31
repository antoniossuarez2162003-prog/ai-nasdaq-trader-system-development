# NASDAQ (MNQ) Strategy Audit: JARVIS V2, Phase F

Status on 2026-12-31. Simulation and research only. Nothing here is a live or paper performance claim. Sources:
`docs/STRATEGY_RESULTS.md` (v2.0), `docs/phase_n/PHASE_N_RESULTS.md` and `PHASE_N_REPORT.md` (Phase N),
`docs/phase_n/FAILURE_ANALYSIS.md`, `ICT_MTF_WEAKNESSES.md`, and the Master Audit
(`docs/audits/`, `docs/architecture/JARVIS_TRADING_SYSTEM_MASTER_AUDIT.md` §2).

## 1. Verdict

**No MNQ strategy has a demonstrated edge.** No strategy is approved for paper trading as a candidate edge, and
none is approved for live trading.

## 2. What was tested

| Programme | What | Data | Result |
|---|---|---|---|
| v2.0 | 15 strategies: frozen baselines EMA_V5B and V5C, ICT_MTF and ICT_MTF_NYAM, 12 library strategies, all through the same risk engine and simulated broker | DEV (about 9 weeks MNQZ26), VAL (1 week), EXPLORATORY_2025 (MNQU25) | No strategy significant after Holm on DEV; best EMA_V5C, p Holm 0.069 |
| v2.0 holdout, evaluated **once** | EMA_V5B, EMA_V5C, ICT_MTF | NQ proxy 2026-11-22 → 12-17 | All three lost money: −$1,454, −$290.50, −$1,597. None accepted. |
| Phase N | 14 event-study hypotheses H01–H14 plus 2 benchmarks, fixed holding times | N_SAMPLE_2025 and N_SAMPLE_2026 | **All 14 REJECTED.** None passed in both samples. |
| JARVIS V2 | 5 new pre-registered hypotheses H15–H19 | same two samples (not pristine) | see `NASDAQ_STRATEGY_RESULTS_JV2.md` |

## 3. Per-strategy findings

| Strategy | Main finding | Status |
|---|---|---|
| EMA_V5B (frozen baseline) | DEV +$1,535.50 with expectancy only +0.01 R: the winners are the larger-risk trades. Holdout −$1,454, 71 of 91 exits at the stop. | REJECTED, kept frozen as a reference |
| EMA_V5C (frozen baseline) | Best DEV p value (Holm 0.069), not significant. Holdout −$290.50. | REJECTED, kept frozen |
| ICT_MTF | Most of the VAL gain was one position open at the end of the data. Large drawdowns in every period. Holdout −$1,597. | REJECTED |
| LIQ_SWEEP_REVERSAL | Passed DEV, failed VAL (−$56.50). 2025 −$1,122. Phase N H03, H13 and H11 also rejected. | REJECTED |
| FVG_RETRACEMENT | DEV −$135.50, PF 0.90 | REJECTED (prior exposure for H15/H16) |
| ORB | Too few trades in v2.0. Phase N H07 rejected. | REJECTED |
| VOLATILITY_EXPANSION | DEV −$774.50. Phase N H12 rejected. | REJECTED |
| Other library strategies (MSS, TREND_CONTINUATION, VWAP_MEAN_REVERSION, SESSION_BREAKOUT, FAILED_BREAKOUT, MOMENTUM, LIQ_SWEEP_CONTINUATION) | 1–13 trades on DEV, none significant | REJECTED or insufficient |
| SMT_DIVERGENCE | Needs a second instrument that is not available | BLOCKED (data) |

## 4. Why the strategies failed (from the failure analysis)

1. **Costs relative to the edge.** At about 1.5 points per round trip (BASE), any intraday edge under about 2 points
   per trade disappears. Most library strategies had gross expectancy at or below that.
2. **Regime dependence.** The two samples are opposite regimes: a calm 2025 uptrend and a 2026 sell-off.
   Hypotheses that worked in one failed in the other (for example H02, H04 and H14 in 2025).
3. **Stop placement and asymmetry.** EMA_V5B wins on a few large-risk trades. In R terms it is close to zero.
4. **Evaluation artefacts.** The ICT_MTF result came from an end-of-data mark. The evaluator now closes positions
   at the end of the data and reports that separately.
5. **Small samples.** About 115 genuine RTH days in total. The minimum detectable effects at 80 % power are often
   10–40 points, larger than any plausible edge.

## 5. Data limits

| Limit | Effect |
|---|---|
| Only two exact-contract 1-minute files (MNQU25 and MNQZ26), about 115 RTH days | Low power; there is no clean third sample |
| MNQU25 upstream provenance unverified (NinjaTrader export) | 2025 results stay "exploratory" |
| Holdout window is an NQ proxy (price only) and locked | It cannot be reused for anything |
| Both samples consumed by v2.0 and Phase N | Not pristine; at best a result is a "candidate for a forward test" |
| Free sources found (Phase O): forward capture of the next contracts from the user's own NinjaTrader or broker export; free delayed feeds do not give exact-contract 1-minute history | New evidence has to be collected forward, at €0 |

## 6. Rules carried forward

* The 14 rejected Phase N hypotheses stay rejected. Retuned versions are not presented as new discoveries.
* The holdout 2026-11-22 → 2026-12-18 is permanently locked (`data/registry.guard`, tested in
  `tests/test_quarantine.py`).
* The baselines EMA_V5B and V5C stay frozen (their hashes are recorded in the Master Audit).
* No machine learning is added. The v2.0 ML comparison showed no benefit.
