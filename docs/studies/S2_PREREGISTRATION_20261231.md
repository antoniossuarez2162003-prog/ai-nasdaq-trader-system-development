# Study S2: funding-rate extremes (pre-registration, 2026-12-31)

The Kraken department research loop generated this study (stages 1–4: data validation, funding analysis,
hypothesis proposal, pre-registration). The machine-readable registration is
`S2_PREREGISTRATION_20261231.json`, SHA-256 `ffee2c5ce3e1d3119084e521de3535d9dbfb6c024e82af4ad94c2c7df67caa85`. It is
written once by the Strategy Research Worker and reviewed by the Audit Worker.

## Rules (fixed constants in `kraken_perps/src/kraken_perps/research/s2.py`, SHA-256 `6a89ee60…1e37`)

Each day at 00:00 UTC, using only funding records with timestamps before the decision:

- z = (mean of the last 24 hourly funding rates − mean of the 30 prior daily means) ÷ their standard deviation.
- **S2_FZ_FADE:** if z ≥ 2, go short; if z ≤ −2, go long; otherwise stay flat.
- **S2_FZ_FOLLOW:** the opposite direction.
- The position is held until the decision changes.
- Size is 0.9× equity notional, under the department's 1× leverage policy.

The rules are tested on PF_XBTUSD and PF_ETHUSD, which makes 4 tests. Holm adjustment is applied across all 4.

## Data, costs and criteria

- **Discovery window:** 2026-01-01 → 2026-08-01. This is the S1 discovery window, already used by S1, so it is not
  pristine.
- **Confirmation window:** 2026-08-01 → 2026-12-01. Still unused.
- **Not used:** data from 2026-12-01 onward, which is kept for forward paper trading only.
- **Execution:** 1h trade candles, the Kraken Pro fee schedule from the capture, and hourly funding from the capture.
- **Costs:** BASE is 1 tick slippage + 1 tick half-spread. STRESS is 2 + 2.
- **To advance to confirmation, all of these must hold:**
  - at least 10 active days;
  - net return above 0 under both BASE and STRESS;
  - Holm-adjusted block-bootstrap p below 0.05;
  - Sharpe of at least 0.5.

Advancing is not a claim of profitability.

## Disclosure (required for honesty)

`s2.py` was written before any S2 computation. While building the department pipeline, one smoke run of the
whole loop on the same discovery data was executed **before** this pre-registration was committed to git. Its
results were seen. All four tests were REJECTED. They are in the ledger of that smoke run.

Nothing was changed after that run. The SHA-256 of `s2.py` was recorded immediately afterwards, and the
registration above quotes the same hash. The backtest worker refuses to run if the rules module or the
registration file has changed. Because the results were seen early, S2's discovery result must be read as
**not blind**. This weakens nothing that matters here, since nothing passed. It would matter for any future
reuse of these rules.
