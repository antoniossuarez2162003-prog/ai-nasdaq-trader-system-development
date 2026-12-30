# Study S1 — Pre-registration (kraken_perps)

Written and committed on 2026-12-30, **before any strategy return in the study periods was computed**. Anything
in this file that changes after the first results commit must be marked as a deviation, with a reason.

Scope: research only, in the local simulator. No account, no keys, no orders. A pass here would justify forward
paper testing at most; live trading stays prohibited. Separate from the MNQ project.

## 1. What was already seen (disclosure)

- PF_XBTUSD hourly candles for **2026-12-01 → 2026-12-30** and one-minute candles for 2026-12-28 → 2026-12-30,
  during engine checks: a fixed 0.01 BTC hold and one limit order. No rule below was tried on them.
  **December 2026 is therefore excluded from S1.**
- For funding, only coverage (record counts and dates) was checked for both symbols before this file was written.
- Nothing from 2026-01-01 → 2026-11-30 has been simulated.

## 2. Data

| Item | Definition |
|---|---|
| Instruments | PF_XBTUSD and PF_ETHUSD (Kraken linear multi-collateral perpetuals) |
| Bars | 1h trade candles from the public Charts API, captured and hashed by `kraken_perps.capture` |
| Funding | public historical funding rates. Coverage 2025-12-17 09:00 → 2026-12-30 (9,080 records each, 4 breaks) |
| Contract spec, fees | 2026-12-30 `/instruments` and `/feeschedules` snapshots (later snapshot used for earlier dates: a stated limitation) |
| Warm-up | candles from 2025-12-01 (indicators only; no trading before 2026-01-01) |

## 3. Periods (fixed)

| Period | Dates (UTC, inclusive) | Use |
|---|---|---|
| Discovery | 2026-01-01 → 2026-07-31 | all 8 tests |
| Confirmation | 2026-08-01 → 2026-11-30 | only tests that advance from discovery, rules unchanged |
| Excluded | 2026-12-01 → 2026-12-31 | already seen; not used |
| Locked holdout | forward data from 2027-01-01, at least 90 days | **not used in S1**; opening it needs separate owner approval |

## 4. Hypotheses (parameters fixed, no tuning)

Decisions are made only at the close of the 23:00 UTC bar (that is, 00:00 UTC), using data up to that moment.
Each rule gives a direction of +1, −1 or 0. Four rules on two symbols make **8 tests**.

| ID | Rule | Rationale |
|---|---|---|
| H1 TSMOM | sign of the 168-hour (7-day) return | time-series momentum |
| H2 REVERSAL | minus the sign of the 24-hour return | short-term reversal |
| H3 CARRY | mean `relativeFundingRate` of the 24 funding records with timestamp ≤ decision time: above +1e-5 go short, below −1e-5 go long, otherwise flat | earn funding from crowded positioning |
| H4 DONCHIAN | close above the highest high of the previous 480 bars: long; close below the lowest low: short; otherwise keep the current direction | channel-breakout trend |

If a required past bar is missing (a data gap), no new decision is made that day and the position is kept. This
is counted and reported.

## 5. Simulation (fixed)

- Engine `kraken_perps.sim`: market orders at the next bar's open, 1 tick adverse slippage, Kraken Pro fee
  schedule ("Linear Multi-Collateral Rebate Fees") at the entry tier (prior volume 0), hourly funding,
  liquidation, platform `europa` retail margin.
- Starting equity 10,000 USD. Position size: on a change of direction, `floor_to_step(equity / close)`
  contracts (about 1x notional). There is no resizing while the direction is unchanged.
- Risk limits: max leverage 3. The daily-loss and drawdown kill switches are **off** for this research (they are
  live-trading controls; S1 measures the raw rule). Liquidation stays on.
- A position still open at period end is valued at the last close, less the taker fee and one tick for closing.

## 6. Statistics and pass rules (fixed)

- Series: daily net returns from equity at each 00:00 UTC within the period.
- Test: one-sided (mean daily return > 0), circular block bootstrap with 5-day blocks, 10,000 resamples,
  seed 20261230. Annualized Sharpe = mean / sd × √365.
- **Advance from discovery:** Holm-adjusted p < 0.05 across all 8 tests, **and** Sharpe ≥ 0.5, **and** at least
  10 changes of direction.
- **Pass in confirmation:** Holm-adjusted p < 0.05 across the advanced tests, **and** Sharpe ≥ 0.5, **and** net
  return > 0.
- Reported but not part of the rule: buy-and-hold over the same period; a random-direction benchmark (200 runs,
  daily random signs, the same execution) as the strategy's percentile; Kraken app fees (0.25%); 2× slippage.
- **Power warning, stated in advance:** about 212 discovery days is short. With 8 tests and Holm, an annualized
  Sharpe of roughly 3 or more would be needed to pass. **The expected outcome is that nothing passes**, and that
  would not show the rules are worthless, only that this sample cannot show they work.

## 7. What happens next, whatever the result

- No parameter, rule, period or symbol is changed after seeing results. A new idea becomes a new, separately
  pre-registered study.
- Failing tests are reported in full. No subset is selected afterwards.
