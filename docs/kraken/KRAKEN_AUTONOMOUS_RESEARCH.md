# Kraken Perpetuals: Autonomous Research (Phase E)

`KrakenDepartment.research_cycle(study_id, period, stop_after)` runs **8 stages**. Each is a ledger task that
depends on the previous one being APPROVED, so none can be skipped:

1. `validate_data` (market-data). It blocks on gaps inside the window.
2. `analyse_funding` (funding). It uses only records before the period end.
3. `propose_hypotheses` (strategy). Hypotheses come from fixed templates.
4. `preregister` (strategy). A write-once JSON with criteria and the rules-module SHA-256. It must be committed to
   git before results.
5. `backtest` (backtest). It verifies the file and module hashes, runs BASE and STRESS costs, block bootstrap and
   Holm, and gives a verdict: ADVANCE_TO_CONFIRMATION, REJECTED or INSUFFICIENT_DATA.
6. `risk_review` (risk). Deterministic.
7. `audit` (audit). 10 checks, including that registration came before the backtest (by event order) and that
   hashes are unchanged.
8. `publish` (supervisor). A write-once report. Only tests listed in `eligible_for_paper` may become paper books.

**Bounds:**
* A stage loop is capped at 30 iterations.
* Re-running is idempotent: APPROVED stages are reused, never repeated.
* A human starts every research cycle. The scheduled job runs only data validation, funding monitoring and the
  registered benchmark paper books.

## Studies

| Study | Registration | Outcome |
|---|---|---|
| S1 (4 rules, 2026-01 → 07 discovery) | `c9968f0`, before data capture | no test advanced; smallest Holm p 0.86 |
| S2 funding extremes (fade or follow at z ≥ 2) | `docs/studies/S2_PREREGISTRATION_20261231.*` | 4 of 4 REJECTED; audit 10/10; nothing eligible for paper |

**S2 disclosure:** a smoke run of the loop on the discovery data happened before the pre-registration commit. The
module was then frozen (sha256 6a89ee60…161e37), the order of events was disclosed, and the official run gave
identical results.
