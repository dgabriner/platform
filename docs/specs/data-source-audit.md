# Spec: Data source audit

- **Requested by:** Danny (Work Burst)   **Owner (builder):** Platform data and connectors
- **App:** core, plus every enabled app screen that shows numbers or listings
- **Risk tier:** T0 (docs only; no connector, flag, key, or fetch change)   **Date:** 2026-12-23
- **Repo tip audited:** `main` at `8e1f0b8`
- **Network:** `CONNECTOR_ALLOW_NETWORK` stays false. This audit called no live API. Sources below come from repo code, checked-in fixtures, and public documentation pages.

## Outcome (one sentence, observable)

A reader can tell, for every current connector and every app screen, whether a number is real, recorded, synthetic, estimated, stale, or missing, and which eight integrations return the most for bakery, farm, property, portfolio, and research work.

## Why now

Danny asked for real data and no made-up values (`docs/specs/ab1-showcase-real-data.md`). Production starter rows already use real series ids with no observations. Demo seed still plants synthetic bakery prices. Eight catalog names still point at stand-in Pink Sheet columns. Live fetch stays off until Danny turns it on. Two open product PRs change data labels and are blocked on migration `0039`: [#12](https://github.com/dgabriner/platform/pull/12) and [#19](https://github.com/dgabriner/platform/pull/19). Current `main` already uses `0039_brk_brokerage`.

## Scope

- In: connector inventory and flags; per-app screen provenance; bakery placeholder list; candidate source comparison; top 8 ranking; label rules; T3 approval list.
- Out: turning live fetch on; adding keys; calling vendor APIs; changing brokerage internals; new connectors; migrations.

## Allowed paths

- `docs/specs/data-source-audit.md`

## Forbidden

- Cross-app imports, live API calls, secrets, `CONNECTOR_ALLOW_NETWORK=true`, outbound sends

## How to read a value

| Kind | Meaning in this repo today |
|---|---|
| Real live | A successful connector refresh stored observations and cleared `meta.example`. `data_badge` then shows no badge. This path is live-capable and currently off. |
| Recorded | Real published values saved in a fixture or file, with source and date. FDC seed foods are the main case. |
| Synthetic | Made-up numbers from `flask seed` / `ensure_fake_series`. Titles say `(fake)` or `example`. Badge: `example data`. |
| Estimated | A computed or modeled figure (deal payment, recipe cost, scenario stress, derived Treasury spread). Label the inputs. |
| Stale | A real or recorded value whose as-of date is older than the source cadence, or a pinned file URL that no longer matches the publisher. |
| Missing | A series definition with no observations, a placeholder proxy, an empty snapshot, or a source that is not wired. |
| Placeholder | A catalog row whose `series_key` is a stand-in for a different commodity. Detail page says so. The number is not that input's price. |

Live data shows no badge (`platform_app/core/badges.py`). That rule is safe only when every non-live row carries `example`, `recorded`, `placeholder`, `missing`, or `stale`. Several screens still skip one of those labels. Section 6 lists the required set.

---

## 1. Current connectors and flags

Shared guards: every series connector goes through `HttpClient` (allowlist where set, daily budget, rate limit, HTTP cache, raw archive, redirect guard, `max_body_bytes`, key redaction). Numbers use `parse_finite` / `finite_or_skip`. Tests replay fixtures. `TestingConfig` forces `CONNECTOR_ALLOW_NETWORK = False` and blanks every key.

### Global flags

| Flag | Default | Role |
|---|---|---|
| `CONNECTOR_ALLOW_NETWORK` | `false` in `BaseConfig`, `.env.example`, tests, Render, DreamHost | Master switch for connector HTTP, RSS, and browser fetches. Only Danny turns it on (T3). |
| `WORLDDATA_BROWSER_LIVE_FETCH` | off (`0` / unset) | World Data HTML page fetch. Also needs network on. |
| `MEALS_FDC_LIVE` | off | Meals FDC lookup by id. Also needs `FDC_API_KEY` and network on. |
| `FRED_API_KEY` | unset | FRED stays `not_configured`. |
| `EIA_API_KEY` | unset | EIA stays `not_configured`. |
| `USDA_NASS_API_KEY` | unset | NASS stays `not_configured`. |
| `TIINGO_API_KEY` | unset | Tiingo stays `not_configured`. |
| `BLS_API_KEY` | unset | BLS still runs on public v1 (25 queries/day) when network is on. |
| `FDC_API_KEY` | unset | Meals live lookup stays off. Key is read in `apps/meals/fdc_live.py`. |
| `PINKSHEET_WORKBOOK_URL` | unset | Uses the pinned October 2026 workbook URL in `pinksheet.py`. |
| `ALERT_EMAIL_DIGEST` | `false` | Inbox email stays off (outbound, T3). |
| `LAND_SNAPSHOT_PATH` | `~/platform-data/land/current.sqlite` | Land pages read this file. Missing file shows "No snapshot yet". |

`flask seed` creates Pink Sheet catalog schedules **paused**. `flask starter-data` writes series definitions only (no observations, no schedules). `flask data schedule-catalog` creates paused schedules while network is off.

### FRED (`fred`)

- Code: `platform_app/core/connectors/fred.py`. Needs `FRED_API_KEY`. Docs: https://fred.stlouisfed.org/docs/api/fred/ and https://fred.stlouisfed.org/docs/api/api_key.html
- Catalog in `sources_refresh.py`: `DGS10`, `FEDFUNDS`, `DCOILWTICO`, `DCOILBRENTEU`, `T10YIE`, `UNRATE`, `CPIAUCSL`. World Data seed also registers `DGS2`, `PCEPILFE`, `A191RL1Q225SBEA`, `INDPRO`, `DTWEXBGS`, `DHHNGSP`. Starter commodities add daily Brent, WTI, and Henry Hub.
- App limits: 100 requests / minute (vendor 120), daily budget 10,000, cache 10 minutes, lookback 90 days.
- License: free key; cite FRED. Some FRED series carry a third-party copyright notice (https://fred.stlouisfed.org/legal/). Prefer public-domain government series for bakery and energy.
- Fixtures: `tests/fixtures/fred/`. README says they were **written by hand** from the JSON shape. Values are illustrative. `series_DGS10.json` ends 2026-10-02. World Data `fixtures/fred/macro_series.json` sets `example: true`.
- Status today: live-capable, key missing, network off. Seed registers definitions. Portfolio and thesis pages say "Waiting on a live fetch" when observations are absent.

### EIA (`eia`)

- Code: `platform_app/core/connectors/eia.py`. Needs `EIA_API_KEY` from https://www.eia.gov/opendata/register.php
- Catalog: `PET.EMM_EPM0_PTE_NUS_DPG.W` (US regular gasoline, weekly). Starter watchlist uses the same id.
- App limits: 4 requests / second, daily budget 9,000, cache 10 minutes. Vendor FAQ: stay under about 9,000 requests/hour and 5/second; JSON cap 5,000 rows (https://www.eia.gov/opendata/faqs.php).
- License: free key; US government data; attribute EIA (https://www.eia.gov/about/copyrights_reuse.php).
- Fixture: `tests/fixtures/eia/seriesid_gas.json`, three weekly gasoline rows in September 2026, one value `null`.
- Gap: weekly on-highway diesel is published by EIA (https://www.eia.gov/petroleum/gasdiesel/) and is **not** in the catalog. Diesel remains a bakery placeholder.
- Status today: live-capable, key missing, network off.

### USDA NASS (`usda`)

- Code: `platform_app/core/connectors/usda.py`. Needs `USDA_NASS_API_KEY` from https://quickstats.nass.usda.gov/api
- Catalog: national monthly corn price received (`commodity_desc=CORN&statisticcat_desc=PRICE RECEIVED&agg_level_desc=NATIONAL&freq_desc=MONTHLY`).
- App limits: 15 requests / minute, daily budget 1,000, cache 1 hour, lookback 365 days. Vendor: max 50,000 records per request; 429 when over about 5 requests/second. Terms require the notice "This product uses the NASS API but is not endorsed or certified by NASS."
- Fixture: `tests/fixtures/usda/corn_prices.json`, three 2026 monthly rows (SEP 4.12, AUG 3.98, JUL `(D)`). Other fixtures cover empty, mixed series, weekly, bad key, forecast vs final.
- Gap: NASS Agricultural Prices (released 2026-11-30) publishes all-milk and table-egg prices received. Those queries are not in the catalog. Butter wholesale prices sit with USDA AMS, which has no connector.
- Status today: live-capable, key missing, network off.

### Tiingo (`tiingo`)

- Code: `platform_app/core/connectors/tiingo.py`. Needs `TIINGO_API_KEY` (Starter plan, no card). Docs: https://www.tiingo.com/documentation/general/overview
- No default ticker catalog. Refresh pulls Tiingo series already stored (Portfolio holdings).
- App limits: 40 requests / hour (Starter about 50), daily budget 1,000, 500 unique symbols / month, cache 15 minutes. Attribution required (https://www.tiingo.com/about/terms).
- Fixtures: `tests/fixtures/tiingo/meta_AAPL.json` and `prices_AAPL.json` (three days ending 2026-10-02). Values look like test closes, not a full recorded history.
- Status today: live-capable, key missing, network off. Demo holdings link to fake series `FAKE-SPY-DEMO` and friends.

### BLS (`bls`)

- Code: `platform_app/core/connectors/bls.py`. Key optional. v1: https://api.bls.gov/publicAPI/v1 (25 queries/day, 10 years, 25 series). v2 with key: 500/day, 20 years, 50 series. Rate: 50 requests / 10 seconds (app uses 40 / 10). FAQ: https://www.bls.gov/developers/api_faqs.htm (page last modified 2023-08-30). Registration must be renewed yearly.
- Catalog: `CUUR0000SA0` (CPI-U all items), `LNS14000000` (unemployment). First pull asks for 10 years.
- License: US government, public domain; cite BLS and retrieval date (https://www.bls.gov/developers/termsOfService.htm).
- Fixtures: `tests/fixtures/bls/`. README says they were **written by hand**. CPI fixture runs 2024-01 through 2026-08; October 2025 is `-`. Demo seed copies the same file into `platform_app/core/data/fixtures/bls/` and **re-marks** `meta.example` after the fixture refresh, so demo CPI stays example data until a real `refresh-sources`.
- Status today: live-capable with no key once network is on. Demo path is synthetic-looking example data.

### World Bank Pink Sheet (`pinksheet`)

- Code: `platform_app/core/connectors/pinksheet.py`. No key. Host allowlist: `thedocs.worldbank.org`. Body cap 20 MB.
- Catalog series used by refresh: Brent, WTI, US natural gas, wheat US HRW, maize, soybeans, sugar, cocoa, copper. Connector `SERIES` also knows rice, coffee, cotton, aluminum, iron ore, palm oil, rapeseed oil, soybean oil, DAP, urea, TSP, potassium chloride.
- `DIESEL_US` exists only in the fixture workbook. Live Pink Sheet has no diesel column. Starter data leaves diesel out.
- App limits: 2 requests / second, 48 / day, cache 1 hour. One download serves every series.
- License: World Bank open data, CC BY 4.0 for catalog datasets; cite the Pink Sheet and retrieval date (https://www.worldbank.org/en/research/commodity-markets and https://data.worldbank.org/summary-terms-of-use).
- Fixture: `tests/fixtures/pinksheet/monthly_sample.xlsx`, 30 months from 2023-01 through 2025-06, including a `DIESEL_US` column.
- Stale pin: `WORKBOOK_DOC_ID` is the **October 2026** edition. The Commodity Markets page on 2026-12-23 listed **Monthly prices December 2026 (XLS)** and said the next prices update is **January 5, 2027**. A live pull with the pinned URL would keep serving the October file until someone updates the id or sets `PINKSHEET_WORKBOOK_URL`.
- Status today: live-capable, no key, network off. Monthly grain and energy indexes are real once fetched. They are wholesale benchmarks, not bakery invoice prices.

### FDC (Meals lookup, not a series connector)

- Code: `platform_app/apps/meals/fdc_live.py`. Host allowlist `api.nal.usda.gov`. Off unless `MEALS_FDC_LIVE=1` and `FDC_API_KEY`.
- Limits: 1,000 requests / hour (api.data.gov default; app daily budget 1,000), cache 1 day, body cap 1 MiB. DEMO_KEY is 30/hour and 50/day (https://fdc.nal.usda.gov/api-guide).
- License: public domain, CC0 1.0; cite FoodData Central.
- Fixtures: recorded 2026-10-08 with the demo key. `sr_legacy_foods.json` holds 33 SR Legacy foods, `publicationDate` 4/1/2019. That nutrient table is **recorded and stale** relative to later FDC releases. Foods page shows data type and, for live rows only, the word `live`. File-loaded foods show no `recorded` badge.
- Status today: file import works offline. Live lookup is off.

### World Data feeds

- Code: `apps/worlddata/rss.py`, `browser.py`, `refresh.py`. Demo feeds (`is_demo=true`) read only offline fixtures. Real feeds (`REAL_FEEDS`: EIA Today in Energy, Techmeme) fetch only when network is on; with network off they store 0 items.
- Demo fixtures: `fixtures/rss/techmeme.xml`, `eia_today_in_energy.xml`, `fixtures/browser/eia_today_in_energy.html`. Parser-test RSS files (`fed_press_all.xml`, `bls_latest.xml`, `bbc_business.xml`) are marked example and are not seeded.
- Browser live GET stays off unless `WORLDDATA_BROWSER_LIVE_FETCH=1` and network is on.
- Status today: demo inbox is fixture text. Production starter data loads theses with no feeds and no news.

### Other data paths (not series connectors)

- Land: read-only SQLite snapshot. Tests build a fake file with `tests/fixtures/land/make_snapshot.py`. Pages show `Data as of <generated_at PT>`.
- Real Estate: user CSV / tracker sheet. No listing API. SMS is a stub (`delivered: false`).
- Opportunities: CSV import. Seed and sample CSV use `https://meta.example/` links.
- Brokerage market refs: see section 2. This audit does not change that app.

---

## 2. Screens: fake, placeholder, recorded, or live-capable

Two loaders matter. `flask seed` / `make demo` writes example rows. `flask starter-data` writes real names and series ids with **no prices**. A fresh production database after starter-data is mostly **missing** observations until Danny turns live fetch on.

### Demo (`demo`)

| Screen | What it shows |
|---|---|
| `/` greetings, products | Local app rows. No market data. |

### Commodities (`commodities`)

| Screen | Seed / demo | Starter / production | Live-capable source |
|---|---|---|---|
| `/commodities/` home and watchlist | `Example ... (fake)` rows on fake series. `row_badge` shows example data. | Real names (Wheat US HRW, maize, and the rest of `starter.py`). Series have no observations until refresh. | Pink Sheet, FRED, EIA gasoline, NASS corn |
| `/commodities/basket` | Same fake bakery rows. Banner still says "Fixture / fake series only". SourFlour cost uses seed weights Flour 10, Butter 4, Sugar 2, Eggs 2 times stored fake prices. Fixture badge on the trend chart. | Starter list has wheat, oils, sugar, cocoa, energy. Flour, butter, milk, eggs, yeast, salt, diesel are absent. | Same as home |
| `/commodities/<id>` | Fake prices plus example badge. Placeholder note when the name is in `PLACEHOLDER_PROXIES`. | Definition only. "No observations stored yet." | Linked series |
| `/commodities/weekly` | Movers from stored (fake) observations. Example badge. | Empty until observations exist. | Stored series only |

Placeholder labels appear on the **detail** page only. Home, basket, and weekly show the stand-in price with the example badge when the row is fake, and they do not repeat "Placeholder source".

### Portfolio (`portfolio`)

| Screen | Seed / demo | After a real book | Live-capable source |
|---|---|---|---|
| `/portfolio/` holdings, allocation, returns | `FAKE-A/B/C` holdings on fake series. Example badge. Fixture badge on the pro panel. Cost-basis badge when no series. | User CSV / transactions. Prices need a linked series. | Tiingo EOD when key and network are on |
| Macro dashboard | Fake crude tile plus FRED/BLS tiles. Demo BLS CPI is example data. FRED tiles wait if empty. | Same tiles from stored observations. | BLS, FRED, derived spread |
| Holding detail | Fake series chart. | Linked series chart. | Tiingo or other stored series |
| Scenario stress | Offline heuristic / shocks on current holdings. Estimated, not a quote. | Same. | None |

### Real Estate (`realestate`)

| Screen | Seed / demo | User data | Live-capable source |
|---|---|---|---|
| `/realestate/` shortlist | Three fake parcels, fake watch area. Example badge from seed notes. | Manual rows or CSV. Deal calculator uses entered price, rate, term (defaults 20% / 6.5% / 30y): **estimated** payment. | None today |
| Detail and dossier | Fake address and price. Dossier can show source and as-of when those fields are set. | Sheet import stores source `sheet` and row date. Links are never fetched. | County GIS / Land snapshot are candidates |
| Change log / inbox | Seed avoids area-match alerts. | Alerts stay in-app. SMS stub sends nothing. | Outbound SMS is T3 |

### Meals (`meals`)

| Screen | Seed / demo | User data | Live-capable source |
|---|---|---|---|
| `/meals/` recipes and week | Fake recipe names. Example badge from seed instructions. | User recipes. | None for recipes |
| `/meals/foods/` | 33 recorded SR Legacy foods from the 2019 publication fixture. Pantry seed note is fake. Live lookup card says off. | Uploaded FDC JSON. | FDC live lookup when flags and key are on |
| Recipe nutrition | Grams times recorded fixture nutrients. Missing nutrients stay missing (chia sugars). | Same math on stored foods. | FDC |
| Plan / shopping | Built from planned recipes and pantry. | Same. | None |

### Projects (`projects`)

| Screen | What it shows |
|---|---|
| `/projects/` and detail | Seed: two fake projects. Example badge. User projects are local planning rows. No external data feed. |

### World Data (`worlddata`)

| Screen | Seed / demo | Starter / production | Live-capable source |
|---|---|---|---|
| `/worlddata/` theses | Four demo theses. Example badge from registered seed titles. Home hint still says "fixture demo". | Same four theses, starter label, no fake suffix. | None for thesis text |
| Thesis detail | Links to fake crude/energy series, optional BLS demo CPI, FRED definitions. Evidence notes are fake seed text. Empty FRED charts: "Waiting on a live fetch". | Real series links only (`fred`, `derived`, `bls`, `eia`). No evidence, no fake series. | FRED, BLS, derived spread |
| `/worlddata/news/` | Fixture headlines from demo feeds. Example badge from demo feed names. | Empty until a real feed poll. | EIA and Techmeme RSS when network is on |
| `/worlddata/feeds/` | Demo feeds enabled, fixture bodies. | Real feeds created by `schedule-catalog`, paused or idle while network is off. | RSS; browser pages stay behind the extra flag |

### Land (`land`)

| Screen | What it shows |
|---|---|
| `/land/`, detail, map, compare | Snapshot file only. No file: "No snapshot yet". Tests use a fake snapshot. A real CLI export is recorded land data with `generated_at` and dossier `source_label`. This app never calls a GIS API. |

### Opportunities (`opportunities`)

| Screen | Seed / demo | User data | Live-capable source |
|---|---|---|---|
| `/opportunities/` | Four fake rows, `meta.example` links, example badge. Sample CSV is also fake. | Manual or CSV rows. Source URL is stored and never fetched. | Grants.gov / SAM.gov / CDFA are candidates |

### Brokerage market refs (note only)

This audit does not change brokerage code. Facts from the tree:

- `brk_market_refs` stores public reference figures with `source`, `url`, `as_of`, and `is_sample` (default true). Comment: these are reference figures, not brokerage quotes.
- `flask brokerage seed-market` loads `INDICATORS` in `seed_data.py` (generated 2026-12-23). Rows cite RGGI, CARB, Washington Ecology, and other public pages, with as-of dates from 2025-12 through 2026-12. Some as-of dates are already months old relative to 2026-12-23 (for example PJM REC 2026-08-03, CAISO power 2026-07-31).
- Sample listings set `is_sample` and the deals UI shows a Sample pill.
- On current `main` (`8e1f0b8`), `/brokerage/market` is a finished market page. It shows sourced reference prices with `source`, `url`, and `as_of`. Sample listings stay labeled Sample.

Treat those indicator numbers as **recorded public references with an as-of date**, and treat sample deals as **synthetic**. Do not show either as a live brokerage quote.

---

## 3. Commodity bakery placeholders

`PLACEHOLDER_PROXIES` in `platform_app/apps/commodities/sources.py` lists eight demo names. `flask seed` charts them on fake series (`FAKE-FLOUR-DEMO` and friends) so the UI works offline. The catalog still stores a Pink Sheet `series_key` for a later live refresh. `flask starter-data` **omits** flour, butter, milk, eggs, diesel, yeast, and salt rather than guess an id. Lumber is also omitted from starter.

| Input | Demo chart (seed) | Catalog stand-in (`series_key`) | Why it is a placeholder | Real source to use later |
|---|---|---|---|---|
| Flour | `fake:FAKE-FLOUR-DEMO` synthetic USD/cwt | `pinksheet:WHEAT_US_HRW` | Wheat is an input to flour, not flour. | BLS PPI `WPU02120301` wheat flour, or `WPU021203` / `PCU3112113112111`. Confirm the id on the BLS PPI retrieval pages before wiring. |
| Butter | `fake:FAKE-BUTTER-DEMO` synthetic USD/lb | `pinksheet:PALM_OIL` | Pink Sheet has no butter. Palm oil is a different fat. | USDA AMS butter reports (West slug 1091, Central slug 1089) or NDPSR butter; BLS PPI `WPU023201` butter. |
| Milk | `fake:FAKE-MILK-DEMO` synthetic USD/cwt | `pinksheet:SOYBEAN_OIL` | No milk column on the Pink Sheet. | NASS all-milk price received ($/cwt); BLS PPI `WPU016101` raw milk or `WPU02310301` fluid whole milk. |
| Eggs | `fake:FAKE-EGGS-DEMO` synthetic USD/dozen | `pinksheet:SOYBEANS` | Soybeans are a feed proxy. | NASS table-egg price received ($/dozen); BLS PPI `WPU0171` chicken eggs. AMS shell-egg reports are weekly. |
| Yeast | Seed row has **no** fake series (`fake_id` is empty). Watching is true. | `pinksheet:MAIZE` | Maize is unrelated. BLS PPI commodity id list (June 2026) has no yeast series. | Keep missing until a documented public series or a bakery invoice exists. Do not invent a proxy. |
| Salt | Seed row has no fake series. | `pinksheet:POTASSIUM_CHLORIDE` | Potash is fertilizer. | BLS PPI `WPU02890156` (table salt, pepper, and other spices) or `WPU06790904` evaporated salt. Label which one. |
| Diesel | `fake:FAKE-DIESEL-DEMO` synthetic USD/gal | `pinksheet:DIESEL_US` | `DIESEL_US` is fixture-only and absent from the live workbook. | EIA weekly on-highway diesel (US and California). FRED `GASDESW` republishes the US diesel sales price. BLS PPI `WPU05730302` is an index, not $/gal. |
| Lumber | Seed row has no fake series. Unit `mbf`. | `pinksheet:IRON_ORE` | Iron ore is unrelated. Catalog unit `dmtu` does not match seed unit `mbf`. | BLS PPI `WPU081` lumber or `WPU0811` softwood lumber. A cash lumber futures feed is a paid product and is out of scope. |

SourFlour recipe lines match seed names by substring (`Flour`, `Butter`, `Sugar`, `Eggs`). On demo data the cost panel multiplies fake flour, butter, sugar, and egg prices. Sugar can later use `pinksheet:SUGAR_WLD`. Flour, butter, and eggs cannot.

NASS Agricultural Prices for October 2026 (released 2026-11-30) is the public farm-gate print for milk and eggs. AMS dairy reports are the public wholesale print for butter. Those pages were read as documentation. This audit did not pull the APIs.

### Open PRs that change these labels

Current `main` still has the eight Pink Sheet stand-ins above. Two open PRs would change bakery and kitchen labels. Both add a migration named `0039_*` while `main` already has `0039_brk_brokerage`, so both are blocked until they rebase onto a new head.

- **PR #12** (`cursor/commodities-intel-d331`, migration `0039_cmd_procurement`): recorded BLS retail fixtures for flour, butter, milk, eggs, sugar, coffee, and electricity (`APU0000701111`, `APU0000FS1101`, `APU0000709112`, `APU0000708111`, `APU0000715211`, `APU0000717311`, `APU000072610`). Pink Sheet stand-ins stay labeled and are not treated as the input price. Yeast, salt, and cash lumber still have no verified public series on that branch. Live fetch stays off.
- **PR #19** (`cursor/meals-kitchen-f64b`, migration `0039_meal_kitchen`): meals kitchen cost and nutrition workflows. Recipe cost uses manual purchase prices. Unknown FDC nutrients stay unknown. Live FDC and Commodities price imports stay out of scope.

Until those PRs land, bakery screens on `main` still show the placeholder map in the table above.

---

## 4. Candidate sources

Scores use the public docs named in each row. "Complexity" is relative to the existing connector base (`core/connectors/base.py`).

### FRED

- Coverage: US and international macro, rates, some commodity spots (WTI, Brent, Henry Hub, diesel `GASDESW`).
- Update: daily for market series; monthly for CPI.
- Access: free API key. Connector already exists.
- Licensing: cite FRED; honor third-party copyright notices.
- Rate limits: 120 requests/minute per key. App uses 100/minute and 10,000/day.
- Reliability: high. Revisions happen; connector lookback is 90 days.
- Quality: high for official series. Some commodity series are EIA or other agencies republished.
- Cost: free.
- Complexity: low. Work left is catalog expansion and a key (T3).

### USDA (NASS Quick Stats, plus AMS Market News)

- Coverage: NASS prices received, acreage, yield, Census of Agriculture. AMS covers butter, cheese, fluid milk, shell eggs, and other wholesale markets.
- Update: NASS Agricultural Prices monthly (end of month). AMS butter reports weekly on Wednesday.
- Access: NASS free key (connector exists). AMS MyMarketNews needs a free key and a new connector (`marsapi.ams.usda.gov`).
- Licensing: NASS public data plus API attribution notice. AMS reports are US government work; confirm the MMN terms on the report page before shipping.
- Rate limits: NASS 50,000 rows/request; polite pacing. AMS limits are on the MMN API pages.
- Reliability: high for official releases. NASS uses `(D)` and other withheld codes; the connector already skips those.
- Quality: high for the named commodity and geography. Farm-gate milk is not the bakery invoice price.
- Cost: free.
- Complexity: NASS catalog expansion is low. AMS is medium (new connector, T2) plus key (T3).

### FDC

- Coverage: Foundation, SR Legacy, FNDDS, Branded foods; nutrients and portions.
- Update: periodic FDC releases. SR Legacy fixture is 2019.
- Access: file upload today; live id lookup behind flags and key. Search endpoint exists and is unused.
- Licensing: CC0.
- Rate limits: 1,000/hour per IP; DEMO_KEY much lower.
- Reliability: high. Branded foods change often.
- Quality: high for generic foods. Branded rows are per labeled serving.
- Cost: free.
- Complexity: low to refresh fixtures and add a recorded badge. Live search is T3 to turn on.

### EIA

- Coverage: petroleum, natural gas, electricity, coal. Weekly retail gasoline and on-highway diesel, including California.
- Update: diesel and gasoline weekly (Monday prices, Tuesday release).
- Access: free key. Connector exists.
- Licensing: US government; attribute EIA.
- Rate limits: about 9,000/hour and 5/second; 5,000 JSON rows.
- Reliability: high. June 2022 diesel methodology change breaks a long splice; label the break.
- Quality: high for retail fuel. Not a bakery invoice.
- Cost: free.
- Complexity: low. Add diesel series ids after confirming them on the EIA series-id pages. Key is T3.

### World Bank

- Coverage: Pink Sheet monthly commodity prices (already wired). Indicators API covers development series.
- Update: Pink Sheet monthly (December 2026 file is published; next prices update 2027-01-05).
- Access: Pink Sheet workbook, no key. Indicators API, no key.
- Licensing: CC BY 4.0 for catalog datasets; some third-party series have extra terms.
- Rate limits: no numeric Pink Sheet quota; app caps 48/day. Indicators API: reasonable volume.
- Reliability: high. Doc id in the workbook URL changes by edition (current pin is stale).
- Quality: high for global benchmarks. Weak for flour, butter, milk, eggs, yeast, salt, diesel, lumber.
- Cost: free.
- Complexity: low. Refresh the workbook id. Indicators API is a later research add.

### BLS

- Coverage: CPI, PPI, employment, wages. PPI has wheat flour, butter, milk, eggs, diesel index, lumber, salt.
- Update: monthly.
- Access: v1 with no key; v2 with free key. Connector exists.
- Licensing: public domain; cite BLS.
- Rate limits: 25/day v1, 500/day v2, 50 requests / 10 seconds.
- Reliability: high. October 2025 CPI was not collected; fixtures already model `-`.
- Quality: indexes, not invoice dollars. Still the best public flour series.
- Cost: free.
- Complexity: low. Add PPI ids to the catalog. Optional key is T3.

### BEA

- Coverage: GDP, personal income, PCE, regional accounts.
- Update: monthly to quarterly, with revisions.
- Access: free UserID from https://apps.bea.gov/API/signup/
- Licensing: free API; display "This product uses the Bureau of Economic Analysis (BEA) Data API but is not endorsed or certified by BEA."
- Rate limits: 100 requests/minute, 100 MB/minute, 30 errors/minute (user guide dated 2026-04-20).
- Reliability: high. Frequent revisions.
- Quality: high for national accounts. Weak for bakery inputs.
- Cost: free.
- Complexity: medium (new connector). World Data already reads BEA real GDP through FRED `A191RL1Q225SBEA`.

### Census

- Coverage: ACS, population, housing, county business patterns, economic census.
- Update: annual to 5-year ACS; some monthly series.
- Access: Census Data API. The May 2026 user guide says an API key must be used with data queries (https://www.census.gov/data/developers/guidance/api-user-guide.Query_Limits.html). Older training said 500 queries/day without a key. Plan on a free key.
- Licensing: free; display "This product uses the Census Bureau Data API but is not endorsed or certified by the Census Bureau." Do not re-identify respondents.
- Rate limits: 50 variables per query; key required for app use.
- Reliability: high. ACS margins of error must be stored.
- Quality: high for county context. Not a parcel price.
- Cost: free.
- Complexity: medium (new connector, geography keys).

### Federal Reserve

- Coverage: FOMC statements, H.15 rates, H.10 FX, G.17 industrial production, RSS feeds (https://www.federalreserve.gov/feeds/feeds.htm, page updated 2026-11-30).
- Update: event-driven RSS; H.15 daily.
- Access: public RSS and HTML. Many series already arrive through FRED.
- Licensing: US government work; attribute the Board.
- Rate limits: unpublished; poll politely.
- Reliability: high.
- Quality: high for policy research.
- Cost: free.
- Complexity: low for RSS (World Data already polls RSS). A dedicated Fed connector is optional.

### California open data

- Coverage: thousands of state datasets on https://data.ca.gov (CKAN API at `publish.data.ca.gov`). Includes some CDFA layers.
- Update: per dataset (weekly to annual).
- Access: public CKAN, no key for public data.
- Licensing: most datasets public domain; read each dataset page.
- Rate limits: per-IP; 429 on excess. `package_search` rows max 1,000.
- Reliability: mixed. Some water-rights notes say records may be incomplete.
- Quality: depends on the dataset.
- Cost: free.
- Complexity: medium. Pick named datasets; do not ingest the whole catalog.

### County GIS

- Coverage: parcel geometry, APN, land use. Owner name is often withheld.
- Update: monthly for several California counties (Sonoma monthly; Sacramento parcels updated 2026-12-21 on the county open data site).
- Access: ArcGIS REST / open data hubs, usually no key.
- Licensing: per county (CC BY 4.0 in Nevada and Sacramento samples; Sonoma attribution; LA County custom license). Check the county Danny cares about.
- Rate limits: ArcGIS `maxRecordCount` (Sacramento sample 2,000).
- Reliability: medium. Boundaries are not survey-grade.
- Quality: good for map context. Weak as a sole price source.
- Cost: free for public layers; some assessor extracts are paid.
- Complexity: high (one adapter per county, CRS, license). Land snapshot is the current property path.

### Grants.gov

- Coverage: federal grant opportunities.
- Update: daily as agencies post.
- Access: `search2` and `fetchOpportunity` need no key (https://grants.gov/api/api-guide). Other endpoints need a help-desk key.
- Licensing: US government opportunity text; store the official URL.
- Rate limits: unpublished on the public search pages; poll a few times a day.
- Reliability: high for posted opportunities. Forecast dates move.
- Quality: high for federal grants. Misses many state farm programs.
- Cost: free.
- Complexity: medium (new ingest into Opportunities, recorded URL and close date). Live search is T3.

### SAM.gov

- Coverage: federal contract opportunities.
- Update: active notices daily; archive weekly.
- Access: API key from a SAM.gov account (https://open.gsa.gov/api/get-opportunities-public-api/).
- Licensing: US government notices.
- Rate limits: role-based daily caps. Public Opportunities docs say limits vary by role and do not print one number. Plan a small daily budget.
- Reliability: high for federal contracting. Low fit for a bakery unless Danny bids federal work.
- Quality: high for that niche.
- Cost: free key; SAM registration.
- Complexity: medium. Key is T3.

### NRCS

- Coverage: soil survey maps and tables (SSURGO) through Soil Data Access (https://sdmdataaccess.nrcs.usda.gov/).
- Update: soil survey updates by area, not daily.
- Access: public SOAP/REST, no key. Tabular POST cap 100,000 rows.
- Licensing: US government soil survey; attribute NRCS.
- Rate limits: unpublished; keep queries small and cached.
- Reliability: high for mapped soil. Not a substitute for a site visit.
- Quality: high for farm and land dossiers.
- Cost: free.
- Complexity: medium (SQL over HTTP, geometry). Fits Land dossiers better than a daily series.

### FSA

- Coverage: CRP enrollment, rental rates, payment files, disaster programs.
- Update: monthly CRP summaries; annual payment files.
- Access: file downloads. USDA developer page lists an FSA NAIP status service, not a general program API.
- Licensing: public files. Payment files include names and addresses: treat as personal data and do not commit them.
- Rate limits: download pages, not an API quota.
- Reliability: high for official tables.
- Quality: high for program context. Individual payment files are the wrong default ingest.
- Cost: free downloads.
- Complexity: medium for county CRP tables; high and sensitive for payment files.

### CDFA

- Coverage: California agricultural statistics, county commissioner reports, organic program, some quarantine GIS layers on data.ca.gov.
- Update: annual statistics reviews; GIS layers as posted (sample layers updated 2026-11-25).
- Access: PDF/XLS reports and some ArcGIS layers. No single CDFA time-series API.
- Licensing: State of California; check each file.
- Rate limits: web download courtesy.
- Reliability: high for annual totals. Slow for bakery pricing.
- Quality: high for California farm context (dairy is the top 2025 commodity by cash receipts on the CDFA statistics page).
- Cost: free.
- Complexity: medium (file ingest, not a live series).

### Public RSS

- Coverage: Fed, EIA, BLS, USDA, CDFA news; World Data already has EIA and Techmeme.
- Update: hourly to daily.
- Access: public feed URLs. World Data allowlist and fixture path already exist.
- Licensing: headline and link; store source URL. Do not treat feed text as instructions.
- Rate limits: polite poll intervals (repo already uses hours, not minutes, for real feeds).
- Reliability: medium. Feeds change URLs.
- Quality: good for research inbox. Not a price source.
- Cost: free.
- Complexity: low. Add Fed press and BLS latest feeds after recording fixtures. Live poll is T3.

---

## 5. Top 8 integrations

Ranked by usefulness to bakery, farm, property, portfolio, and research, and by how much of the pipe already exists. None of these turn network on.

1. **BLS PPI bakery inputs (flour, butter, milk, eggs, salt, lumber, diesel index).** Connector and keyless v1 already exist. This is the fastest way to retire flour, butter, milk, eggs, salt, and lumber placeholders with official monthly indexes. Yeast stays missing. Open PR #12 already records BLS retail fixtures for flour, butter, milk, eggs, sugar, coffee, and electricity, and keeps Pink Sheet stand-ins labeled. That PR is blocked on migration `0039`.
2. **USDA NASS milk and egg prices received, plus California wheat where published.** Same NASS connector. Farm-gate dollars per cwt and per dozen. Needs `USDA_NASS_API_KEY` (T3) and network (T3).
3. **EIA weekly diesel, US and California.** Same EIA connector. Replaces the fixture-only `DIESEL_US` stand-in for bakery delivery and farm fuel. Needs `EIA_API_KEY` (T3).
4. **USDA AMS butter and dairy Market News.** Only public wholesale butter print that matches the bakery input. New connector (T2) and MMN key (T3).
5. **FRED key plus diesel `GASDESW`, lumber if the series is public domain, and the World Data macro list.** Connector exists. One key fills portfolio research tiles and can backstop diesel. Third-party copyright series stay out.
6. **Tiingo end-of-day prices for the real portfolio.** Connector and quota tile exist. Demo book is fake until Danny loads his holdings and sets `TIINGO_API_KEY` (T3).
7. **Grants.gov `search2` into Opportunities.** Replaces `meta.example` grant rows with posted federal opportunities, official URLs, and close dates. Search needs no key. Live poll is still T3 because it is network fetch.
8. **Public research RSS (Federal Reserve press, BLS latest) plus a Pink Sheet workbook-id refresh.** World Data already polls RSS from fixtures. Fed and BLS feeds are documented. Updating the Pink Sheet pin stops the October 2026 file from going stale after the December release.

Held for later: FDC fixture refresh and recorded badges (meals quality, smaller than bakery price gaps; open PR #19 adds kitchen cost and nutrition workflows and is blocked on migration `0039`); NRCS soils and one county parcel layer (property, after Land snapshot content is real); Census county context; BEA direct API (FRED already carries the GDP series World Data uses); California open data named datasets; CDFA annual files; FSA county CRP tables; SAM.gov unless Danny wants federal contracting.

Highest-return **offline** work that needs no T3 flag: label placeholders on every commodities screen; add `missing` / `waiting` / `stale` / `placeholder` badges; refresh FDC and Pink Sheet fixture notes; keep yeast unlabeled as a price until a real source exists.

---

## 6. Required labels

Missing or synthetic data must never render as a live number. Use core `data_badge` / `row_badge` and add the states below wherever a screen can show a figure.

| State | When | UI text | Must not |
|---|---|---|---|
| `example data` | `meta.example`, source `fake`, or exact seed note | `example data` | Appear next to a live badge, or sit on a starter row |
| `recorded` | Fixture or file load with source and date | `recorded <source> <date>` | Drop the date |
| `placeholder` | Name in `PLACEHOLDER_PROXIES`, or any stand-in series | `placeholder: <stand-in>, not this input's price` | Show the stand-in price as flour, butter, milk, eggs, yeast, salt, diesel, or lumber |
| `missing` | No series, or series with zero observations | `missing` or `no observations stored` | Invent a zero, a dash that looks like a price, or last year's demo sine wave |
| `waiting` | Definition exists, live fetch has not stored a point | `Waiting on a live fetch` | Fill the tile from a fixture while calling it live |
| `stale` | As-of older than the source cadence, or pinned file older than the publisher's current edition | `stale as of <date>` | Keep a December page on an October workbook with no label |
| `estimated` | Model output (deal payment, recipe cost, stress, derived spread) | `estimated from <inputs>` | Present as a vendor quote |
| `sample` | Brokerage sample listing or sample market row | `Sample` | Mix with a sourced reference figure |
| live | Successful refresh, `example` cleared, observations present | no provenance badge | Apply to fixture, seed, placeholder, or empty series |

Screen rules:

1. Commodities home, basket, weekly, and detail all show `placeholder` for the eight names in section 3.
2. SourFlour cost lines inherit the linked commodity label. A fake flour price makes the recipe cost `example data`.
3. Meals foods loaded from a file show `recorded FoodData Central <publicationDate>`. Live lookup rows may say live only after a real fetch.
4. Portfolio cost-basis pricing keeps `cost basis, no price series`.
5. World Data demo news keeps the example badge. Real feeds with network off show zero items, not fixture headlines.
6. Land keeps `Data as of <generated_at>`. A missing snapshot stays empty.
7. Opportunities keep example badges on seed rows. A Grants.gov row shows agency, close date, and official URL.
8. Brokerage sample deals keep the Sample pill. Market refs, when that page is finished, show source and as-of. This audit does not edit that app.
9. A successful refresh may clear `example` only when the source returned at least one finite point (`refresh.py`). Empty success keeps the old label.
10. Starter rows stay free of fake series. Empty charts say missing or waiting.

`data_badge` today returns no badge when meta has neither `example` nor both `source` and `recorded_at`. That empty badge is the live convention. Any row that is empty, synthetic, recorded, placeholder, or stale needs an explicit label so the empty badge stays reserved for live points.

---

## 7. What needs Danny's approval (T3)

Agents do not turn these on. Each item needs Danny's checklist and a rollback plan (`docs/governance/RISK_TIERS.md`).

### Live fetch

- Set `CONNECTOR_ALLOW_NETWORK=true` in the server env. Rollback: set false, pause schedules (`flask data schedule-catalog --pause`).
- Resume catalog schedules and run `flask data refresh-sources`.
- Set `WORLDDATA_BROWSER_LIVE_FETCH=1` if HTML page fetch is wanted.
- Set `MEALS_FDC_LIVE=1` if FDC id lookup is wanted.
- Poll real World Data feeds.

### Keys (secrets, env only, never git)

- `FRED_API_KEY`
- `EIA_API_KEY`
- `USDA_NASS_API_KEY`
- `TIINGO_API_KEY`
- `BLS_API_KEY` (optional; raises BLS from 25 to 500 queries/day)
- `FDC_API_KEY`
- Future: AMS MMN key, BEA UserID, Census key, SAM.gov key, Grants.gov key if a non-public endpoint is used

A new free connector is T2 to merge. Putting the key on the server is T3.

### Outbound sends

- `ALERT_EMAIL_DIGEST=true` plus SMTP host, From, and public base URL
- Real Estate SMS (today a stub with `delivered: false`)
- Any webhook that leaves the box (`ALERT_WEBHOOK_URL` posts error alerts; treat a new destination as T3)
- Brokerage invite or PIN mail if that path is added later

### Also T3 or T4

- Production deploy that turns any of the flags above on
- Paid data plan (Tiingo above Starter, cash lumber, paid parcel extracts): T3 paid plan; spending money is T4
- Ingest of FSA payment files with names and addresses
- This audit PR is T0. Do not merge it as a network change.

Rollback for any T3 fetch: pause schedules, set `CONNECTOR_ALLOW_NETWORK=false`, leave stored observations in place, keep badges on any row that is still example or placeholder.

## Acceptance criteria (testable)

1. The spec names FRED, EIA, USDA NASS, Tiingo, BLS, Pink Sheet, FDC, and World Data feeds, with flags and fixture provenance.
2. Each app in section 2 has a screen table that marks fake, placeholder, recorded, estimated, missing, or live-capable data.
3. Flour, butter, milk, eggs, yeast, salt, diesel, and lumber each have a placeholder row and a candidate real source, or an explicit missing note (yeast).
4. Each candidate in section 4 has coverage, update frequency, access, licensing, rate limits, reliability, quality, cost, and complexity.
5. Section 5 ranks eight integrations.
6. Section 6 lists labels that keep missing or synthetic values from looking live.
7. Section 7 lists live fetch, keys, and outbound sends as T3.
8. `CONNECTOR_ALLOW_NETWORK` remains false in code and examples. This change adds documentation only.

## Test plan

- Docs only. `make check` on the branch. No new tests. No live network.

## Rollout

- Feature flag: none. Network stays off.
- Migration: none.

## Open questions

None that block this audit. Wiring any ranked source is a later spec.

## Permission boundary

- [x] Read repository files
- [x] Read public documentation pages
- [x] Edit `docs/specs/data-source-audit.md`
- [x] Run local checks
- [ ] Call live vendor APIs
- [ ] Turn `CONNECTOR_ALLOW_NETWORK` on
- [ ] Add keys, deploy, or send outbound messages

## Verification evidence

- Branch: `cursor/data-source-audit`. Worktree: `/workspace/worktrees/cursor/data-source-audit`. Audited tip: `main` `8e1f0b8`.
- `CONNECTOR_ALLOW_NETWORK` stayed false. No live vendor API was called.
- `platform_app/apps/brokerage/tests/test_messages.py` is on current `main`. Lines 391 and 397 use the test fixture `client_token` value `tok-12345678`. Those strings are test tokens, not live secrets.
- First `VENV=.venv/bin make check` on this worktree, before the rebase onto `8e1f0b8`:
  - ruff: passed
  - finite-check: ok
  - binary-size: ok
  - hooks-test: 113/113
  - pytest SQLite: passed (3731 collected; demo port tests need `ss` from iproute2)
  - pytest Postgres: passed on this VM's Postgres 16 + PostGIS (Postgres 17 is not in the apt repo here)
  - migrations-check: one head `0039_brk_brokerage`, `flask db check` clean
  - secrets: **failed**. gitleaks 8.16.0 reported 2 `generic-api-key` hits at `platform_app/apps/brokerage/tests/test_messages.py` lines 391 and 397. Those lines are on current `main`. The matched strings are the test fixture `tok-12345678`, not live secrets. This docs change did not add those hits. Brokerage files were left untouched.
- SKIPPED: none after the rerun. The secrets gate is a fail, not a skip.
- After this correction, `VENV=.venv/bin make check` was rerun on the rebased docs-only branch:
  - ruff, finite-check, binary-size, hooks-test: passed
  - pytest SQLite: passed
  - pytest Postgres: passed
  - migrations-check: one head `0039_brk_brokerage`, `flask db check` clean
  - secrets: **failed**. Same 2 gitleaks hits on current `main` at `test_messages.py` lines 391 and 397 (`tok-12345678` test fixture). Not live secrets. Brokerage files were left untouched.
- GitHub CI status is reported on the PR after push.
