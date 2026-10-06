# Macro Portfolio Planner (`portfolio`)

Plan a stock portfolio against macro scenarios. Analysis only: no trade execution, not advice.
Workspace-scoped holdings and scenarios with a page, API, admin, seed and tests.

## What is here

| Piece | Where |
|---|---|
| Home page | `/portfolio/` |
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

## Next steps

Tiingo prices, FRED macro overlays, scenario stress on the allocation.
