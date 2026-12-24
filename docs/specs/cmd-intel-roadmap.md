# Commodities intelligence roadmap

- **Requested by:** Danny
- **Owner (builder):** cloud agent
- **App:** commodities
- **Risk tier:** T2
- **Date:** 2026-12-23

## Outcome

Open Commodities and, within 30 seconds, see which watched prices moved, whether those prices are authentic, example, or a labeled proxy, and which supplier quotes beat the stored benchmark after freight.

## Why now

The tracker already stores a workspace watchlist, 1 week / 1 month / 1 year changes, a detail page with seasonality, weekly movers, and a SourFlour recipe cost. Eight catalog rows still point at unrelated Pink Sheet stand-ins. There is no supplier book, no unit conversion, and no landed-cost comparison. Those gaps make the morning read unsafe for purchasing.

## What already exists (do not rebuild)

- Watchlist CRUD, CSV export, managed above/below alerts, weekly movers.
- Detail: latest, 1w/1m/1y, 5 year range, seasonality overlay, recent observations.
- Bakery basket as a category filter, plus SourFlour recipe cost from `cmd_recipe_lines`.
- Pink Sheet catalog with paused schedules. Live fetch stays off unless `CONNECTOR_ALLOW_NETWORK=true`.
- Placeholder labels on the detail page for flour, butter, milk, eggs, diesel, lumber, yeast, and salt.

## Prioritized work

1. **Data accuracy and lineage (this change).** Label price basis, frequency, currency, source, freshness, and reliability. Keep proxy mappings visible. Add recorded BLS retail series for flour, butter, milk, eggs, sugar, coffee, and electricity. Do not treat retail, wholesale, futures, farm, example, or proxy prices as the same number.
2. **Unit normalization (this change).** Convert only with documented factors. Refuse a conversion that needs a hidden density or egg-weight assumption.
3. **Supplier quotes and landed cost (this change).** Supplier book, package size, freight, cost per pound or kilogram, comparison with the linked benchmark.
4. **Morning dashboard (this change).** Watchlists, 1d/1w/1m/1q/1y changes from the latest observation, percentile, volatility, movers, unusual moves, rebased comparison chart, freshness.
5. **Procurement workbench and milling (this change).** Cost-share index, monthly use, coverage, bulk savings, mill versus commercial flour, recipe sensitivity. Every suggestion shows assumptions, source, and formula.
6. **Later, after live keys and longer history.** Replace remaining gaps (yeast, salt, lumber cash prices, wholesale diesel) with EIA, USDA, or PPI series once fixtures exist. Recalibrate parked Pink Sheet thresholds. Forecasting stays out until the price book is honest.

## Out of scope for this change

Live network on by default, paid data, outbound sends, core connector rewrites, cross-app imports, dropping columns, treating BLS retail averages as bakery wholesale quotes.

## Task contracts

See:

- `docs/specs/cmd-data-accuracy.md`
- `docs/specs/cmd-suppliers-procurement.md`
