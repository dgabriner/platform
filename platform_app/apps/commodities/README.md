# Commodities Tracker (`commodities`)

Watch the commodity prices that matter to Danny: grains, energy, metals and bakery inputs
(wheat, butter, natural gas). Workspace-scoped watchlist with a page, an API, admin views,
seed rows and tests. Price numbers come from linked core series (fake demo series in seed;
no network calls in tests).

## What is here

| Piece | Where |
|---|---|
| Home page (signed in, viewer and up) | `/commodities/`, nav entry "Commodities" |
| Bakery basket (Month 2) | `/commodities/basket`, nav "Bakery basket"; category filter of bakery-related watchlist rows (not a cost-share / weighted index); weekly ingredient trends and a SourFlour cost panel |
| Table | `cmd_commodities` plus `cmd_recipe_lines` (recipe weights, not basket weights) |
| Price change summary | Latest value, 1w/1m/1y change, min/max from the linked series; above/below alert flags |
| Detail page (P4.0 / P4.2) | `/commodities/<id>` (viewer and up): latest price, 5 year range, seasonality overlay, price history chart, 20 newest observations, alert rules and watchlists on its series |
| API | `/api/v1/commodities`, `/api/v1/commodities/<id>/detail`; token scopes `commodities:read`, `commodities:write` |
| Admin | `/admin/admin_commodities/` (menu "Commodities Tracker") |
| Seed | 20+ `Example ... (fake)` rows; bakery inputs linked to expanded fake series; seed adds any missing names |
| Migration | `0010_cmd_commodities`, `0019_app_ui_series`, `0020_p25_first_feat`, `0034_pf_cmd_pro` |

## First feature (P2.5)

For each watched commodity with a linked series, the home page shows a price change summary
(latest, 1 week / 1 month / 1 year percent change, min and max over history) and flags the row
when the latest value is at or above `alert_above` or at or below `alert_below`.

## Detail page (P4.0)

Each commodity name on the home page links to `/commodities/<id>`. The page and
`GET /api/v1/commodities/<id>/detail` (viewer, token scope `commodities:read`) show, for the
commodity's linked core series:

- the latest value with 1 week, 1 month and 1 year change, and the above or below alert flag;
- the 5 year range: low, high, average, number of points, and where the latest value sits
  (0 percent at the low, 100 percent at the high; blank when the series is flat);
- the price history chart (the shared `series_chart()` macro) and the seasonality overlay
  (month-of-year average vs the current year);
- the 20 newest observations, each with its change from the point before;
- the alert rules on that series in this workspace (the commodity's own thresholds first) and
  this workspace's watchlists that follow the series.

Everything is read from stored observations (`detail.py`); nothing calls a connector. Series
are global, but rules and watchlists come from `AlertRule.scoped()` and `Watchlist.scoped()`,
so another workspace's rules or lists on the same series never show. A commodity of another
workspace is 404, and with the app switched off the routes do not exist. Members also get an
Edit link; there is no new write path and no migration.

## Seasonality (P4.2)

The detail page and `/api/v1/commodities/<id>/detail` include a seasonality panel: for each
calendar month, the average of every stored observation in that month, overlaid with the
current calendar year's monthly averages. Values come from SQL `GROUP BY` month aggregates on
the linked series (no connector calls, no migration, no change under `platform_app/core/`).
The chart is drawn in the commodities template with the shared ECharts bundle already on the
page; the core `series_chart` macro is unchanged.

## Real sources and refresh schedules (C4)

`sources.py` maps the 22 seeded commodities to World Bank Pink Sheet series
(`series_source` / `series_key`, for example `pinksheet` / `COCOA`). `flask seed` creates
those series and a daily `series_schedules` row for each, **paused** (`enabled=False`), so a
seed never starts live downloads. Demo charts stay on the fake series.

Turn on live refresh for one series, or all of them:

```
flask data schedule pinksheet:COCOA --resume
flask data series --source pinksheet          # shows "(paused)" next to paused schedules
for s in $(flask data series --source pinksheet | awk '{print $2}'); do flask data schedule "$s" --resume; done
```

**Placeholder mappings.** Flour, butter, milk, eggs, diesel, lumber, yeast and salt have no Pink Sheet series, so the C4 catalog still points at a stand-in only to exercise refresh and alerts. They are listed in `PLACEHOLDER_PROXIES` in `sources.py` and the pages say so. Demo and starter data now also carry recorded BLS retail series for flour, butter, milk, eggs, sugar, coffee, and electricity. Those retail averages are not wholesale invoices. See `docs/commodities-sources.md`.

`flask data refresh pinksheet:COCOA` runs one refresh by hand. Live calls need
`CONNECTOR_ALLOW_NETWORK=true`. The default is false. Units and thresholds in the catalog
are on the Pink Sheet's own scale (cocoa $/kg, copper $/mt, iron ore $/dmtu).

**Thresholds are parked.** The catalog thresholds were set against the synthetic fixture.
Against the real October 2026 workbook, 16 of 21 mapped series sit above `alert_above`, so
with the levels as they are most managed rules would start out already crossed (and so
disarmed) and tell you nothing. Recalibrate the thresholds when live refresh is turned on.

## SourFlour costs

The bakery basket page is still a category filter, not a cost-share index. It also shows a
year percent beside week and month, a weekly trend chart for recipe ingredients (first point
rebased to 100), and a panel titled "What this means for SourFlour costs". Weights live in
`cmd_recipe_lines` and a member can edit them. Cost is weight times the stored price. A period
percent uses only lines that have both a current price and a prior price, and the panel says
how many lines were left out. Seed weights are Flour 10, Butter 4, Sugar 2, Eggs 2. Fixture
series are badged: "Fixture data is for test and demo only".

## Intelligence, suppliers, and procurement

`/commodities/` opens with a 30-second board: named watchlists, 1d/1w/1m/1q/1y changes from the latest observation, percentile, volatility, freshness, reliability, and a rebased comparison chart.

`/commodities/suppliers` stores suppliers and quotes. Landed cost is package price plus freight, then converted with the factors in `units.py`.

`/commodities/procurement` lists inflation, savings, investigation items, coverage, recipe sensitivity, and mill versus commercial flour. Each row shows the formula and assumptions.

Migration `0040_cmd_procurement` adds the new tables and lineage columns. Demo seed writes example suppliers and a mill profile. Live fetch stays off by default.

## Next steps

1. Record an EIA diesel fixture and wire `PET.EMD_EPD2D_PTE_NUS_DPG.W` when a key exists.
2. Recalibrate parked Pink Sheet thresholds when live refresh is turned on.
3. Yeast, salt, and cash lumber still need verified public series or supplier quotes only.
