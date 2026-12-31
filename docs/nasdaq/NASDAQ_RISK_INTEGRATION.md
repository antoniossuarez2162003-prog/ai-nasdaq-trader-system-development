# NASDAQ (MNQ) Risk Integration

The MNQ department has its own risk engine, account model, configuration and execution adapter. Nothing is
shared with Kraken: `tests/test_security.py` and the Kraken isolation test forbid cross-imports and references.

## 1. Deterministic risk engine (`src/nasdaq_trader/risk/engine.py`)

* `RiskConfig` is a **frozen** dataclass. Limits cannot be loosened at runtime, including by the AI assistant.
  Changing them means building a new engine, which is a reviewed code or config change.
* `authorize(intent, now, reference_price)` is the **only** source of an `AuthorizedOrder`.
  * The order is HMAC-signed with a per-process secret and carries a single-use nonce and a TTL (120 s by
    default).
  * Brokers call `verify` and refuse unsigned, tampered, replayed or stale orders.
* **Refusal reasons:**
  * emergency stop active;
  * stop on the wrong side, too tight (< 4 ticks), too wide (> 60 points) or off the tick grid;
  * max open positions (1);
  * max trades per day (5);
  * max consecutive losses (3);
  * daily, weekly or max-drawdown limit;
  * news blackout;
  * risk budget too small for one contract;
  * no reference price.
* **Sizing:** fixed fraction of the risk budget divided by stop distance plus estimated costs. Size never increases
  after a loss (martingale is prohibited) and never exceeds `max_contracts`.
* **Emergency stop:** `engage_emergency_stop`. Resetting it needs an explicit operator confirmation.
* **Slippage protection:** a fill worse than 8 ticks engages the emergency stop (`on_fill_slippage`).

## 2. Prop-firm and account compliance

`risk/profiles.py`, `risk/prop_compliance.py` and `risk/accounts.py` model prop-style limits. Prop-firm paper trading stays **blocked** until
every rule is enforced end to end **and** the actual firm's current official rules have been verified and
approved by the owner (Master Audit, Phase 1 gate docs). No firm's rules are assumed.

## 3. How the new JV2 components connect

| Component | Can it place an order? | Path |
|---|---|---|
| `intelligence/setup.py` | No (`authorizes_trade=False`) | its output is advisory text and fields; the strategy and risk path does not read it |
| `ai/assistant.py` | No | its proposals need human confirmation; it cannot call `authorize` |
| Research tools (`jv2_mnq_runs.py`, `jv2_mnq_review.py`) | No | they read registered data and write result files only |
| Paper trader (`live/paper.py`) | Only simulated orders, through `authorize` + `verify` | no real broker adapter is connected |

## 4. Live execution

**Prohibited.** No broker credentials exist in the repository, logs or configs. No live adapter is connected. The
budget is €0. `tests/test_security.py` checks for secrets and the order-signing chain.
