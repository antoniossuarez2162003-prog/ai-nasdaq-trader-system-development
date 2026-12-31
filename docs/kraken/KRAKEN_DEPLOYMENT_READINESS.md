# Kraken Perpetuals: Deployment Readiness

Status on 2026-12-31. "Deployment" here means **simulation on the owner's PC**. Live trading is prohibited and is
not a readiness level.

| Capability | Status | Notes |
|---|---|---|
| Public data capture (daily, 03:17) | **OPERATIONAL** | 15 days captured; USB mirror verified by checksum |
| Department daily job (03:47) | **OPERATIONAL** | validation, funding monitor, benchmark paper books; reviewer and supervisor heartbeat fix pulled before the 2027-01-01 run |
| Paper engine (simulated fills on real prices) | **OPERATIONAL for benchmarks** | both 0.5x benchmarks latched flat by the 2 % daily-loss switch; max leverage 0.50; no liquidations |
| Strategy paper trading | **NOT ELIGIBLE** | S1: none advanced. S2: 4 of 4 rejected. Nothing is in `eligible_for_paper`. |
| Research loop (8 stages, reviewed) | **READY** (started by a human) | S2 ran end to end; audit 10/10 |
| Status for the Command Centre | **OPERATIONAL** | `kraken_status.json` validated by `jarvis_trading` |
| JARVIS emergency stop (read-only) | **OPERATIONAL** | fail closed |
| JARVIS TaskStore mirror | **TESTED, NOT ENABLED** | needs owner approval |
| Exchange account / private API | **NOT BUILT (prohibited)** | no keys |
| Live trading | **PROHIBITED** | — |

## Known limits

* One year of 1h data for the studies, and about two weeks of captured daily data. Statistical power is low; most
  effects below about 1 Sharpe cannot be detected.
* Funding gets stale between captures, so the z score is null at decision time.
* There are 4 breaks in each hourly funding series. They are reported, not filled.
* Workers are not resident processes. Their health comes from heartbeats in scheduled runs.

## Next actions

1. Let capture accumulate. Pre-register S3 only on data captured **after** its registration commit.
2. Owner decisions: enable the TaskStore mirror; apply the JARVIS panel proposal; optionally schedule the
   Command Centre build after the 03:47 job.
