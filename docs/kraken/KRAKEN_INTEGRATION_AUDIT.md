# Kraken Perpetuals: Integration Audit

Status on 2026-12-31. Branch `feature/kraken-perpetuals-engine`. Simulation only.

| Area | Finding | Evidence |
|---|---|---|
| Provider and regulation | EEA derivatives are provided by Payward Europe Digital Solutions (CY), CySEC 342/17. Cyprus retail eligibility is **likely but unconfirmed**; only the owner can check. | `kraken_perps/docs/KRAKEN_PERPS_FEASIBILITY_20261230.md` §1–2 |
| Exchange demo | the public demo was decommissioned on 2026-07-14, so paper trading must run in a local simulator | same, §3 |
| Public data | instruments, tickers, order book, funding history (hourly) and chart candles. Live-checked; free; no key. | same, §4 and §7; `kraken_perps/docs/ENDPOINT_CHECK_20261230.json` |
| Fees | public fee schedules: Kraken Pro 0.02 % maker / 0.05 % taker; Kraken app 0.25 % / 0.25 %. The engine takes the schedule as an input. | same, §9; `fees.py` |
| Private API | **not implemented, and not allowed.** No keys requested. An isolation test bans private-API terms in the package. | `tests/test_isolation.py` |
| Separation from MNQ | separate package, risk engine, account model, configuration and simulator. Neither imports the other. | isolation tests on both sides |
| Daily capture | scheduled on the owner's PC at 03:17. 15 days captured (2026-12-16 → 12-30), all 15 mirrored to USB with checksums. | `kraken_status.json` → `capture` |
| Department | ledger, 7 workers, risk engine, emergency stop, paper engine, 8-stage research loop, daily job at 03:47 | `kraken_perps/src/kraken_perps/dept/` |
| Research | S1: 4 rules, none advanced (smallest Holm p 0.86). S2: funding extremes, 4 tests, all REJECTED, audit 10/10. | `kraken_perps/docs/studies/S1_RESULTS_20261230.md`, `docs/studies/S2_RESULTS_20261231.md` |

## Blockers

* Exchange-side testing would need qualified-client onboarding. This is out of scope.
* Account eligibility, fee schedule and leverage can only be checked by the owner in their own account. That is
  not needed for simulation.
* Funding data goes stale between captures, so `z_at_next_decision` is null when the latest funding is too old.
  This is shown honestly.
