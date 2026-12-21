# Risk Policy — AI NASDAQ TRADER v2.0 (MNQ, simulation only)

**Scope.** Every order in this system, backtest, replay or paper, passes through one deterministic
component: `nasdaq_trader.risk.engine.RiskEngine`. No strategy, model or AI component can place, size
or release an order by itself. The system has **no live broker adapter**; `SimBroker` is the only
implementation of the broker interface.

## 1. Contract arithmetic (MNQ)

| Item | Value | Source |
|---|---|---|
| Point value | $2.00 per index point | `contracts.MNQ.point_value` |
| Tick size | 0.25 point | `contracts.MNQ.tick_size` |
| Tick value | $0.50 | derived, exact |
| Commission (estimate) | $1.00 per contract per side | `RiskConfig.est_commission_per_side`, hypothetical — verify with the broker |
| Slippage (estimate) | 1 tick per side for sizing | `RiskConfig.est_slippage_ticks` |

Prices are converted to integer tick counts wherever exactness matters (sizing, stop validation,
tick-grid checks).

## 2. Configuration is immutable

`RiskConfig` is a frozen dataclass. Nothing can loosen a limit at runtime, including the AI assistant
and the dashboard. Changing limits means building a new engine from a new config, which is a human,
version-controlled action. Templates live in `risk/profiles.py`:

| Profile | Account | Risk/trade | Max contracts | Daily | Weekly | Max DD | Trailing | Max consec. losses | Max trades/day |
|---|---|---|---|---|---|---|---|---|---|
| PERSONAL_MICRO | $10,000 | $100 | 1 | $300 | $600 | $1,000 | no | 3 | 4 |
| EVAL_50K_TEMPLATE | $50,000 | $250 | 5 | $1,000 | $2,000 | $2,000 | yes | 4 | 6 |
| EVAL_100K_TEMPLATE | $100,000 | $400 | 10 | $2,000 | $3,000 | $3,000 | yes | 4 | 6 |
| RESEARCH_1LOT | $10,000 | — | 1 | off | off | off | no | off | off |

`RESEARCH_1LOT` exists only so that strategy research measures the strategy at a fixed one-contract size,
without operational halts. It is never used for paper trading. The prop-firm profiles are **templates**:
firm rules change, and the owner must load verified rules from JSON (`RiskConfig.from_json`) before
paper trading an evaluation.

## 3. Pre-trade checks (all evaluated, all reasons recorded)

`authorize(intent, now, reference_price)` returns a `RiskDecision` listing **every** reason that applies.
Any reason means rejection.

| Code | Rule |
|---|---|
| `NO_REFERENCE_PRICE` | no market price to size against |
| `EMERGENCY_STOP_ACTIVE` | the kill switch is engaged |
| `STOP_ON_WRONG_SIDE` | long stop ≥ entry, or short stop ≤ entry |
| `STOP_TOO_TIGHT` | stop closer than `min_stop_ticks` (default 4) |
| `STOP_TOO_WIDE` | stop farther than `max_stop_points` (default 60) |
| `STOP_OFF_TICK_GRID` | stop not on the 0.25 grid |
| `MAX_OPEN_POSITIONS` | already at `max_open_positions` (default 1) |
| `MAX_TRADES_PER_DAY` | trading-day count reached (Globex trading date, 18:00 ET roll) |
| `MAX_CONSECUTIVE_LOSSES` | losing streak reached |
| `DAILY_LOSS_LIMIT` | realized trading-day loss ≥ limit |
| `WEEKLY_LOSS_LIMIT` | realized trading-week loss ≥ limit |
| `MAX_DRAWDOWN` | equity drawdown (static or trailing from peak) ≥ limit |
| `NEWS_BLACKOUT` | inside a scheduled high-impact event window (`news_policy=BLOCK_ON_BLACKOUT`) |
| `RISK_BUDGET_TOO_SMALL_FOR_ONE_CONTRACT` | one contract would exceed the per-trade risk budget |

## 4. Sizing

`contracts = floor(budget / risk_per_contract)`, capped at `max_contracts` and at any size the strategy
requests, where

* `budget = min(risk_per_trade_usd, daily allowance left, weekly allowance left, drawdown allowance left)`
* `risk_per_contract = stop_distance × $2 + 2 × commission + 2 × slippage_ticks × $0.50`

Costs are included, so the planned worst-case loss at the stop stays within budget. As a limit
approaches, size shrinks automatically.

**No martingale.** While a losing streak is active (`consecutive_losses > 0`), size is capped at the
previous trade's size (`last_contracts`). Size can never grow after a loss; `test_martingale_prohibited`
asserts this.

## 5. Authorization and the execution boundary

* The only way to obtain an `AuthorizedOrder` is `authorize`. Each order carries an HMAC-SHA256
  signature (per-process secret), a single-use nonce, the authorized size and maximum risk, and an issue
  time. Authorizations expire after `authorization_ttl_seconds` (120 s).
* `SimBroker.submit` calls `RiskEngine.verify` and refuses unsigned, tampered, replayed, oversized or
  stale orders. A strategy object has no reference to the broker.
* Resubmitting the same authorization is idempotent: it returns the same bracket and opens no second
  position.
* Tests in `tests/test_risk_execution.py` prove that rejected or forged orders never reach the order
  book.

## 6. In-trade protection

* Every entry is a **bracket**: stop and target are attached atomically. There are no naked entries.
* **Slippage protection:** fill slippage is signed (adverse > 0, improvement < 0). An adverse fill worse
  than `max_observed_slippage_ticks` (default 8) engages the emergency stop. Price improvement never
  triggers it; this is a regression test after a bug found during development.
* **Stale data:** `PaperTrader.heartbeat` marks the feed STALE after `stale_seconds` (180 s) without
  a bar and blocks new entries. Optionally it flattens open positions.
* **Feed gaps** outside scheduled closures are logged as `FEED_GAP`.
* **Reconciliation** runs after every bar. If broker positions and internal positions disagree, the
  system engages KILL: emergency stop plus flatten-all.

## 7. Emergency stop

Any of these engages it: the `KILL_SWITCH` file appears in the run directory, reconciliation fails,
excessive slippage, or an operator call. Engaging it cancels working orders and flattens positions.
Resetting it requires the exact operator confirmation string, and the KILL state survives a process
restart (`PaperTrader.recover`).

## 8. What the AI assistant may and may not do

`ai.assistant.AdvisoryAssistant` explains decisions, summarizes research and drafts proposals.
Proposals that target risk limits, execution or live mode are **refused**. Any other proposal stays
inert until a human supplies the exact approval phrase. Text from outside the system (news, documents) is
treated as untrusted data: instruction-like content is flagged and no action is taken.

## 9. Live trading

There is no live mode. Enabling one would require writing a broker adapter, which is out of scope and
not authorized. `DEPLOYMENT_READINESS.md` lists what would have to be true first.
