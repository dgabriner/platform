# Macro Portfolio Planner (`portfolio`)

Plan a stock portfolio against macro scenarios. Analysis only: no trade execution, not advice.
Workspace-scoped holdings and scenarios with a page, API, admin, seed and tests.

## What is here

| Piece | Where |
|---|---|
| Home page | `/portfolio/` |
| CSV import (Month 2) | POST `/portfolio/holdings/import` (member+); UTF-8 CSV matching export columns |
| Scenario stress (Month 2) | `/portfolio/scenarios/<id>` offline what-if on seeded allocation |
| Detail page (P4.3) | `/portfolio/holdings/<id>` and `/api/v1/portfolio/holdings/<id>/detail`: fields, allocation share, cost-basis badge, series chart, workspace scenarios |
| Tables | `pf_holdings` (symbol, qty, cost, series_id, target_weight), `pf_scenarios` |
| Allocation | Current value from linked series latest price times quantity, weights, ECharts pie, target weight and buy/sell suggestions |
| API | `/api/v1/holdings`, `/api/v1/scenarios` |
| Seed | three fake holdings with target weights 60/30/10 linked to fake series; two scenarios |
| Migration | `0011`/`0012`, `0019_app_ui_series`, `0020_p25_first_feat` |

## First feature (P2.5)

Allocation view: current market value per holding, portfolio weights, a pie chart, and
rebalance suggestions (buy or sell dollar amounts) against each holding's `target_weight`.

P2.7 follow-ups:
- `target_weight` is a percent from 0 to 100, checked in the model, the forms and the API (422).
- Targets need not add up to 100. The page warns when they do not, and the suggestions
  normalize them (scale to 100%) across holdings that have a target and a value, so buys and
  sells net to zero to the cent. Holdings without a target are left as they are.
- The page says so in its warning, the "Normalized %" header and the rebalance note:
  targets are normalized only across holdings that have a target (P2.7 job scale review).
- A holding with no linked series (or a series with no data yet) is priced at its cost basis.
  Those rows carry a "cost basis, no price series" badge and the page shows the share of total
  value that is cost based.

## Holding detail (P4.3)

Each holding symbol on the home page links to `/portfolio/holdings/<id>`. The page and
`GET /api/v1/portfolio/holdings/<id>/detail` (viewer, token scope `holdings:read`) show:

- holding fields (symbol, name, account, quantity, cost basis, target weight, notes);
- allocation share of the current portfolio (price, value, weight, target, normalized target,
  rebalance suggestion), with the same cost-basis badge as the home page when priced from cost;
- the linked series price chart when `series_id` is set (shared `series_chart` macro, stored
  observations only);
- this workspace's macro scenarios. Scenarios are portfolio-wide (`pf_scenarios` has no holding
  foreign key), so the list is the workspace what-ifs that apply to the book.

Another workspace's holding is 404; its scenarios stay hidden. With the app switched off both
routes are 404. No migration and no change under `platform_app/core/`.

## CSV import and scenario stress (Month 2)

The portfolio home has a Quick links card to Import holdings from CSV (`#import-holdings`) and Scenario stress (`#scenarios`). Holding detail pages also link each workspace scenario to its stress view.

Members can import holdings from a UTF-8 CSV using the same column names as export (`symbol` and `quantity` required). A sample fixture lives under `platform_app/apps/portfolio/fixtures/holdings_sample.csv`. POST `/portfolio/holdings/import`.

Caps (hard reject with flash and HTTP 400): max upload **256 KiB** (`MAX_UPLOAD_BYTES`) and max **500** data rows (`MAX_IMPORT_ROWS`). Both are shown on the import form.

Re-import is idempotent: holdings are matched by exact **symbol** within the current workspace. New symbols are inserted; existing symbols are updated in place (quantity, name, account, cost basis, target weight, notes, series_id). Within one file, the last row for a symbol wins. Account is not part of the match key.

Each scenario name (and Run stress) on the home page links to `/portfolio/scenarios/<id>`, which shows a heuristic stressed allocation on the current workspace holdings (bond-like names use `rate_change_pct`; others use `inflation_pct`). Offline only; not advice.

## Next steps

Tiingo prices, FRED macro overlays, richer scenario models.
