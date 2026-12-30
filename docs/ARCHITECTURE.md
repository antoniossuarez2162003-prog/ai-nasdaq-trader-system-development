# Architecture — AI NASDAQ TRADER v2.0

Simulation and research only. Python ≥ 3.11; runtime dependencies are numpy and pandas (pytest for
tests). There are no network calls and no broker SDKs.

## 1. Layering and the one-way flow of authority

```
 data files ─► data/ (load, validate, sessions, rollover, timeframes)        provenance + sha256
                 │
                 ▼
            features/ + engines/ (structure, liquidity, regime, news, bias)    every object carries the
                 │                                                             time it became knowable
                 ▼
            strategies/ (OrderIntent only — cannot size, cannot submit)
                 │
                 ▼
            risk/engine.py  ── authorize() ──► AuthorizedOrder (HMAC-signed, single-use, TTL)
                 │                                  │
                 │ rejected → journal only          ▼
                 │                          execution/ BrokerInterface ─► SimBroker (only implementation)
                 ▼                                  │
            journal.py (append-only, hash-chained) ◄┘ fills, exits, reconciliation
                 │
                 ▼
            stats/ research/ ml/  →  reports/, dashboard/ (read-only HTML)
            ai/assistant.py       →  explanations and proposals only; cannot reach risk or execution
```

Authority flows downward only. A strategy produces an `OrderIntent` (direction, entry type, stop,
target, reason). It never sees the broker and never chooses a size. The risk engine is the only producer
of `AuthorizedOrder`. The broker verifies the signature, nonce and expiry of every order and refuses
everything else.

## 2. Components (Phase B) and where they live

| # | Component | Module | Status |
|---|---|---|---|
| 1 | Instrument spec / tick arithmetic | `contracts.py` | implemented, tested |
| 2 | Data loading with provenance | `data/loader.py`, `data/registry.py` | implemented, tested |
| 3 | Data validation (integrity report, never mutates) | `data/validation.py` | implemented, tested |
| 4 | Globex session calendar, DST, maintenance break | `data/sessions.py` | implemented, tested |
| 5 | Contract calendar / rollover | `data/rollover.py` | implemented, tested |
| 6 | Causal multi-timeframe aggregation | `data/timeframes.py` | implemented, prefix-invariance tested |
| 7 | Synthetic data for tests (labelled as synthetic) | `data/synthetic.py` | test-only |
| 8 | Indicators | `features/indicators.py` | implemented, causality tested |
| 9 | Market structure (swings, BOS, MSS) | `engines/structure.py` | implemented, non-repainting tested |
| 10 | Liquidity levels with identifiability time | `engines/liquidity.py` | implemented, tested |
| 11 | Regime detection | `engines/regime.py` | implemented, tested |
| 12 | Directional bias (validated model or "no edge") | `engines/bias.py` | implemented, tested |
| 13 | News / event blackout (no fabricated calendar) | `engines/news.py` | implemented; calendar must be supplied by the owner |
| 14 | Strategy interface + shared causal context | `strategies/base.py`, `strategies/context.py` | implemented |
| 15 | Strategy library (16 hypotheses) | `strategies/ema_v5.py`, `ict_mtf.py`, `library.py`, `registry.py` | implemented; SMT blocked (no correlated data) |
| 16 | Setup quality score 0–100 | `research/scoring.py`, `research/features.py` | implemented; abstains below 150 training trades |
| 17 | Deterministic risk engine + profiles | `risk/engine.py`, `risk/profiles.py` | implemented, tested |
| 18 | Order types, broker interface | `execution/orders.py`, `execution/broker.py` | implemented |
| 19 | Simulation broker (brackets, costs, slippage) | `execution/sim_broker.py` | implemented, tested |
| 20 | Event-driven backtester | `backtest/engine.py` | implemented; legacy-parity tested |
| 21 | Metrics, inference, multiple testing, Monte Carlo | `stats/` | implemented, tested |
| 22 | Research runner, walk-forward, ML comparison | `research/runner.py`, `ml/` | implemented, tested |
| 23 | Paper trading: monitoring, recovery, kill switch | `live/paper.py` | implemented (replay only), tested |
| 24 | Journal, dashboard, CLI | `journal.py`, `dashboard/`, `cli.py` | implemented, tested |
| 25 | Security and AI assistant guardrails | `security.py`, `ai/assistant.py` | implemented, tested |

Deliberately **absent**: any working live broker adapter (`TradovateAdapter` is a placeholder whose
constructor raises), any network client, and any component that can change risk limits at runtime.

## 3. Key interfaces

```python
# strategies/base.py — Signal: strategy, version, time (decision bar close), direction, entry type/price,
#                       stop, target, reason, meta
class Strategy:
    def generate(self, df: pd.DataFrame) -> list[Signal]   # library strategies also accept ctx=FeatureContext

# risk/engine.py
RiskEngine.authorize(intent, now, reference_price=None, news_blackout=(False, ""), news_status="UNKNOWN") -> RiskDecision
RiskEngine.verify(order, now, consume=True) -> (bool, reason)
RiskEngine.on_trade_closed(net_pnl, now); on_fill_slippage(ticks, now); engage_emergency_stop(reason)

# execution/broker.py — abstract Broker
submit_bracket(order: AuthorizedOrder, now, bar_index) -> (bracket_id | None, reason)
cancel(order_id, reason=""); flatten_all(bar_index, reason); net_position(); reconcile(expected_net_position)
# SimBroker: the only working implementation.
# TradovateAdapter: placeholder whose constructor raises LiveTradingDisabledError.

# backtest/engine.py
run_backtest(df, signals, risk_config, costs=None, fills=None, rr_override=None, news=None,
             end_policy="liquidate", journal=None, dataset_sha256="", journal_decisions=True) -> BacktestResult
```

## 4. Time model (the rule that prevents look-ahead)

* Bars are **bar-close stamped** (NinjaTrader end-of-bar export, UTC). A bar stamped `t` contains
  information up to `t`.
* A decision made on the bar closing at `t` can be filled at the **next** bar's open at the earliest. The
  backtester enforces this; it is not left to strategies.
* Higher timeframes are built from 1-minute bars and become visible only at their own close
  (`timeframes.align_to`). 4-hour buckets are anchored to the Globex session (18:00 ET), not to fixed
  UTC hours. Finding DATA-02 in the audit covers the latter.
* Swings, liquidity levels and structure events carry `known_idx` / `available_at`: the first bar at which
  the confirming data exists. Tests check **prefix invariance**: truncating the data never changes any
  value already emitted.

## 5. Fill model (SimBroker)

Defaults are conservative and configurable (`FillModel`, `CostModel`):

* **Latency:** an order submitted at the close of bar *i* is first eligible at bar *i+1*.
* **Market** entries fill at that bar's open plus adverse slippage (and half spread, if configured).
* **Stops** (entry or stop-loss) trigger when the bar trades through the stop. They fill at the worse of
  the stop price and the bar open (gaps), plus adverse slippage.
* **Limits and targets** need price to trade *through* the level by 1 tick (`limit_through_ticks=1`).
  A touch alone counts as unfilled, because queue position is unknown. If the bar opens beyond the
  level in the favourable direction, the order fills at the open (`gap_improvement=True`).
* **Same bar, stop and target:** the stop is assumed to fill first, since OHLC cannot show intrabar order.
* **Partial fills:** each bar's entry fill is capped at `participation × bar volume`. Optional seeded
  random rejections and a price-band check are available.
* **Idempotency:** one authorization id opens at most one bracket.
* **Costs:** commission is per contract per side. Every report names its cost model:
  `BASE_COSTS` is $1.00/side with 1 tick entry and 1 tick stop slippage. `STRESS_COSTS` is $1.50/side with
  2 + 2 ticks, plus 1 tick target slippage. `CostModel.legacy()` and `FillModel.legacy()` reproduce
  the original backtesters' conventions (touch fills targets, no gap improvement, unrounded targets).
  They exist only to prove parity with the frozen baseline.
* Positions open at the end of the data are closed at the last close as `END_OF_DATA` and counted
  separately in metrics.

## 6. Persistence and recovery (paper mode)

`PaperTrader` writes every incoming bar to `bars.log` **before** processing it (event sourcing). Every
decision goes to the hash-chained journal, and state is checkpointed atomically. `PaperTrader.recover`
verifies the journal chain, refuses to start on corruption, replays the bar log (skipping a torn final
line) and restores KILL state. Tests cover a crash mid-write, duplicate and out-of-order bars, stale
feeds and the kill switch.

## 7. Repository layout

```
unified_trader/
  src/nasdaq_trader/      package (above)
  tests/                  pytest suite; tests/legacy_reference = verbatim copies of original code for parity
  tools/real_data_runs.py real-data research orchestration (reads originals read-only)
  tools/run_legacy_tests.py runs the ORIGINAL test suites on screened copies
  audit/                  ORIGINAL_FILE_MANIFEST_SHA256.csv (337 original files)
  docs/                   all documentation
  reports/                generated outputs (real/, baseline/)
  work/                   scratch (copies, cwd for original imports); never committed
```
