# Data sources

What each connector fetches, whether it needs a free key, the limits this app enforces, the license, and the status today. Keys live only in the environment (or `.env`, which is not committed).

`flask data refresh-sources` (or `make refresh`) ensures the catalog below and refreshes every row whose connector is configured. It also refreshes any series with an enabled schedule, and any Tiingo series already stored when `TIINGO_API_KEY` is set. Enabled apps may add a `refresh.prepare` or `refresh.finish` hook (Portfolio holdings and World Data feeds are other lanes; this command calls the hook when that module exists).

Every request goes through the core connector client: allowlist, daily budget, rate limit, redirect guard, redaction, and the connector response size cap (`max_body_bytes`, 50 MB by default, 20 MB for the Pink Sheet). Numbers from a response are parsed with `parse_finite` or `finite_or_skip`. A non-finite value is dropped, not stored.

It is safe to run again: observations upsert. A source that fails is logged and the rest still run. A source with no key is skipped, not failed.

`CONNECTOR_ALLOW_NETWORK` defaults to false. With it false, the client refuses to connect and the command reports those rows as failed. Only Danny turns live fetch on. Tests replay recorded responses and never open these URLs.

Demo and fake rows store `metadata.example` (fake series also store `metadata.fake`). Pages use core `data_badge`: example data, or recorded when `metadata.source` and `metadata.recorded_at` are both set. Live data shows no badge. A successful refresh clears `example`. `make demo` puts the example flag back on the BLS fixture copy.

## Keyless (works with no key)

| Source | What it fetches | Free key | Rate limits this app uses | License | Status |
|---|---|---|---|---|---|
| BLS | Public Data API v1 time series. Catalog ids: `CUUR0000SA0` (CPI-U, all items) and `LNS14000000` (unemployment rate). Optional key switches to v2. | No. Optional key: [BLS registration](https://data.bls.gov/registrationEngine/) raises the cap from 25 to 500 queries a day and adds catalog titles. Env: `BLS_API_KEY`. | 40 requests / 10 seconds. Daily budget 25 (v1) or 500 (v2). First pull asks for 10 years so one query covers the window. Docs: [API FAQ](https://www.bls.gov/developers/api_faqs.htm). | US government data, public domain. Cite BLS and the retrieval date. [Terms](https://www.bls.gov/developers/termsOfService.htm). | Ready when `CONNECTOR_ALLOW_NETWORK=true`. The demo seed still plants a fixture copy marked example until that refresh. |
| World Bank Pink Sheet | One monthly workbook of commodity prices. Catalog: Brent, WTI, US natural gas, wheat, maize, soybeans, sugar, cocoa, copper. | No. | 2 requests / second, 48 / day. One download is cached and reused for every series. Body cap 20 MB. [Commodity markets](https://www.worldbank.org/en/research/commodity-markets). | World Bank open data. Cite the Pink Sheet and the retrieval date. | Ready when network is on. `DIESEL_US` is a fixture column and is not in the live workbook, so it is not in the catalog. |

World Data RSS and browser pages are not pulled by this core command. Browser fetch stays off unless `WORLDDATA_BROWSER_LIVE_FETCH=1`.

## Needs a free key

Leave the variable unset and the source is skipped. `flask data connectors` shows configured or not, and never prints the key.

| Source | What it fetches | Where to get the free key | Rate limits this app uses | License | Status |
|---|---|---|---|---|---|
| FRED | St. Louis Fed series. Catalog when `FRED_API_KEY` is set: `DGS10`, `FEDFUNDS`, `DCOILWTICO`, `DCOILBRENTEU`, `T10YIE`, `UNRATE`, `CPIAUCSL`. | [fredaccount.stlouisfed.org/apikeys](https://fredaccount.stlouisfed.org/apikeys). Env: `FRED_API_KEY`. | 100 requests / minute (FRED allows 120). Daily budget 10,000. | Free key. Cite FRED. [Terms](https://fred.stlouisfed.org/legal/). | Skipped until the key is set. Then a refresh fetches the catalog if network is on. |
| EIA Open Data | API v2 series. Catalog id: `PET.EMM_EPM0_PTE_NUS_DPG.W` (US regular gasoline, weekly). | [eia.gov/opendata/register.php](https://www.eia.gov/opendata/register.php). Env: `EIA_API_KEY`. | 4 requests / second. Daily budget 9,000. | Free key. US government data. [Reuse](https://www.eia.gov/about/copyrights_reuse.php). | Skipped until the key is set. |
| USDA NASS | Quick Stats. Catalog query: national monthly corn price received. | [quickstats.nass.usda.gov/api](https://quickstats.nass.usda.gov/api). Env: `USDA_NASS_API_KEY`. | 15 requests / minute. Daily budget 1,000. No crisp published quota, so the cap is local. | Free key. Cite NASS Quick Stats. | Skipped until the key is set. |
| Tiingo | End-of-day equity and ETF prices for series already stored. Creating a series per holding is the Portfolio lane. | [tiingo.com](https://www.tiingo.com/) Starter plan (no card). Env: `TIINGO_API_KEY`. | 40 requests / hour (Starter is about 50). Daily budget 1,000. 500 unique symbols / month. | Free Starter token. Attribution required. [Terms](https://www.tiingo.com/about/terms). | Skipped until the key is set. |

## Local use

```bash
# optional, in .env (never commit it)
# FRED_API_KEY=...
# EIA_API_KEY=...
# USDA_NASS_API_KEY=...
# TIINGO_API_KEY=...
# BLS_API_KEY=...   # optional
# CONNECTOR_ALLOW_NETWORK=true   # Danny only; default is false

flask data refresh-sources
```
