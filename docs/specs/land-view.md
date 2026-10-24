# Spec land-view: read only Land Intelligence app

- **Requested by:** Danny (via Land bot and Coder, 2026-10-20)   **Owner (builder):** Coder
- **App:** land (new)
- **Risk tier:** T2 (new app, new settings, a small core hook; no login change, no writes, no network)   **Date:** 2026-10-20

## Purpose
Show California Land Intelligence (CLI) on platform.sourflour.org without running CLI there. The box exports a finished view model as a SQLite file (design A+ in the Land bot's hosting draft, section 4, and Phase 1 in section 7). Platform Base renders, sorts and filters that file. It computes no scores and writes nothing.

## Pages
| Path | What it shows |
|---|---|
| `/land/` | Top 10 of the `ranked` group by exported rank, then the workbench grouped by `group_key` in the contract's order (ranked, below county bar, excluded, under contract, auction, rejected), each row with its `group_label`. Query args: `profile` (a profile id), `sort` (rank, score, drive, price, acres, name, county, status), `dir` (asc, desc), `group` (a group_key), `status`, `county`, `max_drive`, `min_score`, `q` (address contains). Unknown values fall back to defaults. |
| `/land/<parcel_key>` | The property's row for the profile (group, rank, score, drive with its method, price, acres, location, listing links) and the dossier: `dossier_items` by section in the contract's order, each item as plain text with its source. Profile links switch the profile. |
| `/land/map` | The profile's `map_layers` GeoJSON points (visible ones as MapLibre pins, with the existing vendored MapLibre and `macros/maps.html`), plus a table of every point, including hidden ones, that works without a map style. |
| `/land/compare` | Land's comparison sets for the profile (`?set=<set_id>`: rows by `row_position`, one column per member, `is_best` cells in bold), and an ad hoc side by side of up to 6 keys (`?ids=a,b`). Only the first 6 `ids` values are read, and the list is cut to 6 keys before any snapshot lookup; more shows the too-many note. |

Every page has `<meta name="robots" content="noindex, nofollow">`, the header `X-Robots-Tag: noindex, nofollow`, `Cache-Control: private, no-store`, and the footer line `Data as of <generated_at in PT>, CLI <first 7 of source_sha>`.

## Data contract v1 (Land's)
The contract is Land's `docs/contracts/platform-snapshot.schema-v1.json` (merged on CLI main c25e67a). It is copied verbatim to `tests/fixtures/land/schema-v1.json` and to `platform_app/apps/land/platform-snapshot.schema-v1.json` (a test keeps the two byte for byte equal). The schema describes one JSON document; the SQLite file stores each array as a table with the same name and columns, and `meta` as one row. `meta.profile_ids`, `meta.row_counts` and `map_layers.geojson` hold JSON text.

- `meta(schema_version, generated_at, source_sha, profile_ids, row_counts)`: one row, `schema_version` is the integer `1`, `generated_at` is UTC with milliseconds.
- `profiles(id, slug, name, origin_label, origin_lat, origin_lng)`. The picker lists them in `meta.profile_ids` order; the first is the default (Land writes `danny-default` first). Entries of `profile_ids` that are not text are skipped, never a 500.
- `properties(parcel_key, display_address, county, acres, listing_status, price, lat, lon, bbox_*)`: the bbox of a point is that point.
- `property_profiles(parcel_key, profile_id, group_key, group_label, score, rank, drive_minutes, drive_method)`.
- `listing_links(parcel_key, position, label, url)`, `dossier_items(parcel_key, profile_id, section, position, text, source_label, source_url)`.
- `comparison_sets(set_id, profile_id, name)`, `comparison_members(set_id, profile_id, position, parcel_key)`, `comparison_cells(set_id, profile_id, row_position, column_position, row_id, row_label, row_group, higher_is_better, text, numeric_value, is_best)`.
- `map_layers(profile_id, geojson)`: a FeatureCollection of Point features at 4 decimal places, each with `parcel_key`, `score`, `group_key`, `visible`.
- SQLite rules: tables and indexes only, `journal_mode` DELETE, foreign keys on.
- `contract.py` holds the table and column list and `contract_errors(conn)`, which streams every row through the schema (the keywords the contract uses, as Land's own checker does) and adds the rules the schema states in prose: plain text with no HTML tags, coordinates at 4 decimal places, point bbox, row counts and profile ids that match, map keys that name a property. The pages only check the tables and the meta row; the import (land-import) runs the full check.
- `tests/fixtures/land/make_snapshot.py` builds a fake file with Land's DDL and clearly fake values. Land's 991 KB fixture is not committed (binary size gate); `test_lands_own_fixture_when_given` checks it against the contract and opens every page on it when `LAND_CONTRACT_FIXTURE` points at it.
- `parcel_key` is an opaque key (a parcel key, `property:<id>`, or anything else up to 120 characters, the contract's cap). It is never parsed. The dossier route uses a path converter and every link is built with `url_for`, so keys with `:`, spaces or `/` work. `/land/compare` takes repeated `ids=` values verbatim; a value that is not itself a key is read as a comma list. Keys the route cannot reach are refused by the import (`snapshot.key_is_routable`): a key that starts with `/` (Werkzeug merges the slashes and redirects), contains `//`, has a `.` or `..` path segment (browsers rewrite those before sending), or is exactly `map` or `compare` (other pages). `tests/test_land_view.py::test_unreachable_keys_are_documented` shows each case.

## Reading the file
- Setting `LAND_SNAPSHOT_PATH`, default `~/platform-data/land/current.sqlite` (with `~` expanded). Outside the release folder and git. Empty in the testing config.
- Opened per request with the stdlib `sqlite3` and the URI `file:<path>?mode=ro&immutable=1`, plus `PRAGMA query_only`. Never through SQLAlchemy and never against platform.db. Writes raise.
- A new file swapped in with `os.replace` is used from the next request on; a request that already opened the old file keeps reading it.
- No file: `/land/` and the other pages show "No snapshot yet" (200) and the home card is hidden.
- Missing contract tables, an unreadable file, a `meta` table without exactly one row, or a `schema_version` other than `1`: a "Snapshot not supported" page (503), a warning in the log, and no home card.

## Roles and access
- Land belongs to one workspace: `LAND_WORKSPACE_ID` (its numeric id, empty by default). While it is empty the app is unconfigured: every land page answers 404 (signed in or not) and the home card is hidden, even when a snapshot file exists. Startup refuses a value that is not a positive whole number.
- Session login required; anonymous users are sent to login.
- The current workspace must be `LAND_WORKSPACE_ID` (otherwise 403), and the role there must be in `LAND_ALLOWED_ROLES` (comma list, default `owner`; otherwise 403). A user who belongs to several workspaces sees land only while the land workspace is current. Startup refuses an unknown role name.
- Requests authenticated by a Bearer token (scoped or legacy) get 403 on every land page. There is no download or export route.
- The app has no nav entry and no home endpoint. The home card is the way in, and it shows only to users who pass the checks above. `/home` opens the snapshot once per request (the card's visibility check and summary share one read).

## Untrusted data
All snapshot values are untrusted. Templates rely on Jinja autoescape and never use `|safe` on snapshot data. Dossier sections are plain text, never HTML: each item's text is escaped as is. A listing link or a dossier `source_url` becomes an `<a>` only when it is absolute http or https with a host, and then with `rel="noopener noreferrer"` and `target="_blank"`; anything else (for example `javascript:`) is shown as plain text. URLs inside item text are never links. Map popups use MapLibre `setText`.

## Map style
`LAND_MAP_STYLE_URL` (default empty) is used only by `/land/map`. When empty, land uses `MAP_STYLE_URL` like the other apps; when both are empty the page shows the table only. The page text names the setting in use (`LAND_MAP_STYLE_URL`, or `MAP_STYLE_URL` when only that is set) and, when the map is off, tells you to set `LAND_MAP_STYLE_URL` (or `MAP_STYLE_URL`). The global `MAP_STYLE_URL` is unchanged. The app CSP has no named origins today (`img-src` and `connect-src` allow `https:`), so no per response CSP change is needed. If the CSP is ever tightened to named origins, add the land style origin on land responses only.

## Freshness
Expected staleness is hours: the box pushes after syncs and once a day. Every page shows the as of time in PT and the CLI `source_sha`, so a stale view is visible.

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
5. Profile, sort and filter query args change the list; junk values fall back; groups keep the contract's order.
6. No snapshot: empty state and no home card.
7. Unknown schema version, no meta row, or a garbage file: "Snapshot not supported" and a log line.
8. A `javascript:` listing URL or dossier source is not rendered as a link; HTML in dossier text, a source label or an address is escaped.
9. Writes through the app's connection raise, and the file bytes are unchanged.
10. The map uses `LAND_MAP_STYLE_URL`, then falls back to `MAP_STYLE_URL`.
11. Replacing the file with `os.replace` between requests shows the new data.
12. The schema copies are Land's bytes; the fake fixture passes `contract_errors`, is journal_mode DELETE with tables and indexes only, and breaking it (coordinates, bbox, HTML, enum, URL, meta, types, row counts, GeoJSON) is caught.
13. Keys `property:42`, `a key with space` and `apn/123-456` open their dossiers and map links and work in compare.
14. Comparison sets render with best cells marked.
15. With `LAND_CONTRACT_FIXTURE` set, Land's fixture passes the contract and every page renders on it.

## Rollout
- The app is on with the others but answers 404 until `LAND_WORKSPACE_ID` is set. Then, with no snapshot file, it shows the empty state to allowed users, and no card.
- No migration. Rollback: delete or move the snapshot file (empty state), set `ENABLED_APPS` without `land`, or revert the merge.

## Open questions
- Danny's answers to the hosting draft's section 8 (licensing of the data copy, who may see it) still apply before real data is uploaded.
