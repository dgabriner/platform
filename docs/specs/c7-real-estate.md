# C7 Real Estate Watch

## Goal
Make Real Estate genuinely useful toward report section 8 row 7 (PostGIS layers, Sheet sync, map
and dossier pages, new-match alerts): watched listings and parcels, watch areas, a CSV import of
Danny's master tracker sheet, and inbox alerts on price drops, status changes and new matches in
a watch area. PostGIS is not on the box Postgres, so geometry is lat/lon columns with haversine
and a bounding-box prefilter in Python, with an opt-in PostGIS path behind a capability check.
Everything lives in `apps/realestate` plus one additive migration and the head test.

## Acceptance
1. `re_properties` gains `kind` (listing or parcel, default listing), `apn`, `listing_status`
   (active, pending, sold, off_market; separate from the shortlist `status`), `source`,
   `source_ref`, `source_updated_on`. New `re_watch_areas` (center, radius in miles, optional max
   price, min acres, max $/acre, enabled) and `re_changes` (one row per tracked change). Additive
   migration `0030_re_watch_changes` after `0029_pf_transactions`, single head
   (`tests/test_migration_0024.py`), up/down/up tested on SQLite (`tests/test_migration_0030.py`)
   and on a scratch Postgres database (proof log).
2. Geometry without PostGIS (`geo.py`): haversine miles (hand-checked: 1 degree of latitude is
   69.09 mi, SF to Sacramento is 75.0 mi), a bounding box that provably contains the circle
   (tested on 72 bearings), area matching with limits, and `properties_in_area` that prefilters in
   SQL and orders by distance. PostGIS runs only with `REALESTATE_POSTGIS=1` and the extension
   present; no test depends on it.
3. Tracker sheet import (`import_sheet.py`): page upload and `POST /api/v1/properties/import`
   (text/csv or multipart, `properties:write`). Header aliases, `$` and commas, "10 ac", status
   routed to shortlist or listing status, formula-safe text, line errors, duplicate keys
   rejected, unknown columns ignored and reported, empty cells keep stored values, caps of 256 KiB
   and 500 rows (HTTP 400), idempotent re-import matched by id, APN or name. Fixture-backed
   (`fixtures/c7_sheet/`, fake data, hand-checked README). No Google call, nothing fetched.
4. Change alerts end to end: mapper events record changes on every write path in the same
   transaction; price drops, shortlist and listing status changes, and new watch-area matches
   (a new listing inside, or a price cut under a limit) are alerts; the
   `realestate_change_alerts` job delivers one in-app notification per active workspace member,
   once per change (guarded claim). Tested from sheet import, page form and API through the job
   to the inbox page; price rises, leaving an area, disabled areas and re-imports do not alert.
5. Pages: watch areas card (counts, add, edit, delete), `?area=<id>` list filtered to matches
   nearest first with miles, recent changes, the import form, type and listing status on the
   list; detail page shows type, APN, listing status, $/acre, source and date, price history,
   changes and the watch areas it is in. Decimal-friendly number inputs on Real Estate forms.
6. API: `/api/v1/watch-areas` CRUD plus `/<id>/matches` and `GET /api/v1/properties/changes`,
   on the `properties:read` / `properties:write` scopes, workspace isolated.
7. `flask seed` adds one fake example watch area (150 miles around SF) without alerting.

## Out of scope
Live Google Sheets sync (either direction), SMS or any outside send, Real Estate bot service
account, PostGIS layers (parcels, water, hazard), drive-time isolines, dossier provenance per
field, scoring, plan pages, Zillow or MLS data of any kind (links are stored as given, never
fetched).

## Known Lows (parked)
- The CSV export columns are unchanged (the new fields are not exported yet): the export test
  pins the column list, so adding them is a test-change.
- Properties that existed before 0030 have no `created` change row, so their price history
  starts at their first tracked change.
- A new or edited watch area does not alert on properties that already match it (by design, no
  flood); only later transitions alert.
- Edits made in `/admin` record changes but do not queue the job; they are delivered on the next
  run (`flask jobs enqueue realestate_change_alerts`, or the next page, API or import write).
- `properties_in_area` reads at most 2,000 prefiltered rows (the shortlist pages already cap at 500).
- The PostGIS path uses geography (spheroid) for the prefilter and haversine (sphere) for the
  final check, so a point within about 0.3 percent of the edge can differ; untested on the box.
- Alerts fire for passed (off-shortlist) properties too.
- Matching by name (no id or APN column) creates a new row when the sheet renames a property.
- The recent changes card loads each property name with its own query (10 rows).
- The sheet column names are a best guess at a typical tracker; Danny's real header row should
  be checked against `HEADERS` in `import_sheet.py`.
