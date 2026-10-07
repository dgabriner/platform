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
