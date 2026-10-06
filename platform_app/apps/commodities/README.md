# Commodities Tracker (`commodities`)

Watch the commodity prices that matter to Danny: grains, energy, metals and bakery inputs
(wheat, butter, natural gas). Workspace-scoped watchlist with a page, an API, admin views,
seed rows and tests. Price numbers come from linked core series (fake demo series in seed;
no network calls in tests).

## What is here

| Piece | Where |
|---|---|
| Home page (signed in, viewer and up) | `/commodities/`, nav entry "Commodities" |
| Table | `cmd_commodities` (name, category, unit, series_*, watching, alert_above, alert_below, notes) |
| Price change summary | Latest value, 1w/1m/1y change, min/max from the linked series; above/below alert flags |
| API | `/api/v1/commodities`; token scopes `commodities:read`, `commodities:write` |
| Admin | `/admin/admin_commodities/` (menu "Commodities Tracker") |
| Seed | four rows named `Example ... (fake)`; wheat and crude linked to fake series with alert thresholds |
| Migration | `0010_cmd_commodities`, `0019_app_ui_series`, `0020_p25_first_feat` |

## First feature (P2.5)

For each watched commodity with a linked series, the home page shows a price change summary
(latest, 1 week / 1 month / 1 year percent change, min and max over history) and flags the row
when the latest value is at or above `alert_above` or at or below `alert_below`.

## Next steps

1. Live connectors (FRED, EIA, USDA NASS, World Bank Pink Sheet) for real series.
2. Unit normalization and seasonality views.
3. Baskets (for example "bakery inputs") and core alert rules (Phase 3).
