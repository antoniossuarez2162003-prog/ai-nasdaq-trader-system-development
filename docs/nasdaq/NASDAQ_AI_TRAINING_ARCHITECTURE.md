# NASDAQ (MNQ) AI Strategy Intelligence: Architecture (Phase G)

## 1. Principle

The AI layer **explains**. It does not decide. Every order still has to pass `risk/engine.py`, which is
deterministic, frozen-config and HMAC-signed. `authorize` is the only way to get an order, and no AI path calls
it. "Training" here means building better decision-time **context** and a disciplined research loop. No machine
learning was added: v2.0's ML comparison showed no benefit, and the data (about 115 RTH days) cannot support
fitted models.

## 2. Components

| Component | File | Role |
|---|---|---|
| Setup intelligence | `src/nasdaq_trader/intelligence/setup.py` | `explain(history, direction)` / `explain_at(df, t, direction)` → `SetupReport` |
| Structure engine | `engines/structure.py` | swings, BOS/CHoCH, displacement, FVG and its lifecycle, order blocks, premium/discount |
| Regime engine | `engines/regime.py` | ABNORMAL, BREAKOUT, TREND, CHOPPY, RANGE; LOW/NORMAL/HIGH volatility (fixed thresholds) |
| Sessions | `data/sessions.py` | CME trading date, ET minute, session labels |
| Advisory assistant | `ai/assistant.py` | explains decisions and summarises research; proposals need human confirmation; treats untrusted text as data |
| Research loop | `research/hypotheses*.py`, `eventstudy.py`, `tools/jv2_mnq_runs.py`, `tools/jv2_mnq_review.py` | register → commit → run → results → independent review |

## 3. What `SetupReport` contains (decision time only)

* **Context:** session, ET minute, weekday, regime, volatility regime.
* **Trend:** 5M structure trend, 15M EMA20 trend and 1H EMA20 trend. **Confluence** means all three agree.
* **Liquidity:** PDH, PDL, ONH and ONL, and which were swept and reclaimed in the last 30 minutes, with the
  direction each implies.
* **Displacement:** the last three 5M bars, as flags and direction.
* **FVG:** the number of active (not inverted) 5M gaps in the last 4 hours, whether price is inside one, and the
  nearest gap.
* **Order block:** active 5M blocks, and whether price is inside one.
* **No-trade reasons, which force `NO_TRADE`:**
  * outside 09:30–16:00 ET;
  * the first or last 5 minutes of RTH;
  * an ABNORMAL bar;
  * not enough history to classify;
  * a data gap of more than 3 minutes inside RTH in the last 30 minutes;
  * a CHOPPY regime without confluence.
* **Cautions, which do not block:** the lunch window, HIGH volatility, LOW volatility.
* **For a proposed direction:** the factors **for** and **against**, and a verdict:
  * `VALID_CONTEXT`: at least 2 factors for, none against, no no-trade reason;
  * `WEAK_CONTEXT`;
  * `NO_TRADE`.
* `authorizes_trade` is always `False`. The explanation always ends with "Advisory only; the risk engine
  decides."

## 4. Honesty constraints

* `VALID_CONTEXT` is **not** a signal. Phase N and JV2 tested these same constructs (sweeps, displacement, FVG,
  order blocks, MTF confluence) as fixed rules, and all of them were rejected. The report says what the market
  looks like. It does not claim the setup has an edge.
* No look-ahead. `tests/test_intelligence.py` checks that the report at time t is identical when every bar after
  t is replaced with garbage. It also checks that `explain_at` equals `explain` on the prefix.
* No fitted thresholds. All constants are engine constants or documented module constants.

## 5. How it learns, without fitting

1. New ideas come from failure analysis (`docs/phase_n/FAILURE_ANALYSIS.md`) and the descriptive breakdowns.
   They are never taken from the holdout.
2. Each idea is registered with fixed rules and committed before any run.
3. It is evaluated on data it has not seen. The current samples are exhausted, so new ideas need forward data.
4. An independent deterministic review runs, and it can reject.
5. Only a CANDIDATE may go to a forward paper test, sized by the risk engine.

The AI (local models via the JARVIS router: Ollama, `local_heuristic`) may draft hypotheses and summaries. A human
or the deterministic reviewer must accept them. One AI never approves another's output.

## 6. Tests

`tests/test_intelligence.py`, 5 tests:
* prefix invariance, including a poisoned future;
* never authorises, always explains;
* outside RTH and the opening minutes give a no-trade;
* insufficient history gives a no-trade;
* sweep detection supplies the factors for and against.
