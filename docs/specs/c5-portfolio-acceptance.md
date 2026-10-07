# C5 Macro Portfolio acceptance

## Goal
Meet report section 8 row 5 acceptance: a sample portfolio loads from CSV, its returns match a
hand-checked spreadsheet within rounding, and the Tiingo quota stays inside the free limits for
the watchlist size. Everything lives in `apps/portfolio` plus one additive migration.

## Acceptance
1. `pf_transactions` (buy, sell, dividend, fee per holding, workspace scoped) with additive
   migration `0029_pf_transactions` after `0028_wd_related_theses`, single head, down/up tested on
   SQLite (test) and Postgres (scratch database).
2. CSV transactions import with the holdings import caps (256 KiB, 500 rows, HTTP 400),
   formula-safe parsing, idempotent re-import; page list and form; API with
   `transactions:read` / `transactions:write` scopes and workspace isolation.
3. `returns.py`: simple, time-weighted and Modified Dietz returns per holding and portfolio, formulas
   in `apps/portfolio/README.md`. `fixtures/c5_sample/` holds transactions, prices and a hand-checked
   `expected_returns.csv` (arithmetic in its README); a test asserts a match to 0.01 percentage
   points and to the cent.
4. Macro dashboard on the portfolio home: value and top weights, portfolio returns, stored macro
   series (no network), Tiingo quota tile.
5. Tiingo quota guard: tests that the connector limits, the scheduled load and the largest
   importable portfolio (500 symbols daily) fit 1,000 requests a day, 50 an hour and 500 symbols a
   month; over-limit plans are flagged on the page.
6. `make demo` seeds nine fake transactions so returns show.

## Out of scope
Live Tiingo calls, linking imported symbols to Tiingo series automatically, annualized or
after-tax returns, cash balances, per-holding transaction list on the detail page, transaction
editing (delete and re-add).
