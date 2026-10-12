# Portfolio and Commodities pro features

## Goal
Make the Portfolio and Commodities pages useful as working tools: performance over time,
allocation by asset class and macro thesis, realized and unrealized gains, thesis-linked
scenario shocks, a snapshot CSV, and a SourFlour cost reading of the bakery basket.

Risk tier: T2. Additive migration `0034_pf_cmd_pro`, a small shared chart helper in core,
and a test-change that extends the Alembic head lock in `tests/test_migration_0024.py`
from `0033_re_drive_minutes` to `0034_pf_cmd_pro`. No other existing expected values change.

The diff is larger than the usual 300 line aim because the two apps ship in one PR, as requested.

## Acceptance
1. Portfolio home shows a line chart of value, remaining cost basis, and unrealized gain.
   Gain on the chart is value minus remaining cost. A holding with no transactions uses
   quantity times price and quantity times per-share cost basis. A holding with transactions
   follows the ledger only.
2. Home groups value by asset class and by thesis label. Realized gain, unrealized gain,
   dividends, and fees are shown. `GET /portfolio/snapshot/export` returns those figures for
   the current workspace only.
3. A scenario can store factor shocks. Oil +30 passes the percent through. Rates +1 moves a
   bond-like holding by -3 percent. A match replaces the rate/inflation heuristic. Unmatched
   holdings keep the heuristic. An empty shock list still yields bond shock -3.0 when the
   rate change is +1 (existing test). Seed adds oil +30 (`oil_energy`) and rates +1 (`rates`)
   only on "sticky inflation", and does not add a third scenario.
4. Holdings gain optional `asset_class` and `thesis_label`. CSV import sets them only when
   the header includes the column. Thesis labels are text. Portfolio does not import World Data.
5. The bakery basket page keeps the category-filter copy, including "no basket weight".
   It adds a Year column, weekly ingredient trend charts, and a SourFlour panel whose weights
   a member can edit. Week percent on the hand sample (flour 10, butter 4, sugar 2, eggs 2)
   is 25.88 when eggs have no prior price. Current cost on that sample is 219.
6. Non-finite prices, weights, and shock percents are ignored or refused.
7. Migration upgrade, downgrade, and upgrade again keep an existing `pf_transactions` row.
   `flask db check` reports no drift. Both engines pass `make check` (Postgres may SKIP when
   `.env.postgres` is absent; that SKIP is reported).

## Out of scope
Broad template restyling, live API calls, a cost-share basket index, and importing the
World Data thesis table.
