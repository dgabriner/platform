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
| Seed | four theses (oil, rates, BTC, shipping): claims/falsifiers, series links when present, evidence notes, related-thesis edges |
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

Not present in the offline demo seed (left out on purpose; add later if you ingest them):

- EIA diesel stocks / product supplied
- Brent or WTI via EIA or FRED (`DCOILBRENTEU`, `DCOILWTICO`, `PET.RWTC.D`)
- CPI energy subset (only all-items CPI is fixture-seeded)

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

PET weekly release RSS is not seeded (no stable official stub in this slice); EIA Today in
Energy covers the energy news stub instead.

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
| `oil_energy` | Scarcity / volatility (existing) | fake crude/energy, BLS CPI, optional EIA/FRED |
| `rates` | Higher for longer vs cut cycle | FRED FEDFUNDS/DGS10/T10YIE/UNRATE, BLS CPI, fake bond |
| `crypto` | BTC as leveraged liquidity/risk asset | fake SPY/bond, FRED DGS10/T10YIE if present; no exchange APIs |
| `shipping` | Route-constrained containers | fake crude/diesel/energy, BLS CPI; share oil-linked bunker proxies |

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

## Next steps

1. Parked Lows: create API `browser_page` URL allowlist; feeds `bool_field` Enabled default; search tests still oil-only asserts; W2.3 Lows (DB self-link check, bidirectional related lists).
