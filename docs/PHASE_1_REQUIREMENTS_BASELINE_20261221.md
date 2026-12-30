# Phase 1 --- Owner-approved requirements baseline

**Baseline ID:** AT-REQ-BASELINE-2026-12-21  
**Recorded:** 2026-12-21 17:27 Europe/Nicosia (UTC+02:00)  
**Status:** OWNER DECISIONS RECORDED --- DOCUMENTATION BASELINE COMPLETE; IMPLEMENTATION VALIDATION REMAINS OPEN  
**Project:** AI NASDAQ TRADER v2.0  
**Authority:** Explicit owner decisions in the project conversation on 2026-12-21.

## 1. Owner decisions (binding)

| Decision | Approved baseline | Requirement |
|---|---|---|
| Account environments | Both personal futures accounts and prop-firm evaluation accounts | Support both as separate configuration and policy environments. |
| Development budget | EUR 0 | No paid subscriptions, datasets, APIs, cloud compute, software, or services. Use existing local resources and only lawful free resources. |
| Trading sessions | All sessions | Research coverage must include all supported CME Globex/session-calendar segments, including Asia, London, New York pre-market, NY AM and NY PM, plus overnight/other defined segments. |
| Primary instrument | MNQ futures | MNQ is the primary instrument for strategy research, simulation, risk arithmetic and reporting. |
| Reference instruments | NQ, ES and MES | Use only for explicitly defined cross-market/context features; never silently substitute their prices or volume for MNQ. |
| Initial operating mode | Research, backtest, replay and paper/simulation only | No live broker connection or real order submission. |
| Technology baseline | Python; TradingView for charting/research; Tradovate remains a possible future execution venue | No new paid dependency. Execution remains broker-independent and simulated. |

These choices supersede any earlier ambiguity about account scope, development budget, or session coverage. They do not authorize live trading, spending, or changes to frozen strategy hypotheses.

## 2. Account-environment requirements

### 2.1 Personal futures accounts
- Provide a distinct personal-account configuration and risk profile.
- Do not assume an account balance, broker, leverage, commission schedule, or buying-power rule that the owner has not supplied and verified.
- Risk sizing must use the verified account equity and verified broker costs before any paper configuration is treated as representative.
- Personal account settings must not be inherited from prop-firm templates.

### 2.2 Prop-firm evaluation accounts
- Provide a separate configuration per firm, product, account size and rule-set version.
- Treat existing `EVAL_50K_TEMPLATE` and `EVAL_100K_TEMPLATE` as examples only, not verified rules for any named firm.
- Before a firm's paper evaluation profile is enabled, require a dated, source-backed rule record covering trailing/static drawdown, daily loss, consistency rules, position limits, permitted instruments, session restrictions, news restrictions, fees and payout/evaluation conditions where relevant.
- If a material rule is unknown, stale or contradictory, fail closed and block that prop profile.
- Never assume that one prop firm's rules apply to another firm.

### 2.3 Isolation and safety
- Personal and prop configurations must have separate immutable risk settings, account identifiers (non-secret internal aliases), journals and reports.
- A strategy or AI component cannot choose or loosen account risk settings.
- No credentials are to be stored in source code, project documents, logs or backups.
- No live broker adapter is authorized by this baseline.

## 3. Session coverage requirements

- The research and data layer must represent all sessions supported by the project calendar, not just NY AM.
- Required coverage includes Asia, London, New York pre-market, NY AM and NY PM, plus overnight/other Globex periods classified by the session calendar.
- Session boundaries must be timezone-aware using `America/New_York`; daylight-saving transitions must not rely on fixed UTC offsets.
- Preserve the CME trading-date convention and maintenance/weekend/holiday gap classification documented in `DATA_DICTIONARY.md`.
- Reports must show performance and sample size by session and by strategy, including sessions with zero trades.
- A strategy's existing session/time filters remain part of that strategy's frozen specification. ---All sessions--- means the system can study and report all sessions; it does **not** mean every strategy is automatically enabled in every session.
- Any expansion of a strategy into a new session is a new, separately versioned and preregistered hypothesis. Do not tune existing strategies on already-consumed DEV, VAL or holdout data.

## 4. Zero-budget requirements

- Total incremental development spend is EUR 0.
- Do not start a paid trial, subscribe, purchase market data, incur API charges, provision paid cloud resources, or enable metered services.
- Prefer local computation and already-installed software.
- External data may be used only when access is lawful, the source terms permit the intended research use, provenance is recorded, and no payment or hidden usage charge is incurred.
- If suitable free data is unavailable, record the data gap and request owner direction; do not silently substitute lower-quality data or fabricate bars.
- Any future proposal that would exceed EUR 0 is out of scope until the owner changes this decision explicitly.

## 5. Instrument and data integrity

- MNQ remains the source of truth for MNQ performance. NQ proxy data, continuous contracts, Yahoo-derived data, synthetic data and unverified contract files must be labelled and quarantined from genuine MNQ evidence.
- Never mix NQ prices/volume into MNQ results without an explicitly documented and validated transformation; never report proxy results as MNQ results.
- Retain contract identifiers, timestamps, timezone, bar convention, source, licensing/access basis, row counts, gaps, roll treatment and SHA-256 provenance for every dataset.
- Keep the existing final holdout locked and unused. New strategy research requires pre-registration and genuinely untouched data.
- The Phase N report identifies 2026-12-22 as the earliest clean forward-data start after the prior data inspection. Preserve that boundary unless a new audit establishes otherwise.

## 6. Strategy and research requirements

- Preserve all original project files, frozen baselines, prior reports, rejected hypotheses and their results.
- Keep EMA V5/V5B/V5C, ICT/SMC and each library strategy as separate hypotheses with independent results.
- No claim of profitability or demonstrated edge unless a preregistered candidate passes untouched out-of-sample, robustness, cost-stress and risk-of-ruin criteria.
- No ML or LLM component may override deterministic risk, create authorization, or submit an order. AI remains advisory.
- Strategy research must include all-session descriptive analysis while controlling for sample size, multiple testing, regime dependence, costs and execution assumptions.
- No parameter tuning on the consumed holdout. Session expansion or a changed rule requires a new hypothesis and fresh data.

## 7. Risk, execution and operating-mode requirements

- The deterministic risk engine remains the only authorization boundary for simulated orders.
- Preserve no-martingale, immutable risk configuration, bracket protection, stale-feed handling, reconciliation, emergency stop, audit journal and fail-closed behavior.
- Existing MNQ contract arithmetic remains $2.00 per point, 0.25-point tick and $0.50 per tick.
- Research profiles are not paper-account profiles. Account-specific costs and rules must be verified before account-level paper testing.
- Simulation/paper only. Live trading remains disabled and requires a separate future authorization, independent review and deployment-readiness decision; this baseline grants none.

## 8. Required deliverables and acceptance criteria

Phase 1 requirements baseline is accepted as documented when:
1. The owner decisions in --1 are recorded verbatim in the project requirements.
2. Personal and prop-firm environments are specified separately, with fail-closed handling of unknown firm rules.
3. All-session research coverage and the distinction between research coverage and strategy eligibility are explicit.
4. The EUR 0 constraint prohibits paid data, APIs, services and cloud usage without a later owner decision.
5. MNQ/proxy separation, provenance, holdout protection and no-look-ahead requirements remain explicit.
6. Simulation-only operation and the deterministic risk boundary remain explicit.
7. The baseline and referenced documentation are timestamped, backed up to the project USB and SHA-256 verified.

**Status:** Items 1-7 are satisfied: the owner decisions are documented, the requirements references are updated, and the complete documentation snapshot was copied to the project USB with 27 files SHA-256 compared against the source and zero mismatches. The USB manifest is stored alongside the snapshot. Code-level enforcement, test coverage for account isolation and all-session reporting, and any forward paper period are subsequent implementation/validation work; they are not falsely marked complete by this requirements document.

## 9. Known project status at baseline

- The existing v2 system is a research/backtest/replay/simulation system; it is not approved or technically enabled for live trading.
- The latest recorded research conclusion is **no demonstrated MNQ edge**. Phase N rejected all 14 tested hypotheses across the two reviewed samples; the prior holdout remains spent and locked.
- Existing engineering tests and replay parity do not establish profitability or a live-feed forward paper record.
- The Phase O data-acquisition work is separate from this requirements baseline and must obey the zero-budget rule.

## 10. Change control

Any change to account scope, budget, sessions, instrument priority, operating mode or risk authority requires an explicit owner decision, a dated decision-log entry, updated requirements, regression tests where applicable, a USB backup and SHA-256 verification. Existing research results and frozen originals must never be rewritten to fit a new decision.
