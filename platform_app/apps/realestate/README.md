# Real Estate Watch (`realestate`)

Watch and plan land and property: keep a shortlist of candidate properties and listings with
price, acreage and location, and move them through new, watching, visited and passed. This is the
Phase 2 starter shell: a workspace-scoped table with a page, an API, admin views, seed rows and
tests. Location is plain columns (no PostGIS yet) and nothing is fetched from outside.

## What is here

| Piece | Where |
|---|---|
| Home page (signed in, viewer and up) | `/realestate/`, nav entry "Real Estate" |
| Table | `re_properties` (name, status, address, county, state, price, acreage, latitude, longitude, listing_url, notes) |
| API | `/api/v1/properties` (list, create, get, update, delete); token scopes `properties:read`, `properties:write` |
| Admin | `/admin/admin_properties/` (menu "Real Estate Watch") |
| Seed | three `Example ... (fake)` properties at invented addresses |
| Migration | `0013_re_properties` |

`status` is one of `new` (default), `watching`, `visited`, `passed`. The API checks latitude
(-90 to 90), longitude (-180 to 180), non-negative price and acreage, and that `listing_url` is a URL.
The page shows price per acre.

## Next steps

1. Phase 2 data connectors: the existing Real Estate bot as a service account
   (`flask service-accounts create realestate-bot --role member`, token scopes
   `properties:read,properties:write`) and a two-way Google Sheet sync; USDA NASS Quick Stats for
   county land values and cash rents. Optional RentCast or Regrid with hard budget caps.
2. Price history as a series (shared `series` and `observations` tables) and price-cut alerts.
3. PostGIS: `re_parcels` with geometry, APN and county, plus the California overlay layers from
   the Land Intelligence minimal set (parcels, groundwater, water districts, wells, fire hazard,
   FEMA flood, farmland, soils); map page with a drive time ring; property dossier with a source
   and date on every field.
4. Do not store Zillow or MLS data (license terms forbid it without approval).
