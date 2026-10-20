# Spec land-view: read only Land Intelligence app

- **Requested by:** Danny (via Land bot and Coder, 2026-10-20)   **Owner (builder):** Coder
- **App:** land (new)
- **Risk tier:** T2 (new app, new settings, a small core hook; no login change, no writes, no network)   **Date:** 2026-10-20

## Purpose
Show California Land Intelligence (CLI) on platform.sourflour.org without running CLI there. The box exports a finished view model as a SQLite file (design A+ in the Land bot's hosting draft, section 4, and Phase 1 in section 7). Platform Base renders, sorts and filters that file. It computes no scores and writes nothing.

## Pages
| Path | What it shows |
|---|---|
| `/land/` | Top 10 by exported rank, then the workbench grouped by `workbench_group`. Query args: `profile`, `sort` (rank, score, drive, price, acres, name, county, status), `dir` (asc, desc), `group`, `status`, `county`, `max_drive`, `min_score`, `q` (name contains). Unknown values fall back to defaults. |
| `/land/<property_id>` | Summary row, reasons, listing links, the dossier JSON as structured text, notes, decision state, research tasks, listing history. Profile links switch the dossier profile. |
| `/land/map` | MapLibre pins from `map_points` with the existing vendored MapLibre and `macros/maps.html`, plus a table that works without a map style. |
| `/land/compare?ids=a,b` | Up to 6 properties side by side for one profile. |

Every page has `<meta name="robots" content="noindex, nofollow">`, the header `X-Robots-Tag: noindex, nofollow`, `Cache-Control: private, no-store`, and the footer line `Data as of <generated_at in PT>, CLI <first 7 of cli_sha>`.

## Data contract v1 (as implemented)
This is the contract until Land ships `docs/contracts/platform-snapshot.schema-v1.json`. The tables as implemented are described in `tests/fixtures/land/schema-v1.json` (JSON Schema, one array of rows per table) so the two can be diffed. `tests/fixtures/land/make_snapshot.py` builds a fake file with exactly those tables.

- `meta(key, value)`: required keys `schema_version` (must be `1`), `generated_at` (ISO 8601, UTC when no offset), `cli_sha`, `scoring_version`, `row_counts` (JSON object), `sha256`. Optional `default_profile`.
- `properties_view`: one row per `(property_id, profile)`: `rank`, `name`, `county`, `score`, `score_band`, `workbench_group`, `reasons_json` (JSON array of strings), `drive_minutes`, `status`, `price`, `acreage`, `listing_links_json` (JSON array of `{label, url}`).
- `dossier_view(property_id, profile, dossier_json)`.
- `map_points(property_id, profile, lat, lng, label, score_band)`.
- `notes(id, property_id, created_at, author, body)`, `states(property_id, decision, updated_at)`, `research_tasks(id, property_id, title, status, updated_at)`, `listing_history(id, property_id, observed_at, status, price, url)`.
- Profiles are the distinct `profile` values in `properties_view`.
- `property_id` is an opaque key (a parcel key, `property:<id>`, or anything else up to 512 characters). It is never parsed. The dossier route uses a path converter and every link is built with `url_for`, so keys with `:`, spaces or `/` work. `/land/compare` takes repeated `ids=` values verbatim; a value that is not itself a key is read as a comma list. Keys the route cannot reach are refused by the import (`snapshot.key_is_routable`): a key that starts with `/` (Werkzeug merges the slashes and redirects), contains `//`, has a `.` or `..` path segment (browsers rewrite those before sending), or is exactly `map` or `compare` (other pages). `tests/test_land_view.py::test_unreachable_keys_are_documented` shows each case.

## Reading the file
- Setting `LAND_SNAPSHOT_PATH`, default `~/platform-data/land/current.sqlite` (with `~` expanded). Outside the release folder and git. Empty in the testing config.
- Opened per request with the stdlib `sqlite3` and the URI `file:<path>?mode=ro&immutable=1`, plus `PRAGMA query_only`. Never through SQLAlchemy and never against platform.db. Writes raise.
- A new file swapped in with `os.replace` is used from the next request on; a request that already opened the old file keeps reading it.
- No file: `/land/` and the other pages show "No snapshot yet" (200) and the home card is hidden.
- Missing required tables, an unreadable file, or a `schema_version` other than `1`: a "Snapshot not supported" page (503), a warning in the log, and no home card.

## Roles and access
- Land belongs to one workspace: `LAND_WORKSPACE_ID` (its numeric id, empty by default). While it is empty the app is unconfigured: every land page answers 404 (signed in or not) and the home card is hidden, even when a snapshot file exists. Startup refuses a value that is not a positive whole number.
- Session login required; anonymous users are sent to login.
- The current workspace must be `LAND_WORKSPACE_ID` (otherwise 403), and the role there must be in `LAND_ALLOWED_ROLES` (comma list, default `owner`; otherwise 403). A user who belongs to several workspaces sees land only while the land workspace is current. Startup refuses an unknown role name.
- Requests authenticated by a Bearer token (scoped or legacy) get 403 on every land page. There is no download or export route.
- The app has no nav entry and no home endpoint. The home card is the way in, and it shows only to users who pass the checks above.

## Untrusted data
All snapshot values are untrusted. Templates rely on Jinja autoescape and never use `|safe` on snapshot data. Dossier JSON is rendered as nested lists and definition lists of text. A listing link becomes an `<a>` only when its URL is absolute http or https with a host, and then with `rel="noopener noreferrer"` and `target="_blank"`; anything else (for example `javascript:`) is shown as plain text. URLs inside the dossier are never links. Map popups use MapLibre `setText`.

## Map style
`LAND_MAP_STYLE_URL` (default empty) is used only by `/land/map`. When empty, land uses `MAP_STYLE_URL` like the other apps; when both are empty the page shows the table only. The global `MAP_STYLE_URL` is unchanged. The app CSP has no named origins today (`img-src` and `connect-src` allow `https:`), so no per response CSP change is needed. If the CSP is ever tightened to named origins, add the land style origin on land responses only.

## Freshness
Expected staleness is hours: the box pushes after syncs and once a day. Every page shows the as of time in PT and the CLI SHA, so a stale view is visible.

## Core change
`home_cards` now honors an optional app hook `home_visible(user)` (user is None when signed out). False hides that app's card entirely; an exception hides the card and is logged, never breaking `/home`.

## Out of scope
- The import endpoint (token authenticated chunked upload and swap) is the separate T3 branch `land-import`.
- Any write (notes, decisions, research status): phase 2.
- Scoring, rescoring, sensitivity, live GIS checks: these stay on the box.
- The `/land/go` handoff (branch `land-go`, parked).

## Acceptance criteria (`tests/test_land_view.py`)
1. Anonymous users are redirected to login on all four pages.
2. Viewer, member and admin get 403 by default; admin gets 200 with `LAND_ALLOWED_ROLES=owner,admin`. `LAND_WORKSPACE_ID` unset gives 404 and no card; another workspace (or the land workspace not current) gives 403; the land workspace's owner gets 200.
3. Owner gets 200 on all four pages, with noindex meta, the X-Robots-Tag header and the footer line.
4. Bearer tokens get 401 or 403; no `/api/v1/land` route exists.
5. Profile, sort and filter query args change the list; junk values fall back.
6. No snapshot: empty state and no home card.
7. Unknown schema version or a garbage file: "Snapshot not supported" and a log line.
8. A `javascript:` listing URL is not rendered as a link; HTML in a note or the dossier is escaped.
9. Writes through the app's connection raise, and the file bytes are unchanged.
10. The map uses `LAND_MAP_STYLE_URL`, then falls back to `MAP_STYLE_URL`.
11. Replacing the file with `os.replace` between requests shows the new data.
13. Keys `property:42`, `a key with space` and `apn/123-456` open their dossiers and work in compare.
12. `tests/fixtures/land/schema-v1.json` matches the tables the fixture builds.

## Rollout
- The app is on with the others but answers 404 until `LAND_WORKSPACE_ID` is set. Then, with no snapshot file, it shows the empty state to allowed users, and no card.
- No migration. Rollback: delete or move the snapshot file (empty state), set `ENABLED_APPS` without `land`, or revert the merge.

## Open questions
- Land's contract file may name columns differently; diff it against `tests/fixtures/land/schema-v1.json` when it lands.
- Danny's answers to the hosting draft's section 8 (licensing of the data copy, who may see it) still apply before real data is uploaded.
