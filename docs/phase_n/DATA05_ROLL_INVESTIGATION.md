# DATA-05: the NQ proxy and the Z26→H27 roll

Phase N task N2. Source: `reports/phase_n/data05_roll_investigation.json`, produced by
`tools/phase_n_runs.py data05`.

**Purpose.** Data integrity. The run compared prices between sources and re-ran no strategy. It did read the
stored v2.0 holdout trade lists, to re-mark the trades open across the roll (§4); that is a re-reading of
results already published, not a new evaluation. It reads
files that overlap the quarantined holdout window, under the `DATA_INTEGRITY` exemption of
`registry.guard`. Both runs are logged in `reports/phase_n/quarantine_exemptions.jsonl`.

## 1. Question

In v2.0 the final holdout (2026-11-22 → 2026-12-18) used an "NQ proxy" series, because no genuine MNQ export
covered that window. Audit finding DATA-05 suspected that the proxy contained an unadjusted contract roll.
Phase N asked three things:

1. Which contract does the proxy follow?
2. When and where does it switch contracts?
3. How large is the price jump, and which holdout trades did it affect?

## 2. Files compared

| Role | File | SHA-256 (first 12) |
|---|---|---|
| Proxy used by the holdout | `OOS_DATA/NQ_PROXY/NQ_PROXY_1M_20261122_TO_20261217.txt` | 0916444d5b31 |
| NQ1 continuous, raw (holdout window) | `OOS_DATA/NQ_PROXY/NQ1_1M_20261121_TO_20261218.csv` | 1eb43bceee9a |
| NQ1 continuous, raw (Nov 14–18, before any roll) | `OOS_DATA/NQ_PROXY/NQ1_1M_20261114_TO_20261118.csv` | 6929f3f0d91a |
| Yahoo MNQZ26 single contract (Dec 7–14) | `OOS_DATA/YAHOO_CONTRACT/MNQZ26_chunk_20261207_TO_20261214.json` | 1f83cbd36156 |
| Yahoo MNQ=F continuous | `OOS_DATA/MNQ_YAHOO_1M_20261121_TO_20261221.csv` | 0aac2dfc64ed |
| Genuine MNQZ26 export (reference) | `OOS_DATA/MNQ_DEC26_2026_09_TO_11.txt` | 70e497bca3f5 |

## 3. Findings

All differences are close prices, NQ1 minus the other source, on common 1-minute bars.

| Comparison | Common minutes | Median | Share within 2 pt | Steps |
|---|---|---|---|---|
| Proxy vs NQ1 raw | 25,753 | 0.00 | 100 % | none: the proxy **is** raw NQ1 |
| NQ1 vs genuine MNQZ26 (Nov 15–18) | 2,821 | 0.00 | 96.6 % | none |
| NQ1 vs Yahoo MNQZ26 contract (Dec 7–14) | 6,847 | 0.00 | 96.3 % | none: NQ1 is still Z26 until Dec 14 |
| NQ1 vs Yahoo MNQ=F (Nov 22 – Dec 17) | 23,878 | 0.00 | 95.4 % | one step, on Dec 14 (see below) |
| Yahoo MNQ=F vs Yahoo MNQZ26 (Dec 7–13) | 6,841 | 0.00 | 99.99 % | none before Dec 14 |

**The roll.**

* The difference **NQ1 − MNQ=F** steps by −271.25 pt at **2026-12-14 16:31 UTC**: Yahoo's continuous series
  MNQ=F moved up to the H27 price during the Monday session, while NQ1 stayed on Z26.
* **NQ1** opens the next session, **2026-12-14 23:01 UTC** (18:00 ET), with a **+216.75 pt** gap. This is the
  largest session-open gap in the window; the next largest is +123.5. Its offset to MNQ=F goes from −272.75
  before that open to −0.125 after it. NQ1 therefore switched Z26 → H27 at that open **without any
  back-adjustment**. From Dec 15 the two series agree again (median difference 0).
* **The calendar spread** (H27 − Z26) is estimated at **+272.6 pt**. The NQ1 gap of +216.75 is that spread
  plus an ordinary overnight move of about −56 pt.
* **Calendar context:**
  * Z26 expires 2026-12-18.
  * The project's own roll rule (expiry − 8 days) would have rolled on 2026-12-10.
  * The switch happened inside the holdout window, 4 days later than the project rule.

**Other price events (not roll related).**

* NQ1 has a +182.25 pt one-minute move at 2026-12-09 21:42 UTC (16:42 ET).
* The Yahoo MNQZ26 contract shows the same move: the median NQ1 − contract difference on Dec 9 is 0. It is a
  market move, not a splice.
* The single 747.6 pt MNQ=F vs MNQZ26 difference on Dec 18 is a one-minute expiry-day artefact of the
  continuous series. No v2.0 holdout trade was open then.

## 4. Impact on the v2.0 holdout results

Trade lists `reports/real/trades_HOLDOUT_*.csv` were read, not re-run. The holdout stays evaluated once.

| Strategy | Trades | Holdout net | Open across the roll | Net of those trades | Same trades, spread-adjusted | Entered within 24 h after the roll |
|---|---|---|---|---|---|---|
| EMA_V5B | 91 | −1,454.00 | 1 (short, stopped at the roll bar) | −448.50 | +96.75 | 3 trades, +18.00 |
| EMA_V5C | 28 | −290.50 | 0 | 0 | 0 | 1 trade, −24.00 |
| ICT_MTF | 25 | −1,597.00 | 1 (short, stopped at the roll bar) | −341.50 | +203.75 | 2 trades, −803.50 |

Reading the table:

* **Both trades open across the roll were short.** The +216.75 pt splice gap hit their stops at the first H27
  bar. Without the splice they would not have been stopped there. The "spread-adjusted" value marks each
  trade at that bar after subtracting the 272.6 pt spread. It is **not** the trade's true outcome, which is
  unknown because the trade would have continued.
* **Excluding only the two roll-bar losses**, the holdout nets would be:
  * EMA_V5B: −1,005.50;
  * ICT_MTF: −1,255.50;
  * EMA_V5C: unchanged at −290.50.

  All three stay negative. **The v2.0 conclusion "no demonstrated edge" does not depend on DATA-05.**
* **ICT_MTF trades entered after the roll are also contaminated.** Their 4H/1H swing structure was computed
  across an unadjusted 272-point jump, which looks like a bullish break of structure. So the two ICT trades in
  the first 24 h (−803.50) are not clean evidence either way. EMA indicators are contaminated less, but their
  EMAs also needed several hours to absorb the jump.

## 5. Conclusions and data policy

1. **DATA-05 is confirmed across sources.** The proxy is raw NQ1. NQ1 rolled Z26→H27 unadjusted at
   2026-12-14 23:01 UTC, with a calendar spread of about +272.6 pt.
2. **The proxy is not genuine MNQ data.** It is NQ, which quotes the same index at 10× the multiplier and has
   different depth and fills. Its last 4 days are H27, not Z26. Phase N therefore **does not use it**.
3. **The genuine MNQ datasets for research are:**
   * MNQU25: 2025-06-11 → 2025-09-14, one contract, ends after its roll date; see `DATA_INTEGRITY_PHASE_N.md`;
   * MNQZ26: 2026-09-09 → 2026-11-20, one contract, ends before its roll date.

   Each is a single contract, so no roll adjustment is needed inside them. Phase N's two samples are cut from
   these files and contain no roll.
4. **A longer roll-adjusted MNQ history needs data the project does not have.** That would be a continuous
   series with documented roll dates and back-adjustment, built from per-contract exports. This is blocker
   BLK-1 in `PHASE_N_PLAN.md`. The rollover code (`data/rollover.py`) can build a back-adjusted series once
   per-contract files exist. Nothing was bought or downloaded from paid sources.
5. **Audit status.** AUDIT_REPORT DATA-05 is updated from "suspected" to "confirmed: unadjusted Z26→H27 switch
   at 2026-12-14 23:01 UTC; spread +272.6 pt; affects 1 V5B and 1 ICT holdout trade directly; conclusion
   unchanged".
