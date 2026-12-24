# Spec: suppliers, landed cost, and procurement workbench

- **Requested by:** Danny
- **Owner (builder):** cloud agent
- **App:** commodities
- **Risk tier:** T2
- **Date:** 2026-12-23

## Outcome

A member can store supplier quotes, see landed cost per pound, compare that cost with the linked benchmark, and open a procurement workbench that lists inflation, savings, coverage, mill versus flour economics, and recipe sensitivity, each with its formula.

## Scope

- In: additive `cmd_` tables, workspace isolation, HTMX pages, demo seed of a complete quote-to-workbench path, unit tests with hand-worked samples.
- Out: purchase orders, payments, live supplier APIs, forecasting models.

## Acceptance

1. A quote of 50 lb flour at $22 plus $4 freight lands at $0.52/lb. The page shows that formula.
2. Comparing that landed cost with a $0.60/lb benchmark reports an 13.33 percent saving, and names both sources.
3. Another workspace's suppliers and quotes return 404 or stay hidden.
4. The mill calculator uses extraction rate, throughput, equipment, electricity, labor, maintenance, and transport, and prints each term.
5. Workbench rows include assumptions, source data, and the calculation. Demo seed creates suppliers, quotes, consumption, a mill profile, and a named watchlist.
6. Migration `0040_cmd_procurement` upgrades and downgrades on SQLite. `flask db check` is clean.

## Migration

Additive only. Revises `0039_brk_brokerage`.
