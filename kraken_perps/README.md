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
| `public_client.py` | GET-only client for `futures.kraken.com`. An allowlist covers instruments, status, tickers, order book, funding history and charts; everything else is refused before any request. Requests are spaced and every response is hashed. |
| `capture.py` | Saves each response byte-for-byte into a **new** run folder (never overwritten) with a `manifest.json` of URL, time and SHA-256. Loading re-hashes everything, drops still-forming candles and reports gaps. Nothing is filled or repaired. |
| `market_data.py` | Candle and funding parsing. Inconsistent or conflicting data raises. |
| `contracts.py` | Contract spec from an `/instruments` snapshot, using the **platform-specific retail margin schedule** (default `europa`). It never falls back to the generic margin levels. Leverage is hard-capped at 10x. |
| `sim.py` | Deterministic simulator: next-bar-open fills with slippage and taker fee, hourly funding, conservative liquidation, leverage and position caps, and daily-loss and drawdown kill switch. |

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
    --funding data/funding_PF_XBTUSD_<stamp> --hold 0.01
python -m pytest
```

`engine-check` runs a flat or fixed-hold position to exercise the engine. **It is not a trading strategy and its
result says nothing about profitability.**

## Known assumptions and limits

- **Fees** default to 0.05% taker, an assumption not checked against Kraken's current EEA fee schedule. Every
  result records `fee_source`.
- **Platform:** `europa` as the EEA platform is inferred from the live data, not documented by Kraken.
- **Collateral:** a single USD balance. Multi-collateral haircuts are not modelled.
- **Prices:** funding and liquidation use trade candles as a mark-price proxy. Liquidation fills at the bar's
  adverse extreme, which overstates losses.
- **Orders:** market orders only (no maker fills or limit orders yet).
