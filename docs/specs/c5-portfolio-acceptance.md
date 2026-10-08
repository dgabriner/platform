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
7. Respin (Reviewer M1): no sell can take a holding below zero shares (import line error, API 422,
   form flash), replayed in date order with buys first within a day; no holding is created at zero
   or fewer shares; negative legacy data is flagged in returns. Symbols are upper-cased; a symbol
   held in two accounts needs an `account` cell.
8. C5b (stacked on C5): `check_new_trades` compares positions date by date (stored buy 10, sell 15,
   buy 20 then a new sell of 18 is rejected), and deleting a buy is refused when the holding would
   fall below min(0, current position) on any date: page flash, API 409, admin flash (admin is
   list and delete only).

## Out of scope
Live Tiingo calls, linking imported symbols to Tiingo series automatically, annualized or
after-tax returns, cash balances, per-holding transaction list on the detail page, transaction
editing (delete and re-add).

## Known Lows (parked)
- A dividend paid after a full exit (zero shares) is dropped from TWR (no sub-period to put it in); it still counts in gain, simple and MWR.
- A fee larger than the position's value makes a TWR factor negative, so TWR can go below -100%.
- `load_price_book` reads observations with no lower bound at the first trade (more rows than needed for long series).
- The sample fixture uses trade price = close on every trade date, so the "TWR values trades at the close" basis is documented but not tested.
- The hourly Tiingo limit (50 an hour, connector 40) is checked in tests but not shown on the page tile.
- The holdings API (`/api/v1/holdings`) keeps the symbol case it is given (upper-casing it would change an existing test's expected value, a test-change); imports and the form upper-case, and imports match without regard to case.
- Closed positions (rows that net to exactly 0) are not imported for a new symbol, so their realized gain does not reach returns. Allowing it is small in code but changes the expected values of the reviewed C5 test `test_net_zero_new_symbol_creates_no_holding` (a test-change, T2), so it waits for its own change.
- Editing a stored transaction is not possible anywhere (admin is list and delete only since C5b); fix a row by deleting the later sells, then the row, and re-adding.
- Admin bulk delete (the list page's Delete action) sent string ids that Flask-Admin 2.2 with SQLAlchemy 2.1 binds as VARCHAR against an integer key, a 500 on Postgres (SQLite does not mind). C5b fixed it for pf transactions only. Fixed in core `OwnerModelView` by admin-bulk-delete-pg (T2): every admin view now gets int ids, a non-numeric id (`rowid=abc`) is refused with a flash instead of a 500, the portfolio `action_delete` override is gone, and pf transactions only set the row order (`bulk_delete_order`).
- Reviewer Low 2 (C5b): a bulk delete of a buy with its own sell refused the buy, because rows ran in id order. Fixed in admin-bulk-delete-pg: sells, dividends and fees go before buys, so both delete in one click; a buy that a remaining sell still needs is still refused.
- The holdings CSV import (M2.3) still matches by symbol only, not account, and has no formula-safe handling for its text cells (the transactions import does).
- Returns load all of a workspace's transactions with no row limit (a limit would silently give wrong returns).
- The home page now runs extra queries (returns, macro tiles, today's Tiingo use; the quota tile opens a second short connection).
- The add-holding form keeps `type=number` without `step`, so browsers block decimals there (the transaction form uses `step="any"`).
- TWR values holdings at the stored close on flow dates; the trade price only sets the cash flow (documented in README).
