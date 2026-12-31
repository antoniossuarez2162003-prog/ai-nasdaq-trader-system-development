# NASDAQ (MNQ) Strategy Readiness: JARVIS V2

Status on 2026-12-31.

| Item | Status | Evidence |
|---|---|---|
| Any MNQ strategy with a demonstrated edge | **NONE** | v2.0 holdout (3 of 3 lost), Phase N (14 of 14 rejected), JV2 (5 of 5 rejected) |
| Approved for paper trading as an edge | **NO** | there is no CANDIDATE |
| Approved for live trading | **NO (prohibited)** | €0 budget, no broker adapter, no credentials |
| Paper infrastructure | works in simulation | `live/paper.py`, risk engine with signed orders, journal (see `docs/PAPER_TRADING_REPORT.md`) |
| Forward MNQ data | **BLOCKED (data)** | no free exact-contract feed; it needs the user's own no-cost export into the manifest intake |
| Prop-firm paper | **BLOCKED** | the firm's current official rules have not been verified or approved |
| Setup intelligence (advisory) | implemented and tested | `intelligence/setup.py`, `tests/test_intelligence.py` |
| Holdout lock | intact | `data/registry.guard`, quarantine tests, the JV2 reviewer check |
| Frozen baselines EMA_V5B / V5C | unchanged | hashes in the Master Audit |

## Independent review record (Phase K)

| Study | Reviewer | Outcome | File |
|---|---|---|---|
| JV2 H15–H19, run 2026-12-31 | `tools/jv2_mnq_review.py`, deterministic | RUN ACCEPTED AS VALID EVIDENCE; all verdicts REJECTED | `NASDAQ_JV2/runs/jv2_20261231/independent_review.json` (SHA-256 2f5e5f68…f628b82d), copied to USB |
| Phase N H01–H14 | independent review in `docs/phase_n/PHASE_N_REPORT.md` | all rejected | — |

The reviewer can reject a run. It cannot approve a strategy.

## What would change the status

1. The user exports individual MNQ contracts (H1-2027 onwards) from a lawful no-cost source into the manifest
   intake.
2. After about 3–6 months of forward data, a newly registered hypothesis is evaluated **only** on that data.
3. A CANDIDATE then gets a pre-registered stop and sizing design and a forward paper test through the risk
   engine.
4. Live trading is outside the scope of this assignment.
