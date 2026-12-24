# Macro Portfolio Planner (`portfolio`)

Analysis-only research terminal: holdings, cash, FX, returns, macro research, and scenario risk.
No trade execution, not advice. Workspace-scoped books with pages, API, admin, seed and tests.

## Research terminal (0041)

Four workflows: Overview (`/portfolio/`), Holdings (`/portfolio/holdings`), Research
(`/portfolio/research`), Risk Lab (`/portfolio/risk`). Snapshot quantity stays on the holding.
Ledger quantity is replayed from transactions. Cash lives in `pf_cash_movements`. FX rates are
USD per unit. Risk formulas and the hand-checked NAV path are in `fixtures/risk_sample/README.md`.
Import preview accepts native, brokerage, and crypto CSV headers and does not write until confirm.
Thesis labels stay text keys; this app does not import World Data.

## What is here

| Piece | Where |
|---|---|
| Home page | `/portfolio/` |
| CSV import (Month 2) | POST `/portfolio/holdings/import` (member+); UTF-8 CSV matching export columns |
| Scenario stress (Month 2) | `/portfolio/scenarios/<id>` offline what-if on seeded allocation |
| Detail page (P4.3) | `/portfolio/holdings/<id>` and `/api/v1/portfolio/holdings/<id>/detail`: fields, allocation share, cost-basis badge, series chart, workspace scenarios |
| Tables | `pf_holdings` (symbol, qty, cost, series_id, target_weight), `pf_scenarios`, `pf_transactions` (C5) |
| Transactions (C5) | `#transactions` on the home page, POST `/portfolio/transactions/import`, `/api/v1/portfolio/transactions` |
| Returns (C5) | `#returns` on the home page and `GET /api/v1/portfolio/returns?as_of=YYYY-MM-DD` |
| Allocation | Current value from linked series latest price times quantity, weights, ECharts pie, target weight and buy/sell suggestions |
| API | `/api/v1/holdings`, `/api/v1/scenarios` |
| Seed | three fake holdings (equity, bond/rates, equity/oil) with target weights 60/30/10 linked to fake series; nine fake transactions over the last year (C5) so `make demo` shows returns; two scenarios; oil +30 and rates +1 shocks on the sticky inflation scenario only |
| Migration | `0011`/`0012`, `0019_app_ui_series`, `0020_p25_first_feat`, `0029_pf_transactions` (C5), `0034_pf_cmd_pro` |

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

Re-import is idempotent: holdings are matched by **symbol and account** within the current workspace (both case-insensitive; a blank account matches only a holding with no account). A different account inserts another holding for that symbol. A blank account cell does not guess when that symbol is already held in a named account. Existing rows are updated in place (quantity, name, account, cost basis, target weight, notes, series_id). Within one file, the last row for a symbol and account wins. Name, account and notes that look like a spreadsheet formula are stored with a leading single quote; a formula-like symbol is rejected.

Each scenario name (and Run stress) on the home page links to `/portfolio/scenarios/<id>`, which shows a heuristic stressed allocation on the current workspace holdings (bond-like names use `rate_change_pct`; others use `inflation_pct`). Offline only; not advice.

## Transactions (C5)

`pf_transactions`: one row per buy, sell, dividend or fee, linked to a holding of the same
workspace (deleting the holding deletes its rows). Buy and sell rows need `quantity` and
`price`; dividend and fee rows need `amount`. The page form, the API and the CSV import share
one check (`models/transaction.py: check_transaction`).

API `/api/v1/portfolio/transactions`: list and get (viewer, token scope `transactions:read`),
create (member, `transactions:write`), delete (admin, `transactions:write`). A `holding_id` from
another workspace is 422 without saying whether it exists.

CSV import (member): columns `date` (YYYY-MM-DD), `symbol`, `kind`, then `quantity` and `price`
or `amount`, and optional `notes` and `account`. Same caps as the holdings import (256 KiB, 500
rows, HTTP 400). Formula safety: numbers and dates must parse, symbols must match
`[A-Za-z0-9][A-Za-z0-9.-]{0,39}`, and notes a spreadsheet would read as a formula get a leading
single quote. Re-import skips rows already stored (same holding, date, kind, quantity, price,
amount), so it is safe to upload a growing broker export again.

Matching to holdings: symbols are upper-cased everywhere they are typed (both CSV imports and the
holding form), and the imports match without regard to case, so `aapl` updates `AAPL`. A row with
an `account` goes to the holding in that account (or to the only holding of the symbol when it has
no account), otherwise a new holding is started. A row without an account goes to the only holding
of its symbol; if the symbol is held in two or more accounts the row is rejected with a line error
asking for the account column. A symbol without a holding creates one with quantity = net shares
of its accepted rows; existing holdings are not changed (the returns table flags a quantity that
differs from the transactions).

No negative shares (`ledger.py`): each holding's stored and new trades are replayed in date order,
buys first within a day (then dividends and fees, then sells). A new sell that would take the
holding below zero shares at any point, including a later stored sell, is rejected: a line error
in the import, 422 in the API, a flash message on the form. A holding is never created at zero or
fewer shares. Rows stored before this check that already go negative are flagged in returns
(`negative_shares`, a red warning on the page) rather than hidden.

C5b: the check compares the position on every date (end of day, buys first), not just the
overall low, so a negative stretch earlier in the history cannot hide a sell that goes negative
later. Deleting a buy goes through the same check on the page (flash), in the API (409) and in
admin (flash; admin is list and delete only): it is refused when the holding would fall below
min(0, its current position) on any date, so a clean holding never goes negative and legacy
negative data never gets worse. Sells, dividends and fees always delete.

## Returns (C5)

`returns.py` computes, per holding and for the whole portfolio, from the first transaction to
`as_of` (default today):

* **Price on a date**: the last stored observation of the linked series on or before that date.
  Without one, the last buy or sell price on or before it ("trade price" badge); without that,
  the cost basis. Prices after `as_of` are ignored. `load_price_book` reads each series from its
  first trade through `as_of`, and keeps the latest close before that trade so this rule does not
  change. No network.
* **Gain** = market value at `as_of` + sale proceeds + dividends - total bought - fees.
* **Simple return** = gain / total bought.
* **Time-weighted return (TWR)** = product of sub-period factors - 1. Each transaction date `d`
  closes a sub-period with factor (value before `d`'s trades + dividends - fees on `d`) / (value
  right after the previous transaction date's trades); the last factor is value at `as_of` / value
  after the last transaction date. A stretch with no shares is skipped. Buys and sells do not move
  TWR; it measures the holdings, not the timing of deposits.
* **Money-weighted return (MWR)**, Modified Dietz: gain / sum(w_i x CF_i), where CF_i is +cost of
  a buy or -proceeds of a sale on date t_i, and w_i = (as_of - t_i) / (as_of - start) in days
  (start = first transaction). Dividends and fees count as gain. Not annualized.

Trades are valued at the stored close for TWR (the trade price only sets the cash flow), so give
trades the close of their day when you want TWR and the cash numbers to agree exactly.

**Acceptance (C5):** `fixtures/c5_sample/` has a sample portfolio (3 made-up tickers, 9
transactions over 2025), its prices, and `expected_returns.csv` worked out by hand (arithmetic in
`fixtures/c5_sample/README.md`). `tests/test_c5_returns_acceptance.py` imports the CSV, stores the
prices, and asserts every return matches to 2 decimals of a percent and every dollar amount to
the cent. To load your own portfolio: import holdings (optional), import a transactions CSV, and
link each holding to a price series (Tiingo when `TIINGO_API_KEY` is set).

## Macro dashboard and Tiingo quota (C5)

The top of the portfolio home (`#dashboard`) shows current value with the largest weights, the
portfolio TWR, MWR and gain, the Tiingo free-tier quota, and a few macro series that are already
stored (`dashboard.py: MACRO_SERIES`: BLS CPI-U, FRED CPI and core PCE, unemployment,
2-year and 10-year Treasury yields, the computed 10y minus 2y spread, Fed funds, real GDP
growth, industrial production, the broad dollar index, WTI, Brent, Henry Hub, and the fake
demo crude series). Stored observations only, never the network. A series row with no
observations yet is shown as waiting on a live fetch (the spread waits on its source series).
A series that is not stored yet is left out. World Data seed registers the FRED definitions
without copying example fixture values.

Tiingo quota guard (`quota.py`): the free Starter plan allows 1,000 requests a day, 50 an hour
and 500 unique symbols a month. The watchlist is every `tiingo` series in the store (global). A
daily refresh costs 1 request per symbol, so the scheduled load is the sum over enabled
schedules of ceil(86400 / interval). The tile shows symbols / 500, scheduled requests / effective
budget (connector budget with any `CONNECTOR_DAILY_BUDGETS` override, never above 1,000), today's
use from `connector_budgets`, the connector hourly limit (40) and the free-tier hourly limit (50),
and a red line for each limit a plan breaks.
`tests/test_tiingo_quota.py` also checks that the largest portfolio the holdings import accepts
(500 symbols, refreshed daily) fits: 500 requests a day, 500 symbols, drained in 12.5 hours at the
connector's 40 an hour. Keep schedules at `1d` for Tiingo; an hourly schedule for 50 symbols
already needs 1,200 requests a day.

## Pro features

The home page adds a performance chart (value, remaining cost basis, and unrealized gain),
allocation by asset class and by macro thesis, and a split of realized gain, unrealized gain,
dividends, and fees. Chart gain is value minus remaining cost basis. A holding with no
transactions uses quantity times price; once it has transactions, the ledger wins.

`GET /portfolio/snapshot/export` downloads that snapshot for the current workspace. In that file,
`cost_basis` is the remaining total cost. In the holdings CSV, `cost_basis` is still per share.
The holdings CSV keeps its existing column list. Import of `asset_class` and `thesis_label`
happens only when the header contains them, so an older file does not clear labels.

Scenario pages take factor shocks (`pf_scenario_shocks`). Oil +30 means the oil price is 30
percent higher. Rates +1 means yields are 1 point higher, and bond prices move about 3 percent
the other way per point. A matching shock replaces the old rate/inflation heuristic for that
holding. Several matches are added. The thesis label is text (`oil`, `rates`, `oil_energy`);
this app does not import World Data. Seed attaches oil +30 and rates +1 to the sticky inflation
scenario only, so the rates-fall example stays on the heuristic.

Migration `0034_pf_cmd_pro` adds nullable `asset_class` and `thesis_label` with `ADD COLUMN`
(not a table rebuild) plus `pf_scenario_shocks`.

## Next steps

Tiingo prices, FRED macro overlays, richer scenario models.
