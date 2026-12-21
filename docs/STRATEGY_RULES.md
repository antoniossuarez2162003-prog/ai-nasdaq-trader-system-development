# Strategy rules

Every rule below is transcribed from the code (`src/nasdaq_trader/strategies/`). Parameters were fixed before any
v2 evaluation (`PREREGISTRATION.md`) and were **not** tuned on DEV, VAL or the holdout. Each entry is one
hypothesis for multiple-testing purposes. All times are bar-open times; "ET" is America/New_York.

## Common execution rules (all strategies)

* A signal is a *decision at the close of a bar*, using only data up to that close.
* Orders go to the risk engine, which may reject or size them (`RISK_POLICY.md`). Research backtests use the
  `RESEARCH_1LOT` profile (1 contract, operational halts off, news ignored) so the strategy itself is measured.
* Market entries fill at the next 1M bar's open plus slippage; brackets (stop + target) are OCO; on a bar that
  touches both, the stop is assumed first.
* **Library emission filter** (`FeatureContext.emit`, used by the 12 library strategies): stops are rounded away from
  the entry to the tick grid; a setup is dropped if its risk is under 4 ticks (`STOP_TOO_TIGHT`) or over
  `max_stop_points` (40 pts by default, 60 for SESSION_BREAKOUT) (`STOP_TOO_WIDE`). A fixed target must be at least
  1R away (`TARGET_BELOW_1R`). Otherwise the target is `reward_risk` × risk (2R default).

## Frozen baselines

### EMA_V5B / EMA_V5C (`ema_v5.py`, version `frozen-2026-11`, RR 2)
* Bias: 1H close vs 1H EMA200. Trend: 5M EMA20 vs EMA50 in the same direction.
* Trigger (1M): previous close ≤ 5M EMA20 < close, bullish candle (mirror for shorts).
* Confirmation: a same-direction 5M sweep (prior candle's low/high taken, close back inside) at most 60 min old.
* Stop: sweep extreme ∓ 2 ticks, rounded away; skipped if on the wrong side or more than 30 pts away.
* Hours (Europe/Nicosia): V5B excludes hour 15; V5C trades only hours 2–5 and 19–20. V5 has no filter.
* `mode="causal"` (research) measures stop distance from the signal bar's close. `mode="faithful"` (parity only)
  uses the next bar's open, reproducing finding STRAT-01.

### ICT_MTF / ICT_MTF_NYAM (`ict_mtf.py`, version `original-spec-1`, RR 3)
* 4H and 1H bias must agree (direction of the latest BOS/CHOCH on each; swing strength 2).
* 5M: the latest structure event and the latest liquidity sweep (≤ 60 min old, not already used) must match the bias.
* 1M: a new structure event in the bias direction on the current bar triggers entry.
* Stop: latest confirmed 5M swing low/high beyond entry, **no buffer and no maximum** (as originally specified;
  this produces wide stops; see the drawdowns in `STRATEGY_RESULTS.md`).
* `tf_mode="session"` uses session-anchored 4H candles (fixes DATA-02). NYAM variant: decisions 09:30–12:00 ET only.

## Library hypotheses (`library.py`, version 1.0)

| Strategy | Setup | Stop | Target | Window |
|---|---|---|---|---|
| LIQ_SWEEP_REVERSAL | 5M wick through PDH/PDL, Asia or London H/L, or EQH/EQL, closing back inside; fade it. Each level once per day. | sweep extreme ± 2 ticks | 2R | London, NY pre, NY AM, NY PM sessions |
| LIQ_SWEEP_CONTINUATION | 5M displacement close through PDH/Asia-H/London-H (longs) or the lows (shorts), with the 1H structure trend | bar extreme ∓ 2 ticks | 2R | London, NY AM, NY PM |
| FVG_RETRACEMENT | Fresh 5M FVG (≥ 2 ticks) created by a displacement bar, aligned with the 1H trend; **limit** at the proximal edge, valid 60 bars | far edge ∓ 2 ticks | 2R | 02:00–15:00 ET |
| MSS | 5M CHOCH with displacement within 6 bars after running a confirmed opposite swing | 6-bar extreme ∓ 2 ticks | 2R | 02:00–15:00 ET |
| ORB | First 5M close beyond the 09:30–09:45 ET range, one per day | range midpoint | 2R | 09:45–11:30 ET |
| TREND_CONTINUATION | 1H close > EMA50 > EMA200 (mirror); 5M pullback to EMA20 in the last 3 bars, then a close beyond the prior bar's extreme and EMA20 | 7-bar extreme ∓ 2 ticks | 2R | 09:30–15:30 ET |
| VWAP_MEAN_REVERSION | Regime RANGE or CHOPPY; 5M close back inside VWAP ± 2σ after closing outside | 2-bar extreme ∓ 2 ticks | VWAP (≥ 1R) | 10:00–15:30 ET |
| SESSION_BREAKOUT | First 5M close beyond the completed Asia range, one per day | Asia midpoint (max 60 pts) | 2R | 02:00–05:00 ET |
| SMT_DIVERGENCE | MNQ makes a new 12-bar 5M extreme that ES/YM does not confirm | extreme ∓ 2 ticks | 2R | 02:00–15:00 ET. **Blocked: no ES/YM data** |
| FAILED_BREAKOUT | 5M close beyond PDH/PDL that closes back inside within 3 bars; fade. Once per side per day. | breakout extreme ± 2 ticks | 2R | 02:00–15:30 ET |
| MOMENTUM | 1H 12-bar ROC > 1.5 ATR (mirror) and a 5M close beyond the 20-bar high/low | 2 × 5M ATR | 2R | 09:30–15:30 ET |
| VOLATILITY_EXPANSION | Bollinger bandwidth in the bottom decile of the last 500 5M bars, then a close outside the band | band midpoint | 2R | 02:00–15:30 ET |

## Known consequence of the fixed 40-point stop cap

At late-2026 MNQ prices (~25,000–30,000) many structural stops are wider than 40 pts. On DEV the cap removed most
setups for several strategies (`reports/real/strategy_funnel_dev.json`, counts include a 21-day warm-up):

| Strategy | Emitted | Rejected as too wide | Median rejected stop (pts) |
|---|---|---|---|
| MOMENTUM | 14 | 173 | 88.0 |
| TREND_CONTINUATION | 17 | 152 | 97.6 |
| MSS | 2 | 46 | 99.4 |
| ORB | 1 | 43 | 94.3 |
| SESSION_BREAKOUT | 2 | 31 | 115.8 |
| LIQ_SWEEP_CONTINUATION | 8 | 27 | 102.8 |
| LIQ_SWEEP_REVERSAL | 134 | 64 | 60.1 |
| FVG_RETRACEMENT | 79 | 35 | 59.3 |
| VOLATILITY_EXPANSION | 64 | 42 | 51.0 |
| VWAP_MEAN_REVERSION | 12 | 14 | 55.1 |
| FAILED_BREAKOUT | 9 | 11 | 62.8 |

No setup was rejected as too tight. The cap was not changed after seeing this: doing so on the same data would be
tuning. Testing a volatility-scaled stop cap is a **new hypothesis** for future, unseen data.
