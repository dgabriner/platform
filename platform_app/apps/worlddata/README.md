# World Data (`worlddata`)

Thesis-first world data app. Organizes public series and news around theses. First slice:
oil and energy (support or weaken claims with linked series and news). Reuses core
connectors, series, observations, jobs, watchlists, alerts and inbox.

See `/workspace/platform-plan/WORLD_DATA_V1_DESIGN.md` for the full v1 plan.

## What is here

| Piece | Where |
|---|---|
| Home page | `/worlddata/` macro board: theses grouped by domain + outgoing related count (filter status/domain); nav "World Data" (order 160) |
| Thesis detail | `/worlddata/theses/<id>`: summary, jump nav, claims, falsifiers, related theses, linked series, evidence timeline (stance mix + claim jump links) |
| API | `/api/v1/theses`, `/detail`, `/api/v1/claims`, `/api/v1/series-links`, `/api/v1/evidence` |
| Scopes | `worlddata:read` / `worlddata:write` |
| Seed | four starter theses (oil, rates, BTC, shipping) plus demo USD/MXN and agriculture projects: claims/falsifiers, series links when present, evidence notes, related-thesis edges, fixture macro series |
| Tables (W1.2) | `wd_theses`, `wd_claims`, `wd_series_links`, `wd_evidence` (migration `0026_wd_worlddata`) |
| Feeds / news (W1.5) | `wd_feeds`, `wd_news_items` (migration `0027_wd_feeds_news`); API `/api/v1/feeds`, `/api/v1/news-items` |
| Related theses (W2.3) | `wd_related_theses` (migration `0028_wd_related_theses`); roles drives / driven_by / correlates / hedges |
| RSS job | `poll_worlddata_feeds` (enqueue or API poll); fixtures under `fixtures/rss/` |
| Browser (W1.6) | `browser_page` kind; allowlist + `fixtures/browser/`; live flag off by default |
| News inbox (W1.7) | `/worlddata/news/`: tag stance, attach to thesis/claim as evidence |
| Feeds UI (W1.7) | `/worlddata/feeds/`: list/add/enable/poll (member+) |

Feeds and news tables are W1.5. No new migration in W1.3/W1.4.

## Models (W1.2)

Workspace-scoped rows. Child tables also carry `workspace_id` and FK to `wd_theses`.
`wd_series_links.series_id` points at core `series`. `wd_evidence.created_by` is an
optional FK to `users`.

## Thesis UI and seed (W1.3 / W2.2)

List and detail pages plus thesis/claim API. Seed inserts four active theses filterable by
domain: `oil_energy`, `rates`, `crypto`, and `shipping`. Oil keeps four claims and six
falsifiers from the scarcity map; rates, BTC, and shipping follow the multi-macro plan and
shipping containers map. Series links attach only when the Series row already exists.

## Series links and evidence (W1.4)

Thesis detail lists linked series (role support / weaken / context, optional claim) with
charts from core observations, plus an evidence timeline (manual notes tagged support /
weaken / neutral). Members can add or remove links and add or edit notes.

### Seeded series for the oil thesis

Linked when the Series row already exists (never invents live connector keys):

| Series | Role | Notes |
|---|---|---|
| `fake:FAKE-CRUDE-DEMO` | support | thesis-level and volatility claim |
| `fake:FAKE-ENERGY-DEMO` | context | thesis-level |
| `bls:CUUR0000SA0` | context | all-items CPI when BLS demo seed has run (often on a second `flask seed`) |
| `fred:DCOILWTICO` | support | WTI definition only (no observations until a live refresh) |
| `fred:DCOILBRENTEU` | support | Brent definition only (no observations until a live refresh) |
| `fred:DHHNGSP` | context | Henry Hub definition only (no observations until a live refresh) |

Not present in the offline demo seed (left out on purpose):

- EIA diesel stocks / product supplied (`PET.RWTC.D` is linked only if that series already exists)
- CPI energy subset (all-items CPI and core PCE are the inflation pair)

## Feeds and news (W1.5)

Workspace-scoped `wd_feeds` and `wd_news_items` with fingerprint dedupe. RSS ingest parses
fixtures offline in tests and `flask seed`. Job `poll_worlddata_feeds` (or POST `/api/v1/feeds/<id>/poll`) fetches due enabled
RSS and browser_page feeds (FakeTransport in tests; no network).

### Seeded demo feeds

| Feed | URL | Fixture |
|---|---|---|
| Techmeme (demo fixture) | `https://www.techmeme.com/feed.xml` | `fixtures/rss/techmeme.xml` (2 items) |
| EIA Today in Energy (demo fixture) | `https://www.eia.gov/rss/todayinenergy.xml` | `fixtures/rss/eia_today_in_energy.xml` (3 items) |
| EIA Today in Energy page (browser fixture) | `https://www.eia.gov/todayinenergy/` | `fixtures/browser/eia_today_in_energy.html` (1 item) |

PET weekly release RSS is not seeded. Example RSS files for the parser tests
(`fixtures/rss/fed_press_all.xml`, `bls_latest.xml`, `bbc_business.xml`) are marked
`example` and are not loaded by seed. Live browser fetch stays off.

## Browser allowlist (W1.6)

`browser_page` feeds fetch one allowlisted HTML URL. Fixtures under `fixtures/browser/`.
Live GET is off unless `WORLDDATA_BROWSER_LIVE_FETCH=1` (and network is allowed).
`poll_worlddata_feeds` / `ingest_feed` handle both kinds. Raw HTML uses the connector
archive helper when archiving is on. Tests never hit the network unless marked
`@pytest.mark.network` (this suite still refuses without FakeTransport).

## News inbox and feeds UI (W1.7)

`/worlddata/news/` lists seeded and polled items. Members pick stance (support / weaken /
neutral) and a thesis (optional claim) to create `wd_evidence` with `source_type=news`.
`/worlddata/feeds/` lists feeds; members can add RSS or allowlisted browser_page rows,
toggle enabled, and poll. Nav adds News and Feeds. No new migration.

## Handbook

Status handbook captures `/worlddata/`, `/worlddata/theses/1` (seeded oil thesis), `/worlddata/news/`, and `/worlddata/feeds/` (W1.8).

## Thesis detail polish (W2)

Oil thesis detail is easier to browse without new models or live fetches:

- Jump nav to Claims, Falsifiers, Linked series, and Evidence
- Claims and falsifiers show expected-effect badges and stable `#claim-<id>` anchors
- Evidence stance mix counts; notes and series rows jump to the linked claim text

Still fixture and seed only. Live browser fetch stays off.

## Multi-macro seeds (W2.2)

Demo seed shows four theses. Domain filter on home already works. Live browser fetch stays off.

| Domain | Theme | Series prefs (skip if missing) |
|---|---|---|
| `oil_energy` | Scarcity / volatility (existing) | fake crude/energy, BLS CPI, FRED WTI/Brent/Henry Hub |
| `rates` | Higher for longer vs cut cycle | FRED Fed funds, 2y, 10y, computed 10y-2y spread, CPI, core PCE, unemployment, real GDP, industrial production, dollar index, BLS CPI, fake bond |
| `crypto` | BTC as leveraged liquidity/risk asset | fake SPY/bond, FRED DGS10/DTWEXBGS/T10YIE if present; no exchange APIs |
| `shipping` | Route-constrained containers | fake crude/diesel/energy, BLS CPI, FRED Brent and Henry Hub |

## Related theses (W2.3)

Directed edges in `wd_related_theses` (one role per workspace + from + to pair). Thesis detail
shows a Related theses list with role label and link. Seed wires oil, rates, crypto, and
shipping using the shipping map roles (shipping driven_by oil, shipping drives rates, plus
correlates among rates/crypto/oil). Members can add or remove links on detail. No graph UI.
Live browser fetch stays off.

## Macro board (W2.4)

Home is the multi-macro board: theses grouped by domain (A-Z; empty domain last as
`(none)`), each row showing the outgoing related-thesis count (same semantics as detail/API).
Status and domain filters still apply. Create-thesis form unchanged. Live browser fetch stays off.
No graph UI.

## Macro series (definitions)

`flask seed` registers this catalog: id, title, units, frequency, and source URL. It does not
write observations. Portfolio and thesis detail show "Waiting on a live fetch" until
`refresh_series` runs (FRED when `FRED_API_KEY` is set). The 10-year minus 2-year spread is
computed from stored DGS10 and DGS2 values after seed and after any successful refresh of
either yield. It is not fetched and not stored as a fake series. Refreshing the derived
series records ingest status `computed` with message `computed, not fetched`.
`fixtures/fred/macro_series.json` is example data (`example: true`) for tests of that refresh
path. A second seed does not add rows or observations.

| Series | Source | Units | Frequency | Source URL |
|---|---|---|---|---|
| CPI, all items | `fred:CPIAUCSL` | Index 1982-1984=100 | Monthly | https://fred.stlouisfed.org/series/CPIAUCSL |
| Core PCE price index | `fred:PCEPILFE` | Index 2017=100 | Monthly | https://fred.stlouisfed.org/series/PCEPILFE |
| Unemployment rate | `fred:UNRATE` | Percent | Monthly | https://fred.stlouisfed.org/series/UNRATE |
| 2-year Treasury yield | `fred:DGS2` | Percent | Daily | https://fred.stlouisfed.org/series/DGS2 |
| 10-year Treasury yield | `fred:DGS10` | Percent | Daily | https://fred.stlouisfed.org/series/DGS10 |
| 10y minus 2y spread | `derived:DGS10_MINUS_DGS2` | Percent | Daily | computed from DGS10 and DGS2 (not a FRED series, not a fake source) |
| Fed funds rate | `fred:FEDFUNDS` | Percent | Monthly | https://fred.stlouisfed.org/series/FEDFUNDS |
| Real GDP growth | `fred:A191RL1Q225SBEA` | Percent Change from Preceding Period | Quarterly | https://fred.stlouisfed.org/series/A191RL1Q225SBEA |
| Industrial production | `fred:INDPRO` | Index 2017=100 | Monthly | https://fred.stlouisfed.org/series/INDPRO |
| Broad dollar index | `fred:DTWEXBGS` | Index Jan 2006=100 | Daily | https://fred.stlouisfed.org/series/DTWEXBGS |
| WTI crude | `fred:DCOILWTICO` | Dollars per Barrel | Daily | https://fred.stlouisfed.org/series/DCOILWTICO |
| Brent crude | `fred:DCOILBRENTEU` | Dollars per Barrel | Daily | https://fred.stlouisfed.org/series/DCOILBRENTEU |
| Henry Hub gas | `fred:DHHNGSP` | Dollars per Million BTU | Daily | https://fred.stlouisfed.org/series/DHHNGSP |

BLS CPI-U (`bls:CUUR0000SA0`) is still the separate demo fixture from `flask seed`, not this catalog.
Portfolio tiles list the same ids. With no observations they say they are waiting on a live fetch.

## Research OS (first slice)

Thesis-first research pages, still fixture and seed only. Live browser fetch stays off. AI providers stay off.

| Page | Path |
|---|---|
| Dashboard | `/worlddata/` domain coverage, reviews due, pending evidence, open questions |
| Evidence review | `/worlddata/review/` pending reported claims |
| Lab | `/worlddata/lab/` as-of transforms, rolling and lag correlation (not causation) |
| Graph | `/worlddata/graph/` related-thesis edges; drives/driven_by labeled hypothesized |
| Briefing | `/worlddata/briefing/` daily or weekly, markdown export |
| Forecasts | `/worlddata/forecasts/` probability, resolution, mean Brier |
| Research | `/worlddata/research/` questions and deterministic job manifests |

Demo seed also loads USD/MXN (`fx`) and agriculture theses. `flask starter-data` still loads only the original four theses.

Migration `0046_wd_research_os` adds review fields, thesis confidence, versions, questions, forecasts, and jobs.

## Next steps

1. Parked Lows: create API `browser_page` URL allowlist; feeds `bool_field` Enabled default; search tests still oil-only asserts; W2.3 Lows (DB self-link check, bidirectional related lists).
2. Later research OS slices: general entity graph, more connector catalogs, `core/ai` providers behind shared interfaces.
