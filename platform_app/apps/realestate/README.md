# Real Estate Watch (`realestate`)

Watch and plan land and property. Workspace-scoped listings and parcels with price, acreage,
price per acre, county, status and notes; watch areas; a CSV import of the master tracker sheet;
and inbox alerts on price drops, status changes and new matches in a watch area (C7). Location is
plain latitude/longitude columns; distances are haversine in Python, PostGIS is optional.

## What is here

| Piece | Where |
|---|---|
| Home page | `/realestate/` |
| Detail page (P4.4) | `/realestate/<id>` and `/api/v1/properties/<id>/detail`: fields, deal calculator, map pin, shortlist status, notes |
| Table | `re_properties` plus deal fields (`down_payment_pct`, `loan_rate_pct`, `loan_term_years`) |
| Deal calculator | Price per acre, estimated monthly payment, comparison to shortlist median $/acre, sorted by best value |
| API | `/api/v1/properties` |
| Watch areas (C7) | `re_watch_areas`, card on the home page, `/realestate/?area=<id>`, `/api/v1/watch-areas` |
| Change log (C7) | `re_changes`, recent changes card, detail page history, `/api/v1/properties/changes` |
| Sheet import (C7) | `/realestate/import` (page), `POST /api/v1/properties/import`, `import_sheet.py` |
| Listings CSV | `POST /realestate/listings/import`. Columns: name, price, acres, drive time, notes, status |
| Shortlist filters | `/realestate/?status=&sort=&min_price=&max_price=&min_acres=&max_acres=&max_drive=` |
| Alerts job (C7) | `realestate_change_alerts` (`jobs.py`, `changes.py`) |
| Seed | three fake parcels with deal terms; one marked passed; one fake watch area (150 mi around SF) |
| Migration | `0013_re_properties`, `0020_p25_first_feat`, `0030_re_watch_changes` |

## Saved listings

Each property can store drive time in minutes (`drive_minutes`). The shortlist filters by
status (watching, visited, passed, new), price, acres, and max drive time, and sorts by name,
price, acres, or drive time. The acreage hunt link applies 5 to 20 acres, $200,000 to $350,000,
and at most 240 minutes, cheapest first. The listings CSV upserts by name in the workspace.
The tracker sheet import is unchanged.

## First feature (P2.5)

Per-property deal calculator: price per acre, estimated monthly payment from down payment %,
rate and term (defaults 20% / 6.5% / 30y when unset), and percent vs the shortlist median
price per acre. Active shortlist rows (not `passed`) sort by lowest $/acre first.

## Property detail (P4.4)

Each property name on the home page links to `/realestate/<id>`. The page and
`GET /api/v1/properties/<id>/detail` (viewer, token scope `properties:read`) show:

- property fields (address, county, state, price, acreage, coordinates, listing URL);
- deal calculator metrics (price per acre, vs shortlist median, down/rate/term, estimated
  monthly payment) using the same defaults as the home page;
- shortlist status (`passed` is off the shortlist; others are on it);
- a MapLibre pin when latitude and longitude are set (same `property_map` macro and
  localhost-safe empty style as the list page);
- notes from the property row.

Another workspace's property is 404. With the app switched off both routes are 404. No
migration and no change under `platform_app/core/`.

## Listings, parcels and watch areas (C7)

Each property has a `kind` (listing or parcel), an optional `apn`, the shortlist `status`
(new, watching, visited, passed: Danny's pipeline) and a separate `listing_status` (active,
pending, sold, off_market: the market). A watch area is a circle (center latitude/longitude and
radius in miles) with optional limits: max price, min acres, max $/acre. A property matches when
it has coordinates inside the circle and meets every limit that is set.

Geometry (`geo.py`): great-circle miles by haversine (radius 3,958.7613 mi). Area queries first
keep rows inside a bounding box in SQL (it always contains the whole circle; near a pole or the
antimeridian it spans all longitudes), then keep rows whose haversine distance is within the
radius, nearest first. Works the same on SQLite and plain Postgres. PostGIS is opt-in: set
`REALESTATE_POSTGIS=1` and, when the database has the postgis extension, the prefilter becomes
`ST_DWithin` on geography. Nothing requires it and no test uses it.

## Tracker sheet import (C7)

In Google Sheets: File, Download, Comma-separated values. Upload on the Real Estate page
(members) or `POST /api/v1/properties/import` with the CSV as the body (`text/csv`) or a
multipart `file` (token scope `properties:write`). Rules are in `import_sheet.py`:

- headers match without regard to case or punctuation (Name/Property, ID, Type, APN, County,
  State, Price/Asking Price, Acres, Stage, Status, Listing Status, Lat, Lon, URL/Link, Notes,
  Updated); unknown columns are ignored and listed back, nothing from them is stored;
- `$450,000`, `20 ac`, `9/15/2026` parse; `Status` goes to the shortlist or the listing status
  by its value (watching, passed, pending, sold, off market...);
- a bad cell rejects that row with a line error; empty cells keep the stored value;
- re-import updates in place, matched by the ID column, else APN and county, else name; a manual
  row with the same name is adopted once; rows missing from the file are left alone;
- caps 256 KiB and 500 rows (HTTP 400). No Google API, no network, links are never fetched.

## Change alerts (C7)

Mapper events on `Property` record a `re_changes` row for every tracked change, on every write
path (page, API, import, `/admin`, seed), in the same transaction: `created`, `price_drop`,
`price_rise`, `status`, `listing_status`, `area_match`. Price drops, both status changes and new
watch-area matches are alerts. A new listing inside an enabled area, or a price cut that brings
a property under an area's limit, is an `area_match`; leaving an area, a price rise and a new
area over existing properties are not alerts.

The page, API and import paths queue the `realestate_change_alerts` job after their commit
(`flask worker` or the in-process scheduler runs it). The job adds one inbox notification per
active workspace member (kind `realestate`, link to the property) and marks the change
`notified_at` with a guarded update, so each change is delivered once even with two workers. In
app only: nothing is texted or emailed. `/admin` edits are delivered on the next run
(`flask jobs enqueue realestate_change_alerts`).

New watch-area matches also go to an SMS-shaped stub (`sms.py`): one 160-character text per
match, rendered in the same job run and kept in the job result with `delivered: false`. Nothing
is sent; a real channel (Twilio, tier 3) would replace `send_sms_stub` only.

The detail page's Dossier card (and `provenance` in `/api/v1/properties/<id>/detail`) shows
every field with its source and as-of date. No Zillow or MLS data is stored: the import drops
MLS numbers, Zestimates, descriptions, photos, days on market and broker remarks, and links are
never fetched.

Fixture walk-through with hand-checked distances and expected alerts:
`fixtures/c7_sheet/README.md`. Spec and Lows: `docs/specs/c7-real-estate.md`.

## Acquisition workbench

Daily desk on top of the shortlist. Spec: `docs/specs/re-acquisition-workbench.md`.
Formulas: `docs/realestate-underwriting.md`. GIS sources (not loaded yet): `docs/realestate-gis-sources.md`.

- Pipeline stages (`discovered` through `closed`, plus legacy `new`/`watching`/`visited`/`passed`)
  stay separate from listing status (`active`, `pending`, `sold`, `off_market`).
- Fast add stores a listing URL and never fetches it.
- Dossier facts record verified facts, owner statements, estimates, assumptions or unknown.
  Missing fields become due diligence questions.
- Compare up to 6 properties. Straight-line miles from San Francisco are labeled separately
  from approximate or verified travel time.
- Underwriting scenarios: cash, conventional, seller financing, agricultural loan, with
  cash-on-cash, DSCR, break-even occupancy, sensitivity and a maximum-offer worksheet.
- Saved searches, favorites, tags, contacts, follow-up dates and activity notes.
- Synthetic examples: rural home, vacant acreage, agricultural parcel, urban commercial.
- Research summary page for print. No communications are sent and no offers are submitted.

Land Intelligence stays a separate read-only snapshot. This app does not import it.

## Next steps

Google Sheet sync both ways (needs a service account, T3), SMS for new matches (outbound, T3),
the Real Estate bot's service token, PostGIS layers from the Land Intelligence minimal set,
drive-time rings, per-field provenance on the dossier, authorized GIS adapters.
