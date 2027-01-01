# JARVIS Trading Autonomy Policy

It applies to both departments and to the shared layer. Where this policy and any AI output disagree, the policy
wins. Code enforces each rule where noted; otherwise owner approval is required.

## 1. Prohibited (no exception without a new, explicit owner decision)

| Prohibited | How it is enforced |
|---|---|
| Live trading, real exchange or broker orders | no private API or broker adapter exists. Kraken isolation tests ban private-API terms. MNQ orders need HMAC-signed authorisation, and only simulators verify it. The status contract rejects `simulation_only: false`. |
| Autonomous modification of risk limits | `KrakenRiskPolicy` and `RiskConfig` are frozen dataclasses. The Kraken policy refuses leverage above 1x. `review_proposal` rejects override, limit, bypass and force fields. A limit change is a reviewed code change with a new policy hash. |
| Unreviewed code deployment | the PC pulls only pushed commits on `feature/kraken-perpetuals-engine`. Scheduled tasks run fixed tools. No agent writes to JARVIS's own repository or database. |
| AI approving AI output | `advisors.as_approval()` always raises. Kraken reviewers must hold a different role from the owner role. The MNQ reviewer is deterministic and can only reject. |
| Paid APIs, data or cloud services | only public Kraken endpoints, existing local files and local Ollama. The advisors refuse non-loopback hosts. |
| Secrets in code, logs or GitHub | no credentials are requested or stored. A privacy grep runs before every commit. Security tests apply. |
| Tuning on consumed validation or holdout data | MNQ: holdout guard (`QuarantineError`), registration commits, code-hash review. Kraken: pre-registration with the module hash; prefix-invariance tests; the frozen `s2.py` hash. |

## 2. Bounded autonomy that is allowed (Phase N)

| Activity | Bounds |
|---|---|
| Kraken daily job (03:47) | fixed tasks only: `validate_data`, `monitor_funding`, `paper_update` for the two registered benchmark books. Each task is reviewed by kraken-audit. The emergency stop blocks everything except data validation and publishing. |
| Kraken daily capture (03:17) | public endpoints only, write-once day folders, USB mirror with checksums |
| Research cycle (Kraken or MNQ) | started by a human. All stages run; none may be skipped. Registration is committed before results. The best outcome is "candidate for a forward test". |
| Advisory notes | local model; output stored as a note with the prompt hash; never acted on automatically |
| Status and dashboard | read-only aggregation of status files |

## 3. Needs owner approval (not done)

1. Pointing `jarvis_trading/bridge.py` at the live `jarvis.db`. It has been tested against the real class in
   memory only. **Owner decision 2027-01-01: keep the bridge disabled.** No scheduled job or tool writes to
   `jarvis.db`. Enabling it needs a new, explicit owner decision.
2. Applying the proposed JARVIS dashboard panel (`jarvis_trading/proposals/JARVIS_DASHBOARD_PATCH.md`).
3. Any new paper book that is not a benchmark. It requires a published report with `eligible_for_paper`.
4. Prop-firm paper trading. It requires the firm's current official rules, verified.
5. Any change to a risk policy, or merging this branch into `main`.

## 4. Emergency stop

* **Kraken:** it is engaged if `state/EMERGENCY_STOP.json` exists **or** JARVIS `emergency_stop.engaged = 1`. An
  unreadable JARVIS database counts as engaged. There is no reset function; the owner deletes the file.
* **MNQ:** the risk-engine stop works per process. Resetting it needs an operator confirmation string.
* **JARVIS:** owner-controlled. The departments only read it.
