# Why EMA_V5B, EMA_V5C and ICT_MTF failed (Phase N, task N4)

Source: `reports/phase_n/failure_analysis.json` (`tools/phase_n_runs.py failure`). Inputs are the existing v2.0
trade lists in `reports/real/`:

* **DEV:** 2026-09-10 → 11-14;
* **VAL:** 2026-11-14 → 11-21;
* **EXPLORATORY_2025:** 2025-06-12 → 09-11.

The holdout trade lists were **not** used here, so the holdout cannot shape any new hypothesis. Costs are as
in v2.0: $1 commission per side and 1 tick slippage on entry and on stops, in USD for 1 MNQ contract.

**How the counterfactuals work.** All of them run in `research/bracket.simulate`. That simulator reproduces
the engine's recorded exit reason for **100 %** of trades in every split. Its net matches the engine to within
$0.50.

## 1. Summary table

Win rate is compared with the break-even win rate (BE); stops are median, with p90 in brackets.

| Split / strategy | Trades | Net $ | Win rate / BE | Median stop (p90) pt | Costs as share of risk | Beats random entries with the same geometry? |
|---|---|---|---|---|---|---|
| DEV / EMA_V5B | 215 | +1,535.50 | 39.1 % / 32.1 % | 16.75 (27.4) | 9 % | yes: 99th percentile |
| DEV / EMA_V5C | 61 | +1,158.00 | 47.5 % / 28.8 % | 15.25 (27.75) | 10 % | yes: 100th percentile |
| DEV / ICT_MTF | 64 | +1,727.00 | 29.7 % / 25.1 % | 56.25 (188.9) | 2.7 % | no: 70th percentile |
| VAL / EMA_V5B | 38 | +234.50 | 31.6 % / 26.6 % | 20.4 (28.2) | 7 % | no: 93rd percentile |
| VAL / EMA_V5C | 12 | +73.50 | 25.0 % / 19.8 % | 9.1 (27.25) | 17 % | no: 73rd percentile |
| VAL / ICT_MTF | 10 | +1,645.00, of which **+1,458 is an END_OF_DATA mark** | 30.0 % / 16.8 % | 89.9 (300.9) | 1.7 % | no: 57th percentile |
| 2025 / EMA_V5B | 446 | **−570.00** | 32.7 % / **34.7 %** | 9.0 (20.0) | **17 %** | no: 86.5th percentile |
| 2025 / EMA_V5C | 158 | **−326.50** | 31.6 % / **35.1 %** | 8.75 (18.75) | **17 %** | no: 59th percentile |
| 2025 / ICT_MTF | 97 | +1,066.50 | 29.9 % / 26.1 % | 26.0 (72.5) | 5.8 % | no: 84.5th percentile |

**Random entries with the same geometry.** For each real trade, 200 runs re-draw the entry bar from the same
30-minute ET bucket. Each run keeps the trade's direction, stop distance and reward-to-risk ratio. The
percentile is the share of the 200 runs whose mean net per trade is below the actual mean. Only ≥ 95 % would
suggest the entry timing adds information.

## 2. EMA_V5B and EMA_V5C

1. **The only out-of-sample period with enough trades shows no edge:**
   * In 2025 both strategies make money **before costs**: V5B +$695, V5C +$122.5 before commission and
     slippage.
   * Both lose after costs: V5B −$570 on 446 trades, V5C −$326.50 on 158.
   * Before costs the expectancy is about +$1.6 (V5B) and +$0.8 (V5C) per trade. A round trip costs about
     $2.84: $2 commission plus $0.84 average slippage.
2. **Costs scale with the stop width, which shrinks in quiet markets.**
   * The stop is a fixed structural distance, a median of 9 pt in 2025 compared with 16.75 pt on DEV.
   * The 1.5 pt round-trip cost is therefore 17 % of the risk in 2025, against 9 % on DEV.
   * With a fixed reward-to-risk ratio, that pushes the break-even win rate above the achieved one:
     34.7 % against 32.7 % for V5B.
   * The strategies have no volatility filter that would stand aside when stops are this tight.
3. **The DEV advantage did not replicate.**
   * On DEV, entries beat random entries with the same stops and targets (99th–100th percentile), and flipping
     the direction loses (V5B −$9.88 per trade).
   * On VAL and in 2025 the same test is not significant (59th–93rd percentile).
   * DEV is the split the v2.0 screen was run on. Its timing advantage is what a selection effect, or a
     regime-specific pattern, would look like.
4. **DEV profits are concentrated in one session.**
   * Asia: V5B +$1,238.50 of +$1,535.50; V5C +$990 of +$1,158.
   * In 2025 the Asia session is still the best session (V5B +$322). The only other positive session is the
     CLOSE (+$44.50 on 16 trades); every other session loses.
5. **The stops are inside normal noise, but widening them does not fix the strategy.**
   * 65–81 % of stopped trades reach their original target within 4 hours after the stop (100 % for V5C on
     VAL, but that is only 9 trades).
   * Widening stops by 2, 4 or 8 ticks (the target scales with the stop) barely changes expectancy:
     2025 V5B goes −1.28 → −1.58 → −1.26 → +0.22 $/trade.
   * The 4-hour statistic has no random baseline, so it is descriptive. The buffer test is the controlled
     one, and it shows no benefit worth having.
6. **Entry delay is not the problem.** Entering 1, 3 or 5 bars later changes 2025 V5B from −1.28 to between
   −0.36 and +0.30 $/trade. These changes are within noise.

**Diagnosis.** V5B and V5C are moving-average trend-entry rules with tight structural stops and fixed
reward-to-risk. Their small positive gross expectancy in 2025 is smaller than realistic MNQ costs. Their entry
timing beat random entries only on the split they were selected on.

## 3. ICT_MTF

1. **This is a variance problem, not a cost problem.**
   * Stops are wide: median 26–90 pt, p90 up to 301 pt (VAL). Costs are only 1.7–5.8 % of the risk.
   * A 30 % win rate at 3R yields a few very large winners and many large losers.
   * The P&L of a 10–100-trade sample is therefore driven by a handful of trades. On VAL, one trade still open
     at the end of the data supplies +$1,458 of the +$1,645.
2. **The entries carry no detectable information.** Random entries with the same direction, stop distance and
   3R target do about as well: the actual result sits at the 57th–84.5th percentile in every split.
3. **The profitable side is the sample's trend, but the entries' direction choice adds nothing.**
   * DEV, which declined: shorts +$2,224, longs −$497. Flipping all entries gives −$54.93 per trade.
   * 2025, which rose: longs +$1,411, shorts −$344.50. Flipping all entries gives **+$14.94** per trade,
     **better** than the actual +$11.00. In 2025, therefore, the profit does not come from choosing the
     direction: it comes from the trade geometry (wide stops, 3R targets, a few large winners): even the
     mirror-image trades pay.
   * The 4H/1H "bias" behaves like a lagging trend filter, and the sweep and 1M trigger add nothing measurable
     on top of it. See `ICT_MTF_WEAKNESSES.md` for the component tests.
4. **The stops are not too tight.**
   * Only 14–19 % of stopped trades reach the original target within 4 h, against 65–81 % for EMA.
   * Wider buffers change little. Stop *placement* is not the main failure mode; stop *size* (risk
     concentration) is.
5. **Entry timing has no precision.** On DEV, entering 1 bar late improves the mean from $27 to $42 per
   trade; in 2025 it goes from $11.0 to $13.8. The "precise" 1-minute trigger is not better than a slightly
   later fill.

## 4. What this implies for Phase N

* An MNQ rule needs gross expectancy well above about 1.5–2.5 pt per round trip, or wide enough targets that
  costs are a small share of risk.
* Entries should be tested against random entries with the same exit geometry. Without that control, a
  trend-following direction in a trending sample looks like skill.
* Small samples of wide-stop trades cannot establish anything: the minimum detectable effects are hundreds of
  dollars per trade.

All three points are built into the Phase N registry. It tests entry information with fixed-horizon exits
(no stops or targets to fit), applies BASE and STRESS costs, and uses a random-time null.
