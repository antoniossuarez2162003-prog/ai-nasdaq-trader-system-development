# kraken_perps

A research engine for Kraken's linear perpetual futures. It is **simulation only**: it reads Kraken's public
market data and simulates trading locally. There is no account access, no credentials, no request signing and no
order submission, and tests enforce this. It is fully separate from the MNQ project (`src/nasdaq_trader`):
neither imports the other, and they share no data, configuration, limits or holdout.

Background and evidence: `docs/KRAKEN_PERPS_FEASIBILITY_20261230.md` (feasibility, Cyprus/EEA eligibility,
live endpoint check).

## Layout

| Module | What it does |
|---|---|
| `public_client.py` | GET-only client for `futures.kraken.com`. An allowlist covers instruments, status, tickers, order book, funding history, fee schedules and charts; everything else (including the private `/feeschedules/volumes`) is refused before any request. Requests are spaced and every response is hashed. |
| `capture.py` | Saves each response byte-for-byte into a **new** run folder (never overwritten) with a `manifest.json` of URL, time and SHA-256. Loading re-hashes everything, drops still-forming candles and reports gaps. Nothing is filled or repaired. |
| `market_data.py` | Candle and funding parsing. Inconsistent or conflicting data raises. |
| `contracts.py` | Contract spec from an `/instruments` snapshot, using the **platform-specific retail margin schedule** (default `europa`). It never falls back to the generic margin levels. Leverage is hard-capped at 10x. |
| `fees.py` | Fee schedules from the public `/feeschedules` endpoint (percent converted to fractions), tiered by trailing 30-day volume, with maker rebates. |
| `sim.py` | Deterministic simulator: market orders at the next open with slippage; post-only and regular limit orders with a trade-through fill rule; maker and taker fees from the schedule; hourly funding; conservative liquidation; leverage and position caps; daily-loss and drawdown kill switch. |

## Usage

Captured data is market data: keep it out of git (`kraken_perps/data/` is ignored).

```bash
cd kraken_perps
export PYTHONPATH=src
python -m kraken_perps capture-specs --out data
python -m kraken_perps capture-funding --symbol PF_XBTUSD --out data
python -m kraken_perps capture-candles --symbol PF_XBTUSD --interval 1h --start 2026-12-01 --end 2026-12-30 --out data
python -m kraken_perps verify data/PF_XBTUSD_trade_1h_<stamp>
python -m kraken_perps engine-check --specs data/instruments_<stamp> --candles data/PF_XBTUSD_trade_1h_<stamp> \
    --funding data/funding_PF_XBTUSD_<stamp> --fees data/feeschedules_<stamp> --hold 0.01
python -m pytest
```

`engine-check` runs a flat or fixed-hold position to exercise the engine. **It is not a trading strategy and its
result says nothing about profitability.**

## Known assumptions and limits

- **Fees** come from Kraken's published schedules. On 2026-12-30 Kraken Pro / API ("Linear Multi-Collateral
  Rebate Fees") was 0.02% maker / 0.05% taker at the entry tier, and the Kraken app ("Consumer Linear Fees") was
  0.25% / 0.25%. Which applies depends on how the account trades. Kraken Pro is the default; pass
  `--fee-schedule "Consumer Linear Fees"` for the app. The account's real 30-day volume is private, so it is an
  input (`--prior-volume`, default 0). Promotions such as fee-free periods are not modelled.
- **Platform:** `europa` as the EEA platform is inferred from the live data, not documented by Kraken.
- **Collateral:** a single USD balance. Multi-collateral haircuts are not modelled.
- **Prices:** funding and liquidation use trade candles as a mark-price proxy. Liquidation fills at the bar's
  adverse extreme, which overstates losses.
- **Limit orders:** candles show nothing about queue position, so a resting order fills only when the price
  trades through it by a tick, and fills all-or-nothing at its limit price. This understates fills; it never
  fills an order the market didn't clearly reach. The post-only check uses the bar close, not the real best
  bid/ask. Only one working order at a time; no partial fills or reduce-only flag yet.

## Studies

| Study | Status |
|---|---|
| S1: four daily rules on BTC and ETH perpetuals (`docs/studies/`) | Pre-registered, then run. **No rule passed discovery**; confirmation not run. |

## Daily capture (running on the owner's PC since 2026-12-30)

`tools/daily_capture.py` runs once a day as the Windows scheduled task `KrakenPerpsDailyCapture`:

- **When:** 03:17 local time. It runs late if the PC was off, and catches up to 14 missed days.
- **What:** for PF_XBTUSD and PF_ETHUSD, the funding history plus 1h trade, 1h mark and 1m trade candles for each
  completed UTC day, and instrument and fee-schedule snapshots.
- **Where:** `<USER_HOME>\KRAKEN_PERPS\capture\data\<day>`, mirrored to `<USB_ROOT>\KRAKEN_PERPS_CAPTURE\<day>`.
  Every file is re-hashed on the USB and the day is marked `MIRROR_VERIFIED.json`. Nothing is overwritten. If
  the USB is absent, mirroring is skipped and done on a later run.
- **Size:** about 3 MB per day (about 1.1 GB per year).
- **Log:** `<USER_HOME>\KRAKEN_PERPS\capture\logs\capture.log`. A non-zero exit code means a day or a mirror
  failed and will be retried.
- **Code:** a clone of this branch in `<USER_HOME>\KRAKEN_PERPS\repo`, run with the system Python (standard
  library only). Update it with `git pull` there.
- **Stop it:** `Disable-ScheduledTask -TaskName KrakenPerpsDailyCapture`, or remove it with
  `Unregister-ScheduledTask`.

First run: 14 days (2026-12-16 → 2026-12-29), 140 requests, 0 failures, 0 gaps, all 14 days verified on the USB.
