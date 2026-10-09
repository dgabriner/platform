# C4 Commodities Phase 4 acceptance

## Goal
Meet report section 8 row 4 acceptance: Pink Sheet connector, daily refresh path for 20+ commodities, five alerts end to end, zero live API calls in CI. Weekly movers summary is deterministic; AI client deferred.

## Acceptance
1. `pinksheet` connector registered, no key, fixture-backed tests only.
2. Catalog of 20+ commodities maps to real source series ids with `series_schedules` daily rows.
3. Offline test refreshes every catalog series from fixtures and each has 24+ monthly points.
4. Offline test: five commodities refresh, evaluate_alerts fires exactly one event each, inbox notification, workspace scoped.
5. `/commodities/weekly` and `/api/v1/commodities/weekly-summary` return deterministic movers; `summarize_weekly(..., ai_client=)` is the future AI seam (no core/ai, no paid LLM).

## Out of scope
Paid LLM weekly narrative; live Pink Sheet format quirks beyond the trimmed monthly layout; Portfolio/Deploy.

## Known Lows (parked)
The C4 spec had no parked list. These lines are the small form fix plus the items the commodities README already leaves parked.

- Fixed: the add and edit forms used `type=number` without `step` on alert above and alert below, so browsers blocked decimal thresholds. Both forms now pass `step='any'` (same shared field macro as the portfolio holding form).
- Parked: catalog `alert_above` / `alert_below` were set against the synthetic fixture. Against the October 2026 Pink Sheet workbook, 16 of 21 mapped series sit above `alert_above`. Recalibrating them waits until live refresh is turned on (README).
- Parked: flour, butter, milk, eggs, diesel, lumber, yeast and salt are placeholder proxies. Replacing them needs real USDA, BLS or EIA series, not a small in-app edit.
- Parked: a cost-share / weighted bakery basket needs weights and a migration. The page stays a category filter of the watchlist.
