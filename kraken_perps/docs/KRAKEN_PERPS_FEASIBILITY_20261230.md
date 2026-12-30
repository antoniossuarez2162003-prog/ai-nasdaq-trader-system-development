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
- Nothing here was tested against a live endpoint. No endpoint path, rate limit or contract spec should be coded
  as fact until it has been checked against the live public API (step 1 of section 6).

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
| Retail leverage | **Up to 10x** for EEA clients. The 50x and 100x figures in Kraken's general guides are for non-EEA entities. | [3P], consistent; not seen on a Kraken EU page |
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
| Historical funding rates | `.../derivatives/api/v3/historical-funding-rates?symbol=…`. A guide spells it `historicalfundingrates`. | [K], **path conflict** |
| OHLC candles | Charts API `https://futures.kraken.com/api/charts/v1/trade/{symbol}/{interval}`. Older candles are **not paginated**, so deep history may be unavailable. | [K], [UNVERIFIED] path |
| Streaming | WebSocket `wss://futures.kraken.com/ws/v1` (public feeds: book, ticker, trade) | [K] |
| Rate limits | Public endpoints **do not consume** the private request budget. Private calls get 500 cost units per 10 s. `/history` has its own pool of 100 tokens, refilled 100 per 10 min. Public historical endpoints are rate-limited per IP. | [K] |
| Funding mechanics | Funding is paid **hourly**, from a premium-to-index TWAP. | [K] (older Kraken MTF page), [UNVERIFIED] for current multi-collateral contracts |
| Contract specs for PF_XBTUSD | Figures found (tick 1, min lot 0.0001) come from an older page. **Take specs from the live `/instruments` response, never hard-coded.** | [UNVERIFIED] |

## 5. Feasibility verdict

| Capability | Verdict | Why |
|---|---|---|
| Public market-data capture (instruments, tickers, funding, candles, book) | **Feasible at €0** (pending live check) | Public, unauthenticated, documented, no budget cost |
| Research and backtests on perps | **Feasible, with a data-depth caveat** | Candle history is not paginated, so long history must be built by **forward capture**, like the MNQ Yahoo capture |
| Paper trading | **Feasible only as a local simulator** | No public exchange demo since July 2026 |
| Exchange-side sandbox | **Not available** without qualified-client onboarding | Kraken API team; out of scope |
| Private account access (balances, positions) | **Not started; needs owner approval** | Needs an API key, so it stays blocked by the project rules |
| Live order execution | **Prohibited** | Project rules; not designed or built |
| Cyprus retail eligibility | **Likely, unconfirmed** | No primary source; owner-only check |

## 6. Proposed next steps (awaiting owner approval; nothing below has been built)

1. **Verify endpoints live**: one read-only run against the public endpoints in section 4. Record HTTP status,
   schema and SHA-256 of each response, and correct the paths above.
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
