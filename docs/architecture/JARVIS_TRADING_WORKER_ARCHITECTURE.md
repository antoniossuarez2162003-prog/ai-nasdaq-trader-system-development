# JARVIS Trading Worker Architecture

Two independent trading departments, plus one thin shared layer that reports into the **existing** JARVIS. No
second orchestration system was built.

```
                 ┌───────────────────────── JARVIS V2 (existing, unchanged) ─────────────────────────┐
                 │ TaskStore (tasks, task_events), approvals, emergency_stop, providers/router,       │
                 │ dashboard (127.0.0.1)                                                              │
                 └───────▲───────────────────────────────▲───────────────────────────▲──────────────┘
                         │ read-only: emergency_stop     │ proposed one-way mirror   │ proposed panel
                         │ (mode=ro)                     │ (owner approval needed)   │ (patch, not applied)
┌────────────────────────┴───────┐   ┌──────────────────┴──────────────────┐   ┌───┴──────────────────────┐
│ KRAKEN PERPETUALS (kraken_perps)│   │ jarvis_trading (shared)              │   │ AI NASDAQ TRADER          │
│ ledger.py (own SQLite ledger)   │──▶│ contract.py   trading_status/v1      │◀──│ (nasdaq_trader)           │
│ 7 workers, risk.py, estop.py,   │   │ bridge.py     → JARVIS TaskStore      │   │ risk/engine.py (signed),  │
│ sim.py, paper.py, s2.py         │   │ advisors.py   local Ollama, advisory  │   │ intelligence/setup.py,    │
│ tools/dept_daily.py (03:47)     │   │ dashboard.py  Command Centre (static) │   │ research + reviewer,      │
│ → kraken_status.json            │   │ imports NEITHER department            │   │ tools/mnq_status.py       │
└─────────────────────────────────┘   └───────────────────────────────────────┘   └──────────────────────────┘
```

## 1. Separation (non-negotiable rules 2 and 3)

| | Kraken | NASDAQ |
|---|---|---|
| Package | `kraken_perps/src/kraken_perps` | `src/nasdaq_trader` |
| Risk engine | `dept/risk.py`: frozen `KrakenRiskPolicy`, leverage ceiling 1x | `risk/engine.py`: frozen `RiskConfig`, HMAC-signed single-use orders |
| Account model | simulated USD equity book (`sim.py`, `paper.py`) | `risk/accounts.py`, prop profiles (prop paper is blocked) |
| Configuration | `POLICY` constant (SHA-256 in every status) | `RiskConfig` and profiles |
| Execution adapter | simulator only; no private API code (an isolation test bans the words) | sim broker and paper only; no live broker |
| Tests | `kraken_perps/tests` (110) | `tests/` (MNQ suite) |
| Isolation tests | no `nasdaq_trader` import; no private-API terms | the string `kraken_perps` is banned in MNQ `src/` and `tools/` |

The shared layer imports neither department. `jarvis_trading/tests/test_shared.py` checks this. It reads only the
JSON status documents.

## 2. Kraken workers (Phase B)

| Worker | Task types | Output | Reviewed by |
|---|---|---|---|
| kraken-market-data | `validate_data` | gaps, funding breaks, mark/trade divergence, fingerprints, data age; **blocks** on gaps inside the window | kraken-audit |
| kraken-funding | `analyse_funding`, `monitor_funding` | funding statistics using only records before the period end; monitoring only | kraken-audit |
| kraken-strategy | `propose_hypotheses`, `preregister` | write-once pre-registration with the rules-module hash | kraken-audit |
| kraken-backtest | `backtest`, `paper_update` | BASE and STRESS costs, block bootstrap, Holm, verdict; paper books | kraken-audit |
| kraken-risk | `risk_review` | deterministic approve or reject; cannot be overridden by text | kraken-audit |
| kraken-audit | `audit`, `review_task` | 10 checks, including registration before backtest (by event order) | kraken-supervisor |
| kraken-supervisor | `publish`, `review_task` (audit completeness) | write-once report | — |

Workers are **not resident processes**. They run inside `tools/dept_daily.py`, scheduled at 03:47 local time, or
inside a research cycle started by hand. Health is derived from heartbeats: NEVER_RAN, BUSY, IDLE_RECENT (26 h
or less) or STALE.

## 3. NASDAQ workers

MNQ has **no resident workers** and no task ledger. Its "workers" are pipeline roles run by hand. Each produces a
committed or write-once artifact:

| Role | Tool | Artifact |
|---|---|---|
| Data integrity | `tools/phase_n_runs.py integrity` | integrity JSON |
| Researcher | detector code + `docs/nasdaq/*RESEARCH_PLAN*.md` | registration commit |
| Backtester | `tools/jv2_mnq_runs.py` | `jv2_results.json` + trade CSVs (refuses to overwrite) |
| Independent reviewer | `tools/jv2_mnq_review.py` | `independent_review.json` (write-once; can only reject) |
| Context explainer | `intelligence/setup.py` | advisory `SetupReport` |
| Reporter | `tools/mnq_status.py` | `nasdaq_status.json` |

The status document says `workers: []` with that note, so the dashboard never shows MNQ workers as active.

## 4. JARVIS integration (Phase L)

* **Emergency stop:** Kraken reads JARVIS `emergency_stop` read-only (`mode=ro`). If the database is unreadable,
  the stop counts as engaged (fail closed).
* **Task visibility:** `jarvis_trading/bridge.py` mirrors each status document into the JARVIS TaskStore as one
  `trading.status_report` task. The bridge drives the task to `succeeded` itself and never claims JARVIS work.
  * Verified against the real `jarvis.core.task_store.TaskStore` class in memory on the PC: 8/8 checks, and
    `jarvis.db` was unchanged.
  * Turning it on against the live `jarvis.db` is **pending owner approval** (rule 15).
* **Dashboard:** `jarvis_trading/tools/build_command_centre.py` writes a static page. A proposed JARVIS dashboard
  panel is described in `jarvis_trading/proposals/JARVIS_DASHBOARD_PATCH.md`. It is not applied.
* **Models:** only free local providers (Ollama via loopback). A note is advisory and never an approval.
