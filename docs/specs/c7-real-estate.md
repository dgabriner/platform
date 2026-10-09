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
8. Bot candidates: a scoped service token (`properties:write`, member ceiling) posts a candidate
   through `POST /api/v1/properties` (or the import endpoint); a candidate inside a watch area
   becomes an inbox alert in the next job run.
9. SMS stub: every delivered new-match (`area_match`) alert is also rendered as one SMS segment
   (160 characters at most) by `sms.py` in the same job run and kept in the job result with
   `delivered: false`. No Twilio call, no outside send.
10. Dossier: the detail page and `/api/v1/properties/<id>/detail` (`provenance`) show every
    property field with its source (tracker sheet, API, app page, admin, derived) and as-of date
    (the latest tracked change for price and both statuses, the sheet's Updated date for sheet
    rows, the last edit for app rows). Unset fields say "not set" with no source.
11. No Zillow or MLS data: fixtures are fake (example.com links only, checked by a test); the
    import has no alias for MLS numbers, Zestimates, descriptions, photos, days on market or
    broker remarks, so those columns are dropped and never stored (tested); links are never
    fetched.

## Report acceptance mapping (section 8 row 7, BOARD C7 row)
| Report item | Status in C7 |
|---|---|
| Bot posts candidates | Covered offline: scoped service token posts through the existing API; alerts follow (item 8). The Real Estate bot itself is not wired to it yet (needs its token issued and its own change). |
| The Sheet stays in sync | Partial: one way, CSV export of the Sheet into the app (item 3); the app's CSV export goes back by hand. Live two-way Google Sheets sync is a gap (service account and Google credentials, T3). |
| Parcel dossier shows every Phase 1 field with source and date | Partial: every field the app holds (APN, situs address, county, acreage, coordinates, price, statuses, link) shows source and as-of date (item 10). The Land Intelligence Phase 1 layers (parcel geometry, groundwater basin and GSA, water district, wells, fire hazard and history, FEMA flood, farmland class, soils) are a gap: they need the GIS layers and PostGIS of a later phase. The page says so. |
| New-match alert reaches SMS within one refresh cycle | Covered to the stub: the same job run that writes the inbox renders the SMS (item 9). A real SMS send is a gap (outbound, T3: Twilio account, verified number, Danny's go-ahead). |
| No Zillow or MLS data stored | Covered (item 11). Decision for Danny below on links. |

## Out of scope
Live Google Sheets sync (either direction), SMS or any outside send, Real Estate bot service
account, PostGIS layers (parcels, water, hazard), drive-time isolines, dossier provenance per
field, scoring, plan pages, Zillow or MLS data of any kind (links are stored as given, never
fetched).

## Gaps against the report (not built here)
- Live two-way Google Sheet sync (T3: Google service account and credentials).
- Real SMS delivery (T3: Twilio, verified number, outbound send). Only the stub exists.
- Land Intelligence Phase 1 GIS layers and parcel geometry (needs PostGIS on the target database
  and layer loaders); the dossier lists them as not loaded.
- The Real Estate bot posting for real (needs a service token issued to it and its own change).

## Decisions for Danny
- Listing links: the import keeps a row's URL as given (it may point at Zillow or Redfin) but
  never fetches or copies anything from it. Say if links to those sites should be dropped too.
- Listing status (active, pending, sold, off market) comes from your own sheet or the bot, not
  from an MLS feed. Say if you would rather not keep it.
- Check the sheet's real header row against `HEADERS` in `import_sheet.py` (the aliases are a
  guess at a typical tracker).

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
- The SMS stub renders one text per new match (no phone numbers, no per-user opt-in, no quiet
  hours); price drops and status changes are inbox only.
- Dossier as-of dates for non-price fields are row level (the sheet's Updated date or the last
  edit), not per field.
- Closed in `c7-lows`: the admin bulk delete sweep now has real rows for `admin_re_watch_areas` and
  `admin_re_changes`; `/admin` watch area create and edit run `check_area` (radius above 0 and at
  most 500 miles, refused with a flash) and show the number fields; a test asserts no
  OwnerModelView sets `fast_mass_delete`.
- Closed: Flask-Admin 2.2 had no form converter for SQLAlchemy 2.1 Float (Float no longer
  subclasses Numeric), so Float columns were left off every `/admin` create and edit form except
  watch areas, which carried a per-view FloatField override. Core `OwnerModelView` now supplies a
  number field for Float, Double and REAL. A blank optional field saves None, and 0 stays 0. The
  watch area override is removed. `check_area` still runs on that view.
