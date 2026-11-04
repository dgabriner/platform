# Data core: series, connectors, schedules

Source audit and `flask data refresh-sources`: [data-sources.md](data-sources.md).

Shared by every app (`platform_app/core`). An app that needs prices, rates or any other
dated numbers stores them as **series** with **observations**, filled by a **connector** on
a **schedule** through the existing job queue. Branch `p2.1-data-core`, migration
`0018_data_core`.

## Tables (`core/models/series.py`)

| Table | Columns | Notes |
|---|---|---|
| `series` | `source`, `external_id`, `title`, `units`, `frequency`, `metadata` (JSON; model attribute `meta`), `last_fetched`, `created_at`, `updated_at` | unique (`source`, `external_id`); `source` is the connector name. Platform-wide, not workspace-scoped |
| `observations` | `series_id`, `date`, `value`, `updated_at`, `fetched_at` | unique (`series_id`, `date`); missing values are not stored. `fetched_at` (UTC, from P2.7): when the source last answered with the value (a cache hit keeps the cached response's own time, P2.8); NULL for hand-written values and rows stored before P2.7 |
| `series_schedules` | `series_id` (unique), `interval_seconds`, `enabled`, `next_run_at`, `last_enqueued_at` | one schedule per series |
| `ingest_runs` | `connector`, `series_id`, `series_key`, `trigger`, `job_id`, `status`, `since`, `rows_fetched`, `rows_upserted`, `http_requests`, `error`, `started_at`, `finished_at` | one row per refresh attempt; `status` is `running`, `ok`, `error`, `not_configured`, `budget_exhausted` or `computed` |
| `connector_budgets` | `connector`, `day` (UTC), `requests`, `updated_at` | unique (`connector`, `day`); the shared daily request budget (P2.7) |

Writing observations: `platform_app.core.data.upsert_observations(series_id, [(date, value), ...])`.
It is one `INSERT ... ON CONFLICT (series_id, date) DO UPDATE ... WHERE value IS DISTINCT FROM
excluded.value` per 500 rows, the same statement on SQLite (3.35 or newer, for `RETURNING`) and
Postgres. Running it twice with the same data changes nothing; the return value is the number of
rows inserted or changed. Pass `fetched_at=` (refresh does) to stamp every given row, unchanged
values included; without it, inserted or changed rows get `fetched_at` NULL. The observations API
returns the stamp with `?fetched_at=true`. Delete a series with `delete_series()` (SQLite does not enforce the
`ON DELETE CASCADE` foreign keys, so observations are removed explicitly).

## Connectors (`core/connectors/`)

```python
from platform_app.core.connectors import Connector, Point, RateLimit, SeriesMeta, register

@register
class EiaConnector(Connector):
    name = "eia"                       # stored in series.source
    title = "EIA"
    env_key = "EIA_API_KEY"            # read from app config / env; None if no key is needed
    base_url = "https://api.eia.gov/v2"
    rate_limit = RateLimit(4, 1)       # shared by all processes; keep under the vendor's limit
    daily_budget = 9000                # requests per UTC day, all processes (vendor free tier)
    cache_ttl = 600                    # reuse identical 200 responses for 10 minutes (None: off)
    auth = "query:api_key"             # how the key is sent
    license_note = "..."               # short terms note + vendor URL (see 20-connectors.mdc)
    lookback_days = 30                 # re-read recent history to catch revisions

    def fetch_series(self, external_id) -> SeriesMeta: ...
    def fetch_observations(self, external_id, since=None) -> list[Point]: ...
```

* HTTP goes through `self.client.get_json(url, params)` (`core/connectors/http.py`): stdlib
  `urllib`, timeout `CONNECTOR_HTTP_TIMEOUT`, retries on 429, 5xx and network errors up to
  `CONNECTOR_MAX_RETRIES` with exponential backoff (1 s, 2 s, 4 s ... capped at 60 s) or the
  server's `Retry-After`. Other 4xx answers are returned to the connector, which raises
  `NotFound` or `ConnectorError`. The API key is redacted from logged URLs and stored errors
  (`Connector.redact()`), both as typed and in its URL-encoded forms (`urllib.parse.quote()`
  and `quote_plus()`), which is how it appears in a query string.
* **Response size cap.** The HTTP client reads bodies in 64 KB chunks and stops as soon as a body
  passes the connector's `max_body_bytes` (default 50 MB; Pink Sheet 20 MB; `None` turns it off).
  A `Content-Length` over the cap fails before any body is read. The error is `BodyTooLarge`, a
  `PermanentError`, so neither the client nor the job queue retries it.
* **Redirects.** The real transport follows redirects as urllib does, with two refusals
  (`RedirectRefused`, a `PermanentError`): a redirect from https to http is always refused, for
  every connector; and a connector with `allowed_hosts` set (Pink Sheet:
  `thedocs.worldbank.org`) refuses a redirect to any other host. Connectors without an
  allowlist keep following cross-host redirects.
* **Daily request budget** (`core/connectors/budget.py`). Every request, retries included,
  first claims one unit of the connector's budget for the current UTC day with one atomic
  `INSERT ... ON CONFLICT (connector, day) DO UPDATE SET requests = requests + 1 WHERE requests
  < limit RETURNING requests` on its own short transaction. The count lives in
  `connector_budgets`, so it survives restarts and every web worker, `flask worker` and CLI
  process share it. When it is spent the request is not sent and `BudgetExhausted` is raised.
  `refresh_series` also refuses up front a refresh that needs more requests than are left
  (`Connector.estimate_requests()`), and stores the run as `budget_exhausted` (never raised,
  never retried; it resets at 00:00 UTC). Defaults are the vendor free tier where one is
  published: tiingo 1000 (Starter: 1,000 requests/day), and conservative caps where only rate
  guidance exists: fred 10000, eia 9000, usda 1000. bls follows its key tier: 25 without
  `BLS_API_KEY` (v1), 500 with it (v2). Override with
  `CONNECTOR_DAILY_BUDGETS="tiingo=500,fred=2000"` (`none` removes a cap). `flask data
  connectors`, `/api/v1/connectors` and the admin Connectors page show today's use.
* **Raw response archive** (`core/connectors/archive.py`), behind `CONNECTOR_RAW_ARCHIVE` (on by
  default, off in `TestingConfig`). Every response, retried ones included, is written as gzip
  JSON to `CONNECTOR_RAW_ARCHIVE_DIR` (default `instance/raw_archive/`, not committed) at
  `<connector>/<UTC day>/<time>-<ingest run id or adhoc>-<id>.json.gz`, with the URL and body
  passed through `redact()` first. A failed write is logged and the ingest goes on. HTTP cache
  hits are not archived (no response was received), so a run's archive can have gaps: a run
  answered partly or wholly from `connector_http_cache` has fewer files than requests it made,
  or none. The response it reused is the one archived by the earlier run that fetched it
  (within `cache_ttl`); use `flask data refresh --full` when a run must archive every response.
* **Raw archive retention** (`prune_archive()` in the same module). Files older than
  `CONNECTOR_RAW_ARCHIVE_MAX_AGE_DAYS` (default 30) are deleted, then the oldest files until the
  archive fits in `CONNECTOR_RAW_ARCHIVE_MAX_MB` (default 1024); `0` turns either limit off.
  Age is the file's modification time. Only `*.json.gz` files (and `.tmp` leftovers older than
  an hour) are deleted, symlinks are never followed, and emptied day folders are removed. It
  runs from the nightly digest (`CONNECTOR_RAW_ARCHIVE_PRUNE_NIGHTLY`, default on, off in
  tests; the result has `raw_archive_pruned_files`), as the `prune_raw_archive` job, and by
  hand with `flask data prune-archive [--max-age-days N] [--max-mb N] [--dry-run]`. It prunes
  the archive folder even when `CONNECTOR_RAW_ARCHIVE` is off, so old files still age out.
* Core connectors are every module in `core/connectors/` except the framework ones. An app adds
  its own in `apps/<name>/connectors.py` (or a `connectors/` package); it is loaded only when the
  app is enabled, and connectors of disabled apps are hidden.
* Keys come only from the environment. A connector whose key is unset is **not configured**: the
  app starts normally, `flask data connectors`, `/api/v1/connectors` and `/admin` say which
  variable to set, and every refresh is stored as a `not_configured` run (never raised, never
  retried).

### FRED (`core/connectors/fred.py`)

`fred`, https://api.stlouisfed.org/fred, key in `FRED_API_KEY` (free:
https://fred.stlouisfed.org/docs/api/api_key.html). Uses `fred/series` for metadata and
`fred/series/observations` (paged by `limit`/`offset`, 100000 per page) for values. FRED's
missing-value marker `.` is skipped. Rate limit 100 requests per 60 s, shared by all processes
(FRED allows 120 per minute). Each refresh re-reads the last 90 days before the newest stored date, so
revisions are picked up; unchanged values are not rewritten.

**Stored values are the latest revision.** The 90-day lookback overwrites a revised value in
place: there are no vintages (no `vintage_ts`, no history of earlier releases), so you cannot
ask what a value was before it was revised. Do not use these series for real-time or
backtest work that needs the data as first published.

### EIA (`core/connectors/eia.py`)

`eia`, https://api.eia.gov/v2, key in `EIA_API_KEY` (free:
https://www.eia.gov/opendata/register.php). `external_id` is an EIA series id such as
`PET.EMM_EPM0_PTE_NUS_DPG.W`. Metadata and observations both use `GET /v2/seriesid/{id}`
(path-encoded). Null values are skipped; periods may be yearly, monthly, or daily. Rate limit
4 requests per second, shared by all processes. Lookback 30 days.

### USDA NASS (`core/connectors/usda.py`)

`usda`, https://quickstats.nass.usda.gov/api, key in `USDA_NASS_API_KEY` (free:
https://quickstats.nass.usda.gov/api). `external_id` is a Quick Stats filter query string
without the key, for example
`commodity_desc=CORN&statisticcat_desc=PRICE RECEIVED&agg_level_desc=NATIONAL&freq_desc=MONTHLY`.
Every row in the response must share the same `short_desc`, `agg_level_desc`, `state_alpha`,
`freq_desc`, `location_desc`, `domain_desc` and `domaincat_desc`; mixed queries raise
`ConnectorError`. Duplicate dates with different values also raise. Suppressed cells
(`(D)`, `(Z)`, ...) are skipped. Weekly rows use `week_ending`; monthly use
`reference_period_desc`; only the exact `YEAR` period is annual (Jan 1). Forecast vintages
such as `YEAR - AUG FORECAST` are refused. Rate limit 15 per 60 s, shared by all processes.
Weekly refresh default.

### Tiingo (`core/connectors/tiingo.py`)

`tiingo`, https://api.tiingo.com/tiingo, key in `TIINGO_API_KEY` (free Starter plan, no card:
https://www.tiingo.com/). `external_id` is a ticker such as `AAPL` (must match
`/^[A-Z0-9.\-]{1,12}$/`). Metadata from `/tiingo/daily/{ticker}`; prices from
`/tiingo/daily/{ticker}/prices` using `adjClose` when present, else `close`. Path segments
are URL-encoded. The token is sent as the `token` query param. Rate limit 40 per hour, shared
by all processes (under the free Starter cap). Attribution is required by Tiingo's free plan.

### BLS (`core/connectors/bls.py`)

`bls`, https://api.bls.gov/publicAPI (https://www.bls.gov/developers/). **Works without a key.**
With `BLS_API_KEY` unset the connector is still configured and uses the public v1 API (25
queries per day, 10 years per query, no catalog). With `BLS_API_KEY` set (free registration:
https://data.bls.gov/registrationEngine/) it uses v2 (500 queries per day, 20 years per query)
and sends the key as the `registrationkey` query param, which also brings catalog metadata
(title, seasonality, survey). The daily budget follows the tier (25 or 500, overridable with
`CONNECTOR_DAILY_BUDGETS`); rate limit 40 per 10 s, shared by all processes (BLS allows 50).
`external_id` is a BLS series id such as `CUUR0000SA0` (CPI-U, all items, not seasonally
adjusted); upper case letters, digits, `_`, `-` and `#` only. Both metadata and values use
`GET /timeseries/data/{id}`, values in `startyear`/`endyear` windows (all history the first
time: windows back from this year until one is empty after data was found). Periods `M01`..`M12`
map to the first of the month, `Q01`..`Q04` to the first of the quarter, `S01`/`S02` to Jan 1
and Jul 1, `A01` to Jan 1; annual averages inside sub-annual series (`M13`, `Q05`, `S03`) and
`-` values are skipped. "Series does not exist" and "Invalid Series" raise `NotFound`; the
vendor's own daily threshold ends the run as `budget_exhausted`. BLS sends errors (threshold, bad
key, server trouble) as HTTP 200, so the connector drops them from the HTTP cache (`HttpClient.discard_cached()`) and the next
request asks BLS again; "does not exist" and "Invalid Series" (sent with status
`REQUEST_NOT_PROCESSED`) answers stay cached. Lookback 366 days. Terms:
public domain, cite BLS and the retrieval date
(https://www.bls.gov/developers/termsOfService.htm).

**Cost of a full-history refresh with no BLS key:** it walks 10-year windows (one v1 query
each) back from this year, so CPI (`CUUR0000SA0`, data from 1913) takes about 12 of the 25
daily v1 queries (13 counting the metadata request when the series is added). A second long
series the same day can run out of the 25, which ends that run as `budget_exhausted`. Set `BLS_API_KEY` (v2: 20-year windows, 500 queries per day) before
backfilling several long series.



### World Bank Pink Sheet (`core/connectors/pinksheet.py`)

`pinksheet`, public monthly Excel workbook from the World Bank Commodity Markets
Pink Sheet (https://www.worldbank.org/en/research/commodity-markets). **No API key.**
`external_id` is a short column code such as `CRUDE_BRENT`, `WHEAT_US_HRW`, or `NGAS_US`
(see `SERIES` in the connector). One HTTP GET downloads the workbook; every series is
parsed from that file (stdlib OOXML reader in `xlsx_lite.py`, no extra dependency).
The parser reads the `Monthly Prices` sheet (else the first sheet), finds the header as the first of the top 15 rows naming two or more known commodities by code or long title (for example `Crude oil, Brent`), accepts `1960M01`, ISO or Excel-serial periods, and skips `..` style markers. The default URL is the October 2026 edition (doc id `74e8be41ceb20fa0da750cda2f6b9e4e-0050012026`). **The World Bank doc id changes with each edition**, so update `WORKBOOK_DOC_ID` in the connector (or set `PINKSHEET_WORKBOOK_URL`) when a new edition moves the file; an old id answers 404 (`NotFound`). The URL must be https on `thedocs.worldbank.org`; anything else is refused. Rate limit
2 requests per second, daily budget 48 (one download covers a whole refresh pass). Cache
TTL 1 hour. Lookback 400 days. Offline fixtures live in `tests/fixtures/pinksheet/`. `flask seed` (Commodities) creates the catalog's Pink Sheet schedules paused; resume one with `flask data schedule pinksheet:COCOA --resume` (see `platform_app/apps/commodities/README.md`). **Thresholds are parked:** the Commodities catalog's `alert_above` / `alert_below` values were set against the synthetic fixture; against the real October 2026 workbook 16 of 21 mapped series sit above `alert_above`. Recalibrate them when live refresh is turned on.

## Refreshing (`core/data/refresh.py`, `schedules.py`, `tasks.py`)

* `refresh_series(series, trigger=...)` fetches metadata (when missing, or with `full=True`) and
  observations since `newest stored date - lookback_days` (all history the first time), upserts
  them, sets `last_fetched` and stores an `IngestRun`. Every run also writes one JSON log line,
  `ingest run finished`, with the counts, duration and error.
* A series with `metadata.computed` true, or source `derived`, is not fetched. The run is stored
  as `computed` with message `computed, not fetched` (not an error, not retried, no HTTP).
  `flask data refresh` and `flask data refresh --all` treat that run as success.
* After a successful refresh (`status` ok, including when no rows changed), core runs callbacks
  registered with `register_post_refresh` (`core/data/hooks.py`). Callbacks from a disabled app
  are skipped. A callback that raises is logged and does not fail the refresh. World Data
  registers one that recomputes `derived:DGS10_MINUS_DGS2` after `fred:DGS10` or `fred:DGS2`.
* Job `refresh_series(series_id, trigger, full)` runs that in the worker. A failure is stored on
  its run and re-raised, so the queue retries with backoff and alerts after the last attempt.
  `NotFound` (the source does not know the id), `not_configured` and `budget_exhausted` are
  stored but not retried. A connector `PermanentError` (oversized body, unreadable workbook,
  refused URL or redirect) is re-raised as not retryable, so the job ends `failed` on its first
  attempt and alerts once.
* Schedules: the scheduler (in-process with `SCHEDULER_ENABLED=true`, or `flask worker`) checks
  `series_schedules` every `DATA_SCHEDULE_SECONDS` (default 60). Each due row is claimed with an
  atomic `UPDATE ... WHERE next_run_at = <old>` and becomes one `refresh_series` job with a
  dedupe key, so several schedulers never double-enqueue. The next run is counted from now, so a
  stopped worker does not cause a burst of catch-up runs. `flask data refresh --due` or the
  `enqueue_due_refreshes` job do the same by hand.
* **Several workers are fine on Postgres.** Job claims use `FOR UPDATE SKIP LOCKED`
  (`docs/jobs.md`), and both connector limits, the daily budget and the short-window rate limit,
  are shared through the database (next section), so two workers (or a worker plus a web
  process with `SCHEDULER_ENABLED=true`) together stay within a vendor's limits. Tested with two
  real processes in `tests/test_two_process_workers.py`. On SQLite keep a single `flask worker`:
  claims and limits are safe there too, but every write waits on the one database lock.

## Shared rate limits (`core/connectors/ratelimit.py`, table `connector_rate_limits`)

Two limits apply to every connector request, both shared by all processes through the
database:

1. The **daily budget** (above, `connector_budgets`): one unit per request per UTC day. This is
   the only place requests are counted.
2. The **short-window rate limit** (`rate_limit`, for example `RateLimit(100, 60)` for FRED).
   With `CONNECTOR_RATE_LIMIT_BACKEND=db` (the default) it is a sliding window of recent call
   times stored in `connector_rate_limits`, one row per connector, so all web workers,
   `flask worker` processes and CLI runs share it.

Every connector gets both through `self.client` (`HttpClient.get`, budget first, then the
window), so FRED, EIA, USDA NASS and Tiingo all use the same path; a connector never calls the
limiter itself.

* Each window check is one short transaction on its own connection, never the caller's
  session. It UPDATEs the connector's row first (a row lock on Postgres, the write lock on
  SQLite), then reads the recent call times, drops those older than the window, and either
  records the call or sleeps until the oldest call ages out and tries again. Concurrent callers
  are serialized by that lock, so the window is never overspent (tested with 4 engines on a
  SQLite file and on Postgres, and with two `python` processes on each: exactly 7 attempts pass a
  limit of 7).
* Call times are wall-clock Unix seconds, so hosts that share one database need synced clocks.
* On SQLite, "database is locked" answers under contention are retried for up to 5 s. If the
  table cannot be used at all (database down, migration not applied), the request falls back
  to the old per-process window and logs `shared rate limit unavailable`.
* Callers must not hold a write transaction on a SQLite file while a connector fetches (the
  budget claim and the window would wait on that lock). `refresh_series` fetches everything
  before it writes any row for this reason.
* `CONNECTOR_RATE_LIMIT_BACKEND=memory` keeps per-process windows (N processes may spend N
  times the limit). Code outside an app context always uses the per-process window.

## HTTP response cache (`core/connectors/cache.py`, table `connector_http_cache`)

A connector opts in with `cache_ttl = <seconds>` (the base default is None: off). Core
connectors: FRED 600, EIA 600, USDA NASS 3600, Tiingo 900, BLS 3600, Pink Sheet 3600. All of them get the cache through
`self.client`, the same path as the rate limiter. An identical request (same
connector, URL and query, in any parameter order, and the same API key) made within the TTL is
answered from `connector_http_cache` by any process: no network call, no rate-limit slot, and
not counted in `http_requests` or the daily budget (the `ingest run finished` log line has
`cache_hits`). A hit is not written to the raw archive either: only real responses are, so
the archive of a run served from the cache has gaps (see Raw response archive above).

* Only `200` responses are stored, at most `CONNECTOR_HTTP_CACHE_MAX_BYTES` (default 5 MB) each.
  Retries, 4xx and 5xx answers always go to the network.
* The key is a SHA-256 of the request, so the API key is never stored. Before a write the
  `url`, every header name and value and the body go through the connector's `redact()`
  (binary bodies round-trip byte for byte), and an entry that still holds the key afterwards
  in any form (raw, `quote()`, `quote_plus()`, or JSON-escaped, as a key with a quote or
  backslash can be) is not cached at all (`http cache write skipped` in the log). A hit
  returns the redacted entry. Expired rows of a connector are deleted when it stores a new
  response.
* Provenance: every response carries `fetched_at`, when the source answered. A hit returns the
  entry's own `fetched_at`, and `refresh_series` stamps `observations.fetched_at` and
  `series.last_fetched` with the oldest `fetched_at` of the observation responses it used, so
  values served from the cache are never stamped as fresher than they are.
* `refresh_series(full=True)` (`flask data refresh --full`) skips cache reads, so a full refresh
  always asks the source (and refreshes the cache). A normal refresh within the TTL may reuse a
  response, so a value revised at the source shows up after at most `cache_ttl` seconds.
  Keep `cache_ttl` well under the shortest refresh interval (a test checks the core connectors
  stay at or under one hour and under their default refresh), or a scheduled refresh can keep
  reading an old response.
* Best-effort: a database error is logged (`http cache read failed` or `write failed`) and the
  request goes to the network. Reads and writes use their own connection, never the caller's
  session. `CONNECTOR_HTTP_CACHE=false` turns it off.

## CLI

```bash
flask data connectors                              # configured or not (keys never shown)
flask data add-series fred DGS10 [--every 1d|6h|none] [--no-fetch] [--refresh]
flask data series [--source fred]                  # counts, latest date, schedule
flask data refresh DGS10 [fred:CPIAUCSL ...] [--full] [--enqueue]
flask data refresh --all | --due
flask data refresh-sources                         # free catalog; needs CONNECTOR_ALLOW_NETWORK=true to fetch
flask data schedule DGS10 --every 6h | --pause | --resume | --remove
flask data runs [--limit 20] [--series DGS10] [--status error]
flask data prune-archive [--max-age-days 30] [--max-mb 1024] [--dry-run]   # raw archive retention
flask data observations DGS10 [--limit 10]
```

A series is named by id, `source:external_id`, or an external id that is unique across sources.
`refresh` without `--enqueue` runs in the current process and exits 1 if any run failed or the
connector is not configured.

## API (`/api/v1`, docs at `/docs`)

| Method and path | Role | Token scope |
|---|---|---|
| `GET /series?source=&q=&limit=&offset=` | viewer | `series:read` |
| `GET /series/{id}` (adds observation count, first and latest date) | viewer | `series:read` |
| `GET /series/{id}/observations?start=&end=&limit=&order=` | viewer | `series:read` |
| `GET /connectors` | viewer | `series:read` |
| `GET /ingest-runs?series_id=&status=&limit=` | viewer | `series:read` |
| `POST /series` `{"source", "external_id", "refresh_every": "1d" or null, "refresh_now": true}` | platform owner | `series:write` |
| `POST /series/{id}/refresh` `{"full": false}` (202, returns the job id) | platform owner | `series:write` |
| `PUT` / `PATCH /series/{id}/schedule` `{"every": "6h", "enabled": true}` | platform owner | `series:write` |
| `DELETE /series/{id}/schedule` | platform owner | `series:write` |

`observations` returns the most recent `limit` (default 1000, at most 20000) rows between `start`
and `end` (inclusive), sorted by `order` (default `asc`). Writes never call the source during the
request: `POST /series` stores the series (409 if it exists, 422 for an unknown connector) and
queues a `refresh_series` job that fetches metadata and values. If the connector is not
configured, the response has a `note` saying which variable to set.

### Who may change series

Series are global: every workspace reads the same rows, so a write in one workspace changes the
data of all the others. Writes (add, schedule, refresh, delete) are therefore **platform-owner
only**: the platform owner is a user who owns the default workspace (`User.is_platform_owner`,
the same rule as `/admin`). Reads stay at viewer in any workspace.

* API: write endpoints use `@requires_platform_owner` (`core/auth/decorators.py`). Workspace
  admins, and owners of other workspaces, get 403.
* Tokens: `series:write` is in `PLATFORM_OWNER_SCOPES` (`core/scopes.py`). `issue_token` (used
  by `flask tokens create`, `/admin`, the dashboard and `POST /api/v1/auth/token`) refuses an
  explicit `series:write` or `series:*` unless the token is a user token of the platform owner.
  Service accounts never qualify (their role ceiling is at most `admin`). Wildcards such as
  `*:*` or `*:write` can still be issued for other scopes, but `ApiToken.allows` never lets them
  (or any stored token) use `series:write` unless the token's owner is the platform owner at the
  time of the request; demoting the owner takes the right away from their existing tokens.
* Bots read with a `series:read` service-account token. A script that must add or refresh
  series uses a token of the platform owner, or `flask data` on the server:

```bash
flask service-accounts create macro-bot --role viewer
flask tokens create --service-account macro-bot --scopes series:read
flask tokens create --user owner@example.com --workspace default --scopes series:read,series:write
```

* Admin: the Data views are under `/admin`, which is already platform-owner only.
* CLI: `flask data` is not permission-gated. It runs with shell and database access to the
  server, which is already platform-owner level, so it is unchanged.

## Admin (`/admin`, platform owner: owners of the default workspace)

Menu **Data**: Connectors (configured or not, key variable, rate limit, last run, last success),
Series (add with a connector picker; "Refresh now" action; delete removes observations too),
Series schedules, Observations (read-only, filter by series and date), Ingest runs (read-only).
`/health` adds `checks.data`: series count, last ingest run and refresh errors in the last 24 h.

## Adding a FRED series once a key exists

```bash
echo 'FRED_API_KEY=<your key>' >> .env              # or the env of the web and worker processes
flask data connectors                               # fred should say "configured"
flask data add-series fred DGS10 --every 1d --refresh
flask data observations DGS10
flask data runs --limit 5
```

The worker (`flask worker`, or `SCHEDULER_ENABLED=true` in the web process) then refreshes it
daily. A series added before the key existed (title equals its id) gets its metadata on the
first successful refresh: `flask data refresh DGS10`.

## Tests

No test touches the network. `TestingConfig` sets `FRED_API_KEY=None` and
`CONNECTOR_ALLOW_NETWORK=False` (the real transport refuses to connect). `BaseConfig`
defaults that flag to false as well, so a process opens connections only when the
environment sets `CONNECTOR_ALLOW_NETWORK` true. Tests replay responses
with `platform_app.core.connectors.testing.FakeTransport` set as
`app.extensions["connector_transport"]` (`connector_sleep` skips backoff waits). FRED fixtures
live in `tests/fixtures/fred/` (see the README there for how to re-record them with a real key).

## Not built yet (next steps)

* The raw archive is files only, with no link from the admin pages yet.
* No vintages (`vintage_ts`): a revised value replaces the old one, so stored values are
  always the latest revision.
* Series are global. If apps ever need private series, add a nullable `workspace_id`.
* Schedules are intervals, not cron expressions.
