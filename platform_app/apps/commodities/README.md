# Commodities Tracker (`commodities`)

Watch the commodity prices that matter to Danny: grains, energy, metals and bakery inputs
(wheat, butter, natural gas). This is the Phase 2 starter shell: a workspace-scoped watchlist with
a page, an API, admin views, seed rows and tests. No outside data is fetched yet.

## What is here

| Piece | Where |
|---|---|
| Home page (signed in, viewer and up) | `/commodities/`, nav entry "Commodities" |
| Table | `cmd_commodities` (name, category, unit, series_source, series_key, watching, notes) |
| API | `/api/v1/commodities` (list, create, get, update, delete); token scopes `commodities:read`, `commodities:write` |
| Admin | `/admin/admin_commodities/` (menu "Commodities Tracker") |
| Seed | four rows named `Example ... (fake)` in the default workspace |
| Migration | `0010_cmd_commodities` |

`series_source` and `series_key` are placeholders for the series a commodity will follow (for
example a FRED or EIA series id). The seed uses fake keys such as `FAKE-WHEAT` on purpose.

## Next steps

1. Phase 2 data connectors: FRED (oil, metals and many other series), EIA API v2 (crude, gasoline,
   diesel, natural gas), USDA NASS Quick Stats (prices received for grains and livestock), and the
   World Bank Pink Sheet for long monthly history. Store prices in the shared `series` and
   `observations` tables with provenance, and link each commodity to its series.
2. Unit normalization (bushel, barrel, MMBtu, lb) and a commodity detail page with a chart
   (5 year range, seasonality).
3. Baskets (for example "bakery inputs") with a basket index.
4. Alerts on price moves once the core alert rules exist (Phase 3).
