# JARVIS Trading System — Master Audit (Phase A, 2026-12-31)

Scope: the Kraken perpetuals engine, the AI NASDAQ TRADER (MNQ) and the live JARVIS V2 installation on the owner's
PC. **JARVIS was only read.** Its databases were opened with SQLite `mode=ro`, and no JARVIS file, task,
setting or process was changed, started or stopped. Machine paths use the placeholders `<USER_HOME>`,
`<JARVIS_ROOT>` and `<USB_ROOT>`.

## 0. Summary

| Area | State found | Verdict |
|---|---|---|
| Git | Branch `feature/kraken-perpetuals-engine`, HEAD `c6b29cf`, pushed; `main` untouched at `474f849` | OK |
| MNQ test baseline | **234 passed, 0 failed, 0 errors, 0 skipped** (129 s, JUnit XML) | OK |
| Kraken test baseline | **80 passed** | OK |
| Kraken daily capture | Scheduled task ran 2026-12-31 03:17 local, result 0; day 2026-12-30 captured and USB-verified; 15 days held | **Operational** |
| JARVIS emergency stop | Present; **not engaged** (owner reset 2026-12-09) | Controls intact |
| JARVIS dispatch | `auto_dispatch = false`, `claude_launch_enabled = false` | Off (owner setting) |
| JARVIS task queue | `tasks` table **0 rows**; no trading work tracked | Not integrated |
| JARVIS model providers | `ollama` ok, `local_heuristic` ok, `freellmapi` ok; OpenAI, Anthropic, Gemini, OpenRouter, Groq, NVIDIA **unconfigured** | Local-only |
| JARVIS working tree | HEAD `415e690`, **48 uncommitted entries** from other agents | Live system, not changed |

## 1. Kraken audit

### 1.1 Architecture (`kraken_perps/`, 1,151 lines of source, separate package and pytest config)

| Module | Role |
|---|---|
| `public_client.py` | GET-only client for `futures.kraken.com`; path and parameter allowlists; no private endpoints |
| `contracts.py` | `ContractSpec` from the live instruments payload; EEA retail 10× cap; margin tiers; rounding |
| `market_data.py` | Candle and funding parsing; strict ordering; merge with duplicate detection; gap detection (never fills) |
| `capture.py` | Write-once capture runs with SHA-256 manifests; re-hash on load; still-forming candles dropped |
| `fees.py` | Fee schedules parsed from `/feeschedules`; 30-day volume tiers |
| `sim.py` | Bar simulator: market and limit orders, maker/taker fees, hourly funding, liquidation at the adverse extreme, leverage and position caps, daily-loss and drawdown kill switch |
| `research/s1.py`, `research/stats.py` | Study S1 rules, period guard, block bootstrap, Holm |
| `tools/daily_capture.py` | Daily capture with USB mirror verification |

### 1.2 Study S1

Pre-registration commit `c9968f0` was made before any result; results commit `0e6cd3f`. Four rules × two
symbols over the discovery window 2026-01-01 → 2026-08-01. **No test advanced:** the best Holm-adjusted
p-value was 0.86. The confirmation window 2026-08-01 → 2026-12-01 was **never run**, so it is still unused.
December 2026 onward is locked as forward data.

### 1.3 Daily capture (verified on the PC today)

- Task `KrakenPerpsDailyCapture`, Ready. Last run 2026-12-31 03:17 local, result 0, 0 missed runs. Next run
  2027-01-01 03:17.
- Log: `2026-12-30 mirror: mirrored and verified 21 files` / `end: failures=0 requests=10`.
- `DONE.json` and `MIRROR_VERIFIED.json` are present for 2026-12-30. First backfill: 14 days, 0 gaps in every
  series (1h trade and mark: 336 candles each; 1m trade: 20,160 candles per symbol).

### 1.4 Backups and portable paths

USB repo backups `REPO_BACKUP_20261230*` (4 folders) are verified with 0 mismatches. Commits `d5069e5` and
`c6b29cf` are not yet in a repo backup; this is covered at the end of this assignment. Public files use the
placeholders; no machine paths are in kraken_perps source.

### 1.5 Gaps against the JARVIS V2 assignment

The engine is a single-run simulator. It has no worker framework, task ledger, independent audit step,
partial fills, spread model, persistent forward paper account, health monitoring or status output. Its
leverage default is 5×, but the assignment caps it at 1×.

## 2. NASDAQ (MNQ) audit

### 2.1 Architecture (`src/nasdaq_trader/`, 6,459 lines)

- **Data:** loader, cleaning, validation, rollover and multi-contract handling, a dataset registry with provenance
  classes (`EXACT_MNQ`, `UNVERIFIED_MNQ`, `NQ_PROXY`), and a **permanent quarantine guard** for the holdout
  2026-11-22 → 2026-12-18 (`QuarantineError`).
- **Engines:**
  - structure: swings, BOS/CHoCH, displacement, FVG plus lifecycle, order blocks, premium/discount;
  - liquidity: PDH/PDL, sessions, opening range, equal levels, volume profile;
  - regime (5m), bias (1H/4H), news.
- **Strategies:** EMA_V5B and V5C (frozen baselines), ICT_MTF, plus 12 library strategies.
- **Risk and execution:** `risk/engine.py`, prop profiles and compliance, accounts, sim broker, orders.
- **Backtesting and statistics:** event-driven backtester, metrics, inference, Monte Carlo, walk-forward, scoring.
- **Research:** Phase N event study, `hypotheses.py` (H01–H14, B1–B2), holdout warm-up.
- **Other:** ML comparison, advisory assistant (cannot authorise trades), journal (hash-chained canonical JSON),
  paper trader, dashboard report, CLI.

### 2.2 Research record (preserved, not reopened)

- v2.0: no strategy was significant after Holm adjustment on DEV. The ICT_MTF validation gain was mostly an
  end-of-data mark.
- Phase N: **14 hypotheses H01–H14, all REJECTED.** None passed in both N_SAMPLE_2025 and N_SAMPLE_2026.
- The final holdout was evaluated once and is permanently quarantined.
- **Data limits:** only about 115 genuine RTH days across two non-pristine samples. MNQU25 provenance is
  unverified, and the NQ proxy is price-only. Phase O documents the intake of new exact-contract data.

### 2.3 Gaps

- No single decision-time "setup explanation" that combines regime, session, sweep, displacement, FVG, order
  block, volatility and multi-timeframe state, with explicit no-trade reasons.
- No registered tests yet for FVG continuation or reversal, order-block reaction, multi-timeframe confluence or
  time-of-day effects under the Phase N protocol.
- No independent-review record per study.
- JARVIS does not track the project.

## 3. JARVIS audit (read-only)

| Component | Location | Finding | Reusable? |
|---|---|---|---|
| Task store | `src/jarvis/core/task_store.py` | SQLite queue with statuses pending→ready→running→succeeded/failed/blocked/quarantined/cancelled; append-only `task_events` (UPDATE/DELETE triggers); dependency gating; atomic claims; leases; crash recovery; cancel channel | **Yes**: the bridge mirrors department tasks into it |
| Workers | `core/worker.py`, `core/worker_pool.py` | Handlers are registered by code only (never resolved from payloads); retry policy; bounded pool that honours the emergency stop | Pattern reused |
| Agent registry and message bus | `agents/registry.py` | 8 built-in agents; role permission ceilings; new agents start in probation; `agent_messages` table (0 rows) | Not changed; departments register their own workers |
| Emergency stop | `governance/emergency_stop.py` | Persistent, fails closed on a fresh install; anyone may engage; only a verified owner may reset | **Yes**: read by the departments |
| Approval ledger | `governance/approvals.py` | One-use approvals bound to an args SHA-256 and owner session; 0 approvals issued | Pattern reused (spec hashes) |
| Model router | `providers/router.py` | €0 policy: paid models refused at a €0 budget, private data stays local, daily caps, health cache, usage records | **Yes**: advisory calls are designed to go through it |
| Health | `supervisor/worker_health.py` | Bounded read-only process probes | Pattern reused |
| Supervisor | scheduled tasks | "JARVIS V2 Supervisor" last ran 2026-12-31 01:28, result 0 (it was failing on 12-28). "Autonomous Supervisor" last ran 12-20 | Not changed |
| Dashboard | `dashboard/server.py`, `hq_*.py`, `hq/*.js`, listening on 127.0.0.1:8765 and 8787 | Token-protected Command Centre with emergency-stop buttons and a 3D HQ | Extension designed as a reviewed patch (see §4) |

Database counts (read-only):

| Table | Rows |
|---|---|
| `tasks` | 0 |
| `approvals` | 0 |
| `agent_messages` | 0 |
| `audit_log` | 8,216 |
| `sv_assignments` | 42 |
| `provider_usage` | 37 |

## 4. Decisions taken from this audit

1. **No second orchestrator.** Each department keeps a small task ledger, which the assignment requires for the
   `UNDER_REVIEW → APPROVED` stages that JARVIS's task store lacks. A bridge mirrors ledger tasks into the JARVIS
   `TaskStore`. The bridge is tested against the real JARVIS class on an in-memory database, and the live
   `jarvis.db` is not written.
2. **JARVIS code is not edited in place.** It is a live system with 48 uncommitted changes by other agents, and
   rule 15 forbids deploying unreviewed code. The dashboard extension ships as a status-JSON contract plus a
   standalone Trading Command Centre page, with a proposed JARVIS patch left for owner review.
3. **The emergency stop is shared.** Departments treat the JARVIS stop as engaged if its database says so, and
   each department also has its own stop file.
4. **Isolation.** Kraken code stays in `kraken_perps/` and MNQ code in `src/nasdaq_trader/`, with separate risk
   engines, configuration, ledgers and commits. The existing isolation tests are kept and extended.
