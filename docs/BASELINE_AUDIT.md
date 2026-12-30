# Baseline audit (Phase A)

What the original project actually does, measured before and independently of the v2 work. Every number here comes
from a run recorded in `reports/baseline/` or `reports/real/` on the user's Windows machine. Nothing is quoted from
memory.

## 1. Preservation

* The 337 original files were hashed into `audit/ORIGINAL_FILE_MANIFEST_SHA256.csv` before any work started (see
  `PROJECT_INVENTORY.md`).
* Every v2 file lives under `unified_trader\`. No original file was edited, moved or deleted.
* Legacy tests were run on **copies** in `work/legacy_tests/<suite>/`, with `PYTHONDONTWRITEBYTECODE=1`, so not even a
  `__pycache__` folder was written into the originals.
* Before running, `tools/run_legacy_tests.py` screens each copied suite for network/broker imports (`requests`,
  `socket`, broker SDKs, …) and refuses to run a suite that has any.

## 2. Original test suites (run 2026-12-21, Windows, Python 3.13)

| Suite | How run | Result |
|---|---|---|
| `staging_dec03` | `python -m unittest discover` | Ran 27 tests, **OK** |
| `staging_dec03` | `pytest` | **27 passed** |
| `NDA_V2_STAGE1_EXTRACTED\nda_v2_repair` | `pytest tests` | **14 passed** |
| root `test_liquidity.py` | `python test_liquidity.py` (a plain script with module-level asserts; under pytest it collects 0 tests and exits 5) | prints `ALL LIQUIDITY TESTS PASSED` |
| `CLAUDE_NDA_AUDIT_UPLOAD\test_liquidity.py` | as above (byte-identical file, sha256 `B98B28A4…`) | prints `ALL LIQUIDITY TESTS PASSED` |

Logs: `reports/baseline/legacy_*.log` and `legacy_test_summary.json`.

What these tests cover: data quality checks, a small risk module and an execution helper (staging), the NDA v2
repair stage, and liquidity-pool detection. **None of the original suites tests the strategies, the backtesters or
the frozen V5 results.** That gap is why parity and reproduction (§3–§4) had to be built.

## 3. Original data (validated by `data/validation.py`)

| Dataset | Rows | Validation |
|---|---|---|
| `MNQZ26_MAIN_FROZEN` (`mnq_dec26_1m_extended.txt`) | 62,101 | passed |
| `MNQZ26_EXT` (`OOS_DATA\MNQ_DEC26_2026_09_TO_11.txt`) | 71,582 | passed |
| `MNQU25` (`OOS_DATA\MNQ_SEP25_2025_06_TO_09.txt`) | 91,457 | passed (provenance unverified, so EXPLORATORY only) |
| `NQ_PROXY_DEC26` (`OOS_DATA\NQ_PROXY\NQ_PROXY_1M_20261122_TO_20261217.txt`) | 25,753 | **failed raw**: 49,705 of 103,012 prices off the 0.25 grid by exactly 0.05 pt (1-decimal source rounding). Repaired by a guarded, exactly reversible snap; recorded as pre-registration amendment A1. |

## 4. Can the frozen results be reproduced?

Frozen figures are from `PROJECT_STATE.md` and the `ema_v5*_sweep_rr_summary.csv` files: zero commission, 1-tick
slippage, dataset `MNQZ26_MAIN_FROZEN`.

| Variant | RR | Documented | Verbatim legacy executor (copy) | v2 faithful port |
|---|---|---|---|---|
| V5 | 2 | 235 trades, +$1,636.50, PF 1.36 | 235, +$1,636.50 (**exact**) | 234, +$1,638.50 |
| V5 | 3 | 219, +$2,480 | 219, +$2,480 (**exact**) | 218, +$2,482 |
| V5B | 2 | 215, +$1,796, PF 1.43 | — | 215, +$1,796 (**exact**) |
| V5B | 3 | 201, +$2,656.50, PF 1.62 | — | 201, +$2,656.50 (**exact**) |
| V5C | 2 | 59, +$1,323.50, PF 2.66 | — | 59, +$1,323.50 (**exact**) |
| V5C | 3 | 57, +$2,091, PF 3.48 | — | 57, +$2,091 (**exact**) |

**The one-trade V5 difference is explained and intended.** The v2 port emits the same 363 signals as the reference
code (`legacy_parity.json`). The difference is one signal, at 2026-10-15 12:20 UTC (`work/v5_discrepancy*.log`):

* SELL, stop 29,822.50. At the decision time, the signal bar's close is 29,822.50, so the stop sits *at* the market,
  not above it.
* The original code measured risk against the **next** bar's open (29,822.00), a price not yet known when the
  decision is made (finding STRAT-01). Against that price the stop looked 2 ticks away, so the original took the
  trade: filled at 29,821.75, stopped on the same bar at 29,822.75, −$2.00.
* The v2 risk engine measures against the last known price and rejects the order as `STOP_ON_WRONG_SIDE`. This check
  is deliberate and is not relaxed for parity. Test: `tests/test_risk_execution.py::test_stop_validation[20000.0-…]`.

So the frozen V5 numbers depend on one look-ahead trade worth −$2. Removing all look-ahead (`mode="causal"`) gives a
materially different result (§5).

## 5. What the frozen results look like under honest assumptions

Same dataset, V5 at RR 2 (`lookahead_cost_impact.json`):

| Configuration | Trades | Net | PF | Expectancy (R) | Max DD |
|---|---|---|---|---|---|
| Faithful, legacy costs (the documented setup) | 234 | +$1,638.50 | 1.36 | +0.12 | — |
| Causal (no look-ahead), legacy costs | 235 | +$1,925.00 | 1.43 | — | — |
| Causal, base costs ($1/side, 1-tick entry/stop slippage, realistic fills) | 235 | +$1,455.00 | 1.31 | −0.01 | $429.50 |
| Causal, stress costs ($1.50/side, 2-tick slippage, 1-tick spread) | 235 | +$1,011.00 | 1.20 | −0.11 | $517.50 |

Notes:

* The look-ahead did **not** inflate V5. Its causal version earns more on this dataset, so STRAT-01 is a correctness
  defect, not the source of the edge.
* Costs matter far more. Positive dollars with ≈0 or negative mean R happen because fixed per-trade costs weigh
  heavily on tight-stop trades (R is net P&L ÷ initial dollar risk). See `STRATEGY_RESULTS.md`.
* This is **in-sample**: the V5 rules were developed on this data. On the 2025 exploratory data, V5B lost (446
  trades, −$570) and V5C lost (158 trades, −$326.50) at base costs.

## 6. Defects in the original code (detail in `AUDIT_REPORT.md`)

| ID | Severity | Defect |
|---|---|---|
| STRAT-01 | HIGH | V5 sizes and filters its stop using the next bar's open (look-ahead). |
| STRAT-02 | HIGH | ICT `choose_stop_swing` uses the next bar's open plus slippage (look-ahead). |
| ICT-01 | HIGH | `i = max(exit_index, i + 1)` is outside the while loop (indentation), so ICT trades overlap. |
| ICT-02 | MEDIUM | A run with zero trades crashes on an unbound `exit_index`. |
| DATA-02 | MEDIUM | Fixed-UTC 4H candles mix two trading days in summer (DST). Proven by test. |
| — | MEDIUM | Base backtests use zero commission; stops at the bare swing price with no buffer or maximum; entries allowed across the maintenance break. |
| — | LOW | Cost-stress scripts duplicate the exit logic; END_OF_DATA liquidation is synthetic; `ict_backtester.py` is single-timeframe; 3 strategy files are empty (0 bytes). |
