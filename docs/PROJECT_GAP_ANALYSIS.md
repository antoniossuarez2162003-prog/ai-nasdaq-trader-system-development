# Gap analysis: original project vs. the assignment

"Original" means the read-only research in `AI_NASDAQ_TRADER_RECOVERED_20261219\` (see `PROJECT_INVENTORY.md`).
"v2" means `unified_trader\`. Status is what tests or recorded runs show, not intent.

| # | Required capability (assignment phase) | Original project | v2 status | Evidence |
|---|---|---|---|---|
| 1 | Preserved originals with hashes (A) | No manifest | 337-file SHA-256 manifest; integrity re-check stage | `audit/ORIGINAL_FILE_MANIFEST_SHA256.csv`, `reports/real/original_integrity.json` |
| 2 | Baseline test run (A) | 27 + 14 tests and 1 script, never run together | All run on copies; all pass | `BASELINE_AUDIT.md` §2 |
| 3 | Frozen baseline reproduction (A/E) | Figures only in notes/CSVs | V5B/V5C exact; V5 off by one look-ahead trade (explained) | `BASELINE_AUDIT.md` §4 |
| 4 | Unified architecture (B) | Flat scripts, 7 copies of `backtester.py`, duplicated exit logic | One package, 25 components mapped to modules | `ARCHITECTURE.md` |
| 5 | Data integrity, sessions, DST, rollover, provenance (C) | Loader without validation; fixed-UTC 4H (DATA-02) | Strict parser, validation report, ET sessions, session-anchored HTF, roll calendar, SHA-256 provenance | `tests/test_data.py` |
| 6 | Train / validation / untouched OOS (C) | Same file used for development and reporting | Pre-registered splits; holdout lock | `PREREGISTRATION.md` |
| 7 | No look-ahead / non-repainting engines (D) | STRAT-01, STRAT-02 look-ahead | Causal engines; prefix-invariance tests | `tests/test_engines.py`, `tests/test_strategies_library.py` |
| 8 | Independent strategies, failures recorded (E) | 3 empty strategy files; EMA family only | 16 fixed hypotheses, each evaluated alone; losers reported | `STRATEGY_RESULTS.md` |
| 9 | Setup quality score 0–100 with data-derived weights (F) | None | Logistic weights fitted on DEV only, evaluated on VAL | `research/scoring.py`, `reports/real/ml_scoring.json` |
| 10 | Deterministic risk engine, MNQ $2/pt, all limits, no martingale (G) | `staging_dec03/risk.py` (basic) | Immutable config; 14 rejection codes; HMAC-signed authorizations; broker refuses unsigned orders | `RISK_POLICY.md`, `tests/test_risk_execution.py` |
| 11 | Realistic event-driven backtest, costs, CIs, walk-forward, multiple testing, ≥10k MC (H) | Bar loop, zero commission, touch fills | Event-driven sim broker (latency, trade-through, gaps, partials); bootstrap CIs; Holm/BH; 10,000-path MC; cost stress | `tests/test_stats.py`, `tests/test_research.py` |
| 12 | ML only after rule baseline; AI as assistant (I) | `ai_engine.py` placeholder | Model comparison gated on beating simpler models OOS; assistant has no write path to risk | `tests/test_security.py` |
| 13 | Broker-independent sim execution (J) | Execution mixed into backtesters | `Broker` ABC + `SimBroker`; live adapter raises `LiveTradingDisabledError` | `tests/test_risk_execution.py` |
| 14 | Dashboard and journal (K) | Agent-activity dashboard (not trading) | Hash-chained JSONL journal; static HTML dashboard; local read-only server | `tests/test_cli_dashboard.py` |
| 15 | Security and reliability (L) | None | Secret redaction, no network in sim, kill switch, stale-feed halt, event-sourced recovery, reconciliation | `tests/test_security.py`, `tests/test_paper_reliability.py` |
| 16 | Independent audit (M) | Partial notes | `AUDIT_REPORT.md` | — |

## Gaps that remain (cannot be closed with the data or authority available)

* **No correlated-index data (ES/YM).** SMT_DIVERGENCE stays blocked rather than run on invented data.
* **Holdout is an NQ proxy, not MNQ.** Prices arrived at 1-decimal precision (repaired, amendment A1). The file
  starts at the holdout start, so indicators are warmed up on 21 days of in-sample MNQ (amendment A3). The proxy
  is a continuous NQ1 series with a probable unadjusted roll on 2026-12-14 (`AUDIT_REPORT.md` DATA-05).
* **Short history.** About 9 weeks of DEV, 1 week of VAL and 4 weeks of holdout, all in a single regime (late 2026).
  Plus one unverified 2025 file, used as exploratory only. That is too little to establish an edge at conventional
  significance.
* **No live paper-trading period.** The paper trader is tested on recorded data replays (and matches the
  backtest trade for trade on real VAL data, `PAPER_TRADING_REPORT.md`); no real-time feed was
  connected (none is authorized or free with the required quality).
* **No news calendar feed.** The news engine and risk policy support blackouts, but no calendar was available
  offline, so research runs use `news_policy="IGNORE"` and say so.
* **Original backtesters do not run correctly on pandas 3** (the original V5 backtester raises a `TypeError` after
  2 trades). Reproduction uses the verbatim copy of the execution core in `tests/legacy_reference/`.
