# Proposal: Trading panel in the JARVIS dashboard (NOT APPLIED)

Status: **proposal for owner review**. Nothing in `C:\JARVIS_WORKSPACE\JARVIS_V2` was changed. That repository
has uncommitted work by other agents (48 entries at audit time), so this change must be applied by the owner, or
with the owner's approval, on a clean branch there.

## What it adds

A read-only "Trading" panel in `src/jarvis/dashboard` (served on 127.0.0.1) that shows, for each department, the
same facts as the static Command Centre:
* status age and staleness;
* emergency stop;
* data label (REAL / SIMULATED);
* worker health from heartbeats ("not resident");
* research verdict counts;
* paper books marked SIMULATED;
* live trading PROHIBITED.

## Design

1. A new endpoint, `GET /api/trading/status`, reads the two status files from paths in the JARVIS config:
   ```
   trading_status_files = { kraken = "C:/Users/<user>/KRAKEN_PERPS/status/kraken_status.json",
                            nasdaq = "C:/Users/<user>/JARVIS_TRADING/nasdaq_status.json" }
   ```
   * It validates each file with the same rules as `jarvis_trading/contract.py` (copied, or installed as a
     package; JARVIS must not import the department packages).
   * An invalid or missing file returns `{department, error}`. It never returns placeholder numbers.
2. A front-end panel, `hq/trading.js`, renders the JSON. It has no controls that change anything: no buttons for
   orders, risk or emergency-stop reset.
3. Optional, separately approved: enable `jarvis_trading/bridge.py` against `jarvis.db`, so each daily status
   becomes one `trading.status_report` task with `objective_id = trading:<department>`, visible in the existing
   task views. JARVIS's worker pool must have **no handler** for `trading.status_report`. The bridge drives the
   task to `succeeded` itself, and refuses to touch it if anything else claims it.

## Acceptance tests (to add on the JARVIS side)

* A missing status file → the panel shows "no status document". There are no numbers.
* `simulation_only: false` → the panel shows "invalid".
* A status older than 26 h → STALE badge.
* No route in the panel performs a write. Assert with a test client that only GET routes exist under
  `/api/trading`.

## Why it was not applied

* Rule 15: do not deploy unreviewed code to a live system.
* Rule 5: do not overwrite existing work; the JARVIS repository has uncommitted changes by other agents.
* The audit plan agreed to make no in-place JARVIS edits.
