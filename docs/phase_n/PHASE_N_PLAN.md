# Phase N — Quantitative Edge Discovery: Plan, Guard Rails and Blockers

## 1. Preservation (done before any Phase N work)

* Git tag `v2.0-final` marks the frozen v2.0 state: code, reports and the holdout outcome.
* Phase N writes only to `reports/phase_n/` and `docs/phase_n/`. The originals and `reports/real/` are only
  read. Every Windows patch backs up the files it replaces (`work/patch_backup_*`). The integrity check of the
  337 original files must stay UNCHANGED.
* The frozen baselines (EMA V5/V5B/V5C, ICT_MTF) are **not modified or re-optimised**. Phase N tests new,
  independent hypotheses and diagnoses why the old ones failed.

## 2. Final holdout: permanently quarantined

* Window 2026-11-22 → 2026-12-18 UTC (all sources: NQ proxy, Yahoo, anything else).
* Enforced in code by `data/registry.guard(frame, purpose)`, which raises `QuarantineError` for any research
  frame containing a quarantined bar (`tests/test_quarantine.py`).
* The only exemption is `purpose="DATA_INTEGRITY"`: price comparisons between sources (the DATA-05
  investigation). No strategy or hypothesis is evaluated on that data. Each exempt use is appended to
  `reports/phase_n/quarantine_exemptions.jsonl`.

## 3. Data available (no purchases, no fabricated data)

| Data | Span | Status for Phase N |
|---|---|---|
| MNQZ26 1-minute (NinjaTrader export) | 2026-09-09 → 11-20 | **usable**: genuine single contract, cross-checked against NQ1 |
| MNQU25 1-minute | 2025-06-11 → 09-14 | **usable**: source not recorded, but internally consistent (`DATA_INTEGRITY_PHASE_N.md`) |
| NQ1 continuous, Yahoo MNQ=F and MNQZ26 | 2026-11-21 → 12-21 | quarantined; DATA-05 integrity check only |
| MarketParquet free sample | 5 days, Apr 2026 | not usable: ratio-adjusted, off the tick grid |

**Data budget:** about 115 RTH days of genuine MNQ in two disjoint periods. This limits statistical power. Each
result states its minimum detectable effect.

## 4. Blockers (documented; work continues without them)

| ID | Blocker | Needed for | Who can resolve |
|---|---|---|---|
| BLK-1 | Longer genuine MNQ/NQ intraday history (years, several rolls) | power to detect small effects; regime coverage | user: NinjaTrader historical export, or a free vendor account the user opens. No purchase is made by the agent. |
| BLK-2 | Forward (post-2026-12-18) MNQ 1-minute data | the prospective test of any PROMISING hypothesis | user: NinjaTrader export once enough sessions have passed |
| BLK-3 | ES/YM 1-minute data | SMT divergence (blocked since v2.0) | user export |
| BLK-4 | Tick or bid/ask data | realistic slippage and queue position for limit orders | vendor data; not available free |

## 5. Pipeline (reproducible)

```
python tools/phase_n_runs.py data05      # DATA-05 roll investigation (integrity exemption)
python tools/phase_n_runs.py integrity   # timestamps, sessions, DST, gaps, regimes
python tools/phase_n_runs.py failure     # why V5B, V5C and ICT_MTF failed (existing trade lists)
python tools/phase_n_runs.py ict         # ICT_MTF component diagnostics
python tools/phase_n_runs.py replicate   # every registered hypothesis on both samples
python tools/phase_n_sensitivity.py      # post-review sensitivity run without closed-market bars (not registered)
```

All randomness is seeded. The outputs record input SHA-256s and code hashes.

## 6. Status (2026-12-21)

* **Done:** every stage was run on the research machine (data05, integrity, failure, ict, replicate). Outputs are
  in `reports/phase_n/`, and the documents are listed in `PHASE_N_REPORT.md` §2.
* **Verdict:** no hypothesis passed in both samples. No candidate goes forward.
* **Independent review:** done; 9 findings resolved (`PHASE_N_REPORT.md` §4). The sensitivity run for finding
  R1 changes no verdict.
* **Open:** blockers BLK-1 to BLK-4 above. Each needs data that only the user can export or obtain.
