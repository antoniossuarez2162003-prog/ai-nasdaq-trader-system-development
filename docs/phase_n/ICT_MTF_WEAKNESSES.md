# ICT_MTF: weaknesses in liquidity, structure, entry, stops and execution (Phase N, task N4)

This document has two sources:

* **Code review** of `src/nasdaq_trader/strategies/ict_mtf.py`, plus the engines it calls: `engines/structure.py`
  and `data/timeframes.py`.
* **Component tests:** `reports/phase_n/ict_component_diagnostics.json`, from `tools/phase_n_runs.py ict`. Each
  ICT building block was tested on its own in both Phase N samples. These tests are **diagnostics**, not
  registered hypotheses (registry §5), so nothing here can be promoted to a candidate.

Trade-level evidence is in `FAILURE_ANALYSIS.md` §3.

## 1. How the strategy decides

1. **Bias:** the direction of the latest break of structure or change of character (BOS/CHOCH) on 4H and on
   1H. The two must agree.
2. **5M confirmation:** the latest 5M structure event is in the bias direction, and the latest 5M liquidity
   sweep is also in the bias direction, at most 60 minutes old and not used before.
3. **Trigger:** a new 1M structure event in the bias direction.
4. **Entry:** the next 1M open.
5. **Stop and target:** the stop is the latest confirmed opposite 5M swing beyond the entry; the target is 3R.

Swings are k = 2 fractals at every timeframe: a pivot needs 2 lower highs, or 2 higher lows, on each side.

## 2. Weaknesses found

| # | Area | Weakness | Evidence |
|---|---|---|---|
| W1 | Swing confirmation | A k = 2 fractal is only known **2 bars after the pivot**: 10 min on 5M, 2 h on 1H, 8 h on 4H. By confirmation, price has usually moved more than a bar's range away from the swing. Every BOS/CHOCH and every sweep level is therefore late. | Median move between pivot and confirmation, 2025 / 2026: 5M 13.25 / 31.25 pt; 1H 52 / 113 pt; 4H 120.5 / 299.9 pt. That is 1.2–1.5× the median bar range. |
| W2 | Liquidity detection | "Liquidity" is **every** 5M fractal swing (4,530 in 2025, 3,696 in 2026). There is no notion of a significant pool such as equal highs/lows, session or prior-day extremes, or untouched old swings. | 4,393 and 3,520 5M sweep events. |
| W3 | Sweep definition | A sweep is a 5M bar that wicks through a swing and closes back inside, counted only for the first breach. As a stand-alone signal it predicts **no reversal**. | 30-minute reversal after a 5M sweep, mean net points: 2025 −0.39 (n 1,737, bootstrap p 0.70; MDE 1.9 pt); 2026 **−3.86** (n 1,416). In 2026 the mean is negative: on average price continued *through* the swept level. |
| W4 | Bias | The bias is the direction of the latest HTF structure event **however old it is**. It has no recency limit and no strength measure. It is a lagging trend filter, whose value depends on the sample's trend. | 4H/1H agreement → next 60 min, in the bias direction: 2025 −4.63 pt (hit 47 %, p 0.93); 2026 +17.28 pt (hit 56 %, bootstrap p 0.03, null p 0.01). Positive only in the trending 2026 decline; this does not replicate. |
| W5 | Entry trigger | Any new 1M structure event triggers. 1M k = 2 fractals are dominated by noise; the 1M "confirmation" adds no measurable information over the bias. | 1M event with the bias → next 30 min: 2025 −3.69 pt (PF 0.77); 2026 +9.55 pt (p 0.055), the same sign pattern as W4. Trades: a 1-bar entry delay *improves* DEV results (FAILURE_ANALYSIS §3.5). |
| W6 | Stop placement | The stop sits exactly at the latest opposite 5M swing: **0 buffer**, and **no maximum distance**. Risk per trade therefore ranges from a few points to over 300 pt. The swing is also where other traders' stops cluster, so fills there are the worst of the day. | Stop distance p10 / median / p90: DEV 17 / 56 / 189 pt; VAL 49 / 90 / 301 pt. A handful of trades decides each sample's P&L. |
| W7 | Target and exit | A fixed 3R target with **no time stop**. Trades can stay open for days and end as END_OF_DATA marks rather than closed results. | VAL: +$1,458 of +$1,645 is one open position marked at the end of the data. DEV: +$234 from a mark. |
| W8 | Execution model | Market entry at the next 1M open + 1 tick; stops fill at stop − 1 tick; 1M OHLC cannot order stop versus target inside a bar (the stop is assumed first, which is conservative). There is no extra slippage for fast markets at swing levels, so real fills would be **worse** than simulated. | Code: `backtest` / `bracket.simulate`. Tick or bid/ask data needed to measure this is blocker BLK-4. |
| W9 | Missing data | `complete_only=True` drops any 5M/1H/4H candle with a missing 1-minute bar. On thin overnight data this deletes a whole HTF candle and changes swing and bias history. | `data/timeframes.resample(complete_only=True)`. MNQU25 has 69 "no trade minute" gaps; MNQZ26 has 135. |
| W10 | Rolls | Structure is computed on raw prices. An unadjusted roll becomes a giant fake break of structure. | DATA-05: a +272.6 pt splice on 2026-12-14 contaminated the ICT holdout trades after the roll (`DATA05_ROLL_INVESTIGATION.md` §4). |
| W11 | Statistical power | Requiring 4 alignments (4H, 1H, 5M structure, 5M sweep) plus a 1M trigger yields 10–100 trades per sample, with very wide stops. The minimum detectable effect is hundreds of dollars per trade, so a real edge of plausible size could not be confirmed or ruled out. | DEV 64 trades, VAL 10, 2025 97. |
| W12 | Look-ahead in the original | The original back-tester chose the stop swing using the **next** bar's open (STRAT-02). v2.0's `causal` mode fixes this; `faithful` mode keeps it only to reproduce the frozen baseline. | Audit STRAT-02. |

## 3. What the component tests mean

* **None of the ICT building blocks carries information in both samples.**
* The sweep (W3) is useless as defined, and actively wrong in 2026.
* Bias (W4) and the 1M trigger (W5) "work" only in the 2026 down-trend, where any trend filter works. In 2025
  they are negative.
* ICT_MTF's DEV and 2025 profits match this. The winning side was the sample's trend direction, but in 2025
  flipping every entry does even better (FAILURE_ANALYSIS §3.3), so the direction choice itself carries no
  information; the result comes from trade geometry. Its entries are indistinguishable from random entries
  with the same direction and stops.
* This does **not** prove that every ICT/SMC concept is worthless. It shows that this implementation's
  definitions carry no measurable edge on genuine MNQ data in two regimes.
* The registry tested more careful versions:
  * H03, sweep of significant levels (PDH/PDL/ONH/ONL) with reversal: **negative** in both years;
  * H11, sweep + displacement + structure shift: **untestable** (3 and 0 trades);
  * H13, sweeps on low-volatility days: **untestable** (6 and 1 trades).

  See `PHASE_N_RESULTS.md`.

## 4. If ICT_MTF is ever revisited

These are design requirements, not fits. Each must be registered before testing on data not yet seen.

* **Swings:** use confirmation-aware levels, and measure decisions from the confirmation time, never from the
  pivot.
* **Liquidity:** restrict it to registered significant pools (prior-day, session and weekly extremes; equal
  highs/lows within a tick tolerance).
* **Bias:** give it an age limit, and test it against a plain trend filter (e.g. the sign of the 20-day
  return). A bias that cannot beat a trend filter adds nothing.
* **Stops:** add a buffer beyond the swing, and cap risk in points. Size the position by risk, so no single
  trade dominates.
* **Exits:** add a time stop so every trade closes inside the sample.
* **Data:** run on roll-adjusted data. Measure fills at swing levels with tick or bid/ask data (BLK-4).
