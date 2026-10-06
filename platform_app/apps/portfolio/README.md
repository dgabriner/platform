# Macro Portfolio Planner (`portfolio`)

Plan a stock portfolio against macro scenarios: what is held, how it is allocated, and what a
change in rates or inflation would mean. This is the Phase 2 starter shell: workspace-scoped
holdings and scenarios with a page, an API, admin views, seed rows and tests. No prices or macro
data are fetched yet. Everything here is analysis, not advice, and there is no trade execution.

## What is here

| Piece | Where |
|---|---|
| Home page (signed in, viewer and up) | `/portfolio/`, nav entry "Portfolio" |
| Tables | `pf_holdings` (symbol, name, account, quantity, cost_basis, notes), `pf_scenarios` (name, horizon_months, rate_change_pct, inflation_pct, notes) |
| API | `/api/v1/holdings` (scopes `holdings:read`, `holdings:write`), `/api/v1/scenarios` (scopes `scenarios:read`, `scenarios:write`) |
| Admin | `/admin/admin_holdings/`, `/admin/admin_scenarios/` (menu "Macro Portfolio Planner") |
| Seed | three holdings with made-up tickers (`FAKE-A`, `FAKE-B`, `FAKE-C`) and two `Example: ... (fake)` scenarios |
| Migrations | `0011_pf_holdings`, `0012_pf_scenarios` |

## Next steps

1. Phase 2 data connectors: FRED (rates, CPI, unemployment, yield curve, spreads) and Tiingo for
   daily equity and ETF prices (free tier: 50 requests per hour, 1,000 per day, 500 symbols per
   month). Prices and macro series go into the shared `series` and `observations` tables.
2. Instruments, accounts and transactions (CSV import of broker statements), then cost basis,
   lots and returns.
3. Allocation targets and rebalancing suggestions; a scenario engine that applies a scenario's
   assumptions to the holdings; a macro dashboard.
4. Mind data licenses: free plans are mostly personal or non-commercial.
