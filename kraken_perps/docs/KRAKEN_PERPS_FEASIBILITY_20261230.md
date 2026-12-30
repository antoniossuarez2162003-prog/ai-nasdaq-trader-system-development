# KRAKEN_PERPS_ENGINE_AUDIT_BUILD_20261230 — Stage 1: Feasibility report

Date: 2026-12-30. Status: **research only. No credentials requested, no account access, no orders, no live execution.**
Scope: Kraken API feasibility and Cyprus derivatives eligibility, before any private account access is designed.
Separation: everything Kraken-related lives under `kraken_perps/`. It does not import `nasdaq_trader` and shares no
data, configuration, risk limits or holdout with the MNQ project.

## 0. How this was researched, and its limits

- Sources were web searches that returned Kraken's own pages (docs.kraken.com, support.kraken.com, blog.kraken.com)
  and third-party reporting. **I could not open Kraken's pages directly**: the fetch tool could not reach the
  `kraken.com` hosts, and a probe of the public endpoints from the owner's PC was not run. Every fact below is
  therefore from search-result excerpts, and is labelled:
  - **[K]** stated on a Kraken-owned page (seen through search excerpts)
  - **[3P]** third-party only (news, reviews, SDK changelogs)
  - **[UNVERIFIED]** conflicting or inferred; must be checked before it is relied on
- **Update, same day:** the public endpoints were then checked live (section 7). Where the check and the
  sections below disagree, section 7 wins.

## 1. Who provides Kraken derivatives in the EEA

| Fact | Status |
|---|---|
| EEA derivatives are provided by **Payward Europe Digital Solutions (CY) Limited**, authorised by the **Cyprus Securities and Exchange Commission (CySEC), licence 342/17**, a MiFID II investment firm. | [K] |
| Kraken acquired this Cyprus investment firm in early 2025. | [3P] |
| Regulated perpetual and fixed-maturity crypto futures launched for retail and institutional EEA clients in May 2025. | [3P] (CoinDesk, 2025-05-20) |
| BTC and ETH options were added for eligible EEA clients in 2026. | [3P], [UNVERIFIED] (one report conflicts) |
| Kraken's spot business in the EU runs under a different (MiCA) authorisation. Derivatives are a separate, MiFID II regime. | [K]/[3P] |

## 2. Cyprus derivatives eligibility

| Question | Finding | Status |
|---|---|---|
| Is Cyprus covered? | Kraken offers derivatives "in EEA countries where Kraken offers derivatives". It publishes no country list that I could find. Cyprus is an EEA state and the provider is licensed in Cyprus, so eligibility is **likely but not confirmed**. | [UNVERIFIED] |
| Onboarding requirements | Full identity verification, a tax identification number, client classification (retail or professional), and a **MiFID II appropriateness assessment** (knowledge and experience questionnaire) before access. | [3P] (consistent across sources) |
| Retail leverage | **Up to 10x** for EEA clients. The 50x and 100x figures in Kraken's general guides are for non-EEA entities. | [3P]; **supported by the live API** (section 7: `europa` retail initial margin is 10%) |
| Who can confirm | Only the account owner, by checking in the Kraken app (with Cyprus residency) whether Futures is offered and by passing the appropriateness test. **This is not needed for research or paper work and is not part of this stage.** | — |

Conclusion: a Cyprus-resident retail client can **probably** access Kraken's EEA perpetuals at up to 10x after the
appropriateness test. Neither point is confirmed from a primary source. No decision should rest on them until the
owner checks them directly.

## 3. Testing / demo environment

| Fact | Status |
|---|---|
| The public demo at `demo-futures.kraken.com` was **decommissioned at 13:00 UTC on Monday 14 July**. A testing environment remains only for **qualified clients**, through onboarding with Kraken's API team. | [K] (the page shows no year) |
| The year was 2026; the demo host now redirects to Kraken's website and has no public replacement. Open-source SDKs removed their demo support. | [3P] (SDK changelogs and issues) |
| Some Kraken docs pages still describe the demo as available. | [UNVERIFIED]: outdated pages |

**Implication:** there is no free exchange-side paper environment. Paper trading has to be **our own deterministic
simulator** fed by Kraken's public market data. That matches the project's rules anyway: no account, no keys.

## 4. Public market data (no account needed)

| Data | Endpoint as documented (production) | Status |
|---|---|---|
| Instrument list and specs (tick size, contract size, type) | `https://futures.kraken.com/derivatives/api/v3/instruments` | [K] |
| Tickers (mark, index, funding, open interest) | `https://futures.kraken.com/derivatives/api/v3/tickers` | [K] |
| Order book | `https://futures.kraken.com/derivatives/api/v3/orderbook?symbol=…` | [K] |
| Historical funding rates | `.../derivatives/api/v3/historical-funding-rates?symbol=…` (also `/api/v4/historicalfundingrates`). The v3 spelling without hyphens returns **404**. | **Live-checked** |
| OHLC candles | Charts API `https://futures.kraken.com/api/charts/v1/{trade|mark|spot}/{symbol}/{interval}?from=&to=` (seconds). At most 2,000 candles per request; older history **is** reachable by time range. | **Live-checked** |
| Streaming | WebSocket `wss://futures.kraken.com/ws/v1` (public feeds: book, ticker, trade) | [K] |
| Rate limits | Public endpoints **do not consume** the private request budget. Private calls get 500 cost units per 10 s. `/history` has its own pool of 100 tokens, refilled 100 per 10 min. Public historical endpoints are rate-limited per IP. | [K] |
| Funding mechanics | Funding is paid **hourly**, from a premium-to-index TWAP. | **Live-checked**: hourly timestamps in the funding history |
| Contract specs for PF_XBTUSD | See section 7. **Take specs from the live `/instruments` response, never hard-coded.** | **Live-checked** |

## 5. Feasibility verdict

| Capability | Verdict | Why |
|---|---|---|
| Public market-data capture (instruments, tickers, funding, candles, book) | **Feasible at €0** (pending live check) | Public, unauthenticated, documented, no budget cost |
| Research and backtests on perps | **Feasible** | Candle history reaches back by time range (PF_XBTUSD hourly candles back to at least January 2023; funding history about one year per request) |
| Paper trading | **Feasible only as a local simulator** | No public exchange demo since July 2026 |
| Exchange-side sandbox | **Not available** without qualified-client onboarding | Kraken API team; out of scope |
| Private account access (balances, positions) | **Not started; needs owner approval** | Needs an API key, so it stays blocked by the project rules |
| Live order execution | **Prohibited** | Project rules; not designed or built |
| Cyprus retail eligibility | **Likely, unconfirmed** | No primary source; owner-only check |

## 6. Proposed next steps (steps 2–5 built on 2026-12-30, see section 8)

1. ~~**Verify endpoints live**~~: **done** (section 7).
2. **Package skeleton** `kraken_perps/` with its own `src/`, `tests/` and README. Add a test that fails if anything
   under `kraken_perps/` imports `nasdaq_trader`, or the reverse.
3. **Public data capture**: instruments, funding history, candles and tickers. Files are written exclusively and
   hashed. No gap filling, and still-forming candles are excluded (the same rules as the MNQ capture).
4. **Contract model**: specs loaded from `/instruments` snapshots, with tick, contract size, margin and leverage cap
   (10x retail EEA as a hard ceiling), hourly funding accrual, fees and liquidation price.
5. **Deterministic simulator and risk engine**: kill switch, daily loss limit, max leverage, funding and fee costs.
   An `assert_simulation_only()` equivalent, and no private-endpoint client in the code at all.
6. **Only after a separate approval**: a design for **read-only** private access (balances and positions only).
   The owner would create any key, with withdrawal and trading permissions disabled. Live trading stays out of scope.

## 7. Live endpoint check (2026-12-30, about 20:10 UTC)

Method: 15 plain public GET requests to `futures.kraken.com`, with no keys, no account and a generic user agent.
Script: `kraken_perps/tools/public_endpoint_check.py`. Each URL, HTTP status, size and SHA-256 is recorded in
`kraken_perps/docs/ENDPOINT_CHECK_20261230.json`. The raw responses are market data, so they are kept out of git.

| Endpoint | Result |
|---|---|
| `/derivatives/api/v3/instruments` | 200. **206 instruments**, all `flexible_futures` (multi-collateral), all tradeable; **188 are `PF_` perpetuals** |
| `/derivatives/api/v3/instruments/status` | 200. 206 entries with dislocation and extreme-volatility flags |
| `/derivatives/api/v3/tickers` | 200. Mark, index, last, bid/ask, funding rate and prediction, open interest, 24h volume |
| `/derivatives/api/v3/orderbook?symbol=PF_XBTUSD` | 200. Full book (1,688 bids and 1,861 asks). **The lists are not sorted best-first**, so the best price must be computed |
| `/derivatives/api/v3/historical-funding-rates?symbol=PF_XBTUSD` | 200. 9,080 **hourly** records, 2025-12-17 → 2026-12-30. Each has `fundingRate` (absolute) and `relativeFundingRate` |
| `/derivatives/api/v3/historicalfundingrates?...` | **404**. The unhyphenated path is wrong |
| `/derivatives/api/v4/historicalfundingrates?...` | 200, same data as the hyphenated v3 path |
| `/api/charts/v1/` | 200: `["mark", "spot", "trade"]` |
| `/api/charts/v1/{trade,mark}/PF_XBTUSD/{1m,1h}` | 200. 2,000 candles by default (1m covers about 33 hours) |
| Same, with `?from=&to=` | 200. **January 2023 hourly (745 bars) and June 2026 one-minute data were returned**, so deep history is reachable |
| `/api/history/v2/market/PF_XBTUSD/executions` | 200. 1,000 trades per page plus a `continuationToken` (paginated) |

**PF_XBTUSD contract (live):** BTC/USD, linear, tick size 1 USD, contract size 1 (BTC), trade precision 4 decimals
(minimum 0.0001 BTC), max position 1,600, funding coefficient 8, max relative funding 0.5%, `countriesBanned: []`.

**Margin and eligibility evidence (live):**
- `marginSchedules` are published **per platform**. For the `europa` and `europa_crypto` platforms the **retail**
  initial margin is **10%** (that is, 10x maximum), maintenance 5%, with higher margin at larger sizes. The
  generic `retailMarginLevels` field (1% initial, 100x) does **not** match this and must not be used for an EEA
  account.
- **Inference [UNVERIFIED]:** `europa`/`europa_crypto` look like the EEA platforms and `payward_digital_solutions`
  like the Cyprus entity (it is permitted on all 206 instruments). This matches the 10x EEA cap but is not
  documented.
- **Country bans:** the only `countriesBanned` value on any instrument is `GB` (9 instruments). **Cyprus (CY) is
  banned on none.** That supports, but does not prove, Cyprus eligibility; account-level onboarding still decides.

**Corrections to the first version of this report:**
1. The historical-funding path is `historical-funding-rates` (v3) or `historicalfundingrates` (v4), not v3
   unhyphenated.
2. Candle history **is** reachable by time range. Long backtests do not depend on forward capture alone.

**Engine requirements that follow:** read contract specs and the **platform-specific retail margin schedule**
from `/instruments` snapshots; cap leverage at the stricter of 10x and the schedule; accrue funding hourly using
`relativeFundingRate`; compute best bid/ask instead of trusting list order; respect the dislocation and
extreme-volatility flags (margin multiplier) from `/instruments/status`.

## 8. Build status (2026-12-30)

Steps 2–5 are built in `kraken_perps/src/kraken_perps` (see `kraken_perps/README.md`). Step 6 (read-only
private access) is **not** started and still needs separate approval.

- **Tests:** 49 passed, 0 failed. They cover MNQ isolation in both directions, absence of private-API code,
  allowlist refusals, hashing, forming-bar exclusion, tamper detection, gap reporting, margin-schedule selection,
  the 10x cap, no lookahead, funding sign and missing-funding reporting, fees, liquidation, kill switch,
  position flips and determinism.
- **Real-data run:** PF_XBTUSD hourly candles for 2026-12-01 → 2026-12-30 19:00 UTC (716 bars, 0 gaps, 1 forming
  bar excluded) and one-minute candles for 2026-12-28 → 2026-12-30 (4,101 bars, 0 gaps).
  - Holding 0.01 BTC on 1,000 USD tripped the 3% daily-loss kill switch on 2026-12-02 and was flattened at the
    next open. Final equity was 962.69: price P&L −36.45, fees −0.58, funding −0.28.
  - An independent recalculation from the raw files, without the simulator, matched every figure.
  - This is an engine check, not a strategy result.

## 9. Fees and limit orders (2026-12-30)

**Fees, from Kraken's public `/derivatives/api/v3/feeschedules` endpoint** (live; values in percent). There are
7 schedules:

| Schedule | Entry tier maker / taker | Top tier |
|---|---|---|
| Linear Multi-Collateral Rebate Fees (Kraken Pro / API) | 0.02% / 0.05% | −0.006% / 0.0125% at $5bn+ 30-day volume |
| Consumer Linear Fees (Kraken app) | **0.25% / 0.25%** | single tier |
| MTF, inverse and incentive variants | 0.02% / 0.05% | similar tiers |

Third-party sources agree (Kraken Pro futures 0.02%/0.05%; Kraken app perps 0.25% to open and to close). Which
schedule an EEA account gets is shown only in the account itself, so the engine takes the schedule as an input,
with Kraken Pro as the default. **The earlier 0.05% taker assumption was right for Kraken Pro but five times too
low for the app.** On the PF_XBTUSD engine check, fees were 0.58 (Pro) against 2.88 (app) on 1,152.75 traded.

**Limit orders** are now simulated: post-only and regular, cancel and replace, expiry, and maker rebates. Fills
follow a trade-through rule (see `sim.py`). A real-data check (a buy 1% below the first close on PF_XBTUSD 1h)
filled on exactly the bar and price an independent calculation predicted, with the maker fee.

Tests: 66 passed.

Sources: [Kraken Pro fees](https://www.kraken.com/pro/fees),
[Kraken vs Kraken Pro](https://www.kraken.com/learn/kraken-vs-kraken-pro),
[Datawallet: Kraken fees explained](https://www.datawallet.com/crypto/kraken-fees-explained),
[Milk Road: Kraken review](https://milkroad.com/reviews/kraken/).

## Sources

- Kraken blog: [Europe's largest regulated futures offering](https://blog.kraken.com/news/euro-reg-futures)
- Kraken: [How Kraken is regulated](https://www.kraken.com/learn/how-kraken-is-regulated)
- Kraken support: [What are derivatives? EEA client FAQ](https://support.kraken.com/se/articles/what-are-derivatives-eea)
- Kraken support: [API testing environment (derivatives)](https://support.kraken.com/articles/360024809011-api-testing-environment-derivatives)
- Kraken docs: [Futures introduction](https://docs.kraken.com/exchange/guides/futures/introduction)
- Kraken docs: [Futures rate limits](https://docs.kraken.com/api/docs/guides/futures-rate-limits)
- Kraken docs: [Historical data guide](https://docs.kraken.com/exchange/guides/general/historical-data)
- Kraken docs: [Historical funding rates](https://docs.kraken.com/api-reference/historical-funding-rates/historical-funding-rates)
- Kraken docs: [Get instruments](https://docs.kraken.com/api-reference/instrument-details/get-instruments.md)
- Kraken docs: [Market candles](https://docs.kraken.com/api-reference/candles/market-candles.md)
- Kraken support: [Linear multi-collateral perpetual contract specifications](https://support.kraken.com/hc/en-us/articles/4844359082772-Linear-Multi-Collateral-Perpetual-Contract-Specifications)
- Kraken MTF support: [contract specifications](https://support.mtf.kraken.com/hc/en-us/articles/25499987607837)
- Kraken support: [Kraken perpetual futures guide](https://support.kraken.com/articles/kraken-perps)
- CoinDesk: [Kraken rolls out regulated crypto derivatives in Europe](https://www.coindesk.com/business/2025/05/20/kraken-rolls-out-regulated-crypto-derivatives-in-europe)
- Investing.com: [Kraken Futures EU review](https://www.investing.com/brokers/reviews/kraken-futures-eu)
- TradingView/FinanceMagnates: [Kraken brings BTC and ETH options to EEA](https://www.tradingview.com/news/financemagnates:5dc67edc7094b:0-kraken-brings-btc-and-eth-options-to-eea-under-cyprus-licence/)
- GitHub: [python-kraken-sdk issue #479, demo retired](https://github.com/btschwertfeger/python-kraken-sdk/issues/479)
- GitHub: [sieblyio/kraken-api v1.1.7, demo retired](https://github.com/sieblyio/kraken-api/releases/tag/v1.1.7)
- The Crypto Register: [Kraken and MiFID II](https://thecryptoregister.com/eu/derivatives/kraken)
