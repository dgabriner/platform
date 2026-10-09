# Spec: Projects, Real Estate, Meals daily use

- **Requested by:** Danny   **Owner (builder):** cloud agent
- **App:** projects, realestate, meals
- **Risk tier:** T2   **Date:** 2026-10-09

## Outcome (one sentence, observable)

Danny can run his task list by area, keep a filterable acreage shortlist, and still plan a week of meals with a shopping list, on the existing apps.

## Why now

The three apps were shells. The task list, the acreage hunt, and the week of meals are the day to day jobs.

## Scope
- In: project area, task priority, quick add, due soon / overdue / stale, task CSV import; listing drive time, shortlist filters and sort, listings CSV import; mobile layout for the meals week grid. The meals week plan and shopping list were already there and stay.
- Out (non-goals): pantry, USDA, SMS, replacing the tracker-sheet import, open sign-up.

## Allowed paths
- `platform_app/apps/projects/`, `platform_app/apps/realestate/`, `platform_app/apps/meals/templates/meals/home.html`
- `platform_app/core/static/css/app.css`
- `migrations/versions/0032_pb_areas_priority.py`, `migrations/versions/0033_re_drive_minutes.py`
- `tests/test_app_exports.py` (header now includes `area` and `drive_minutes`; the assertion is still an exact header match)
- `platform_app/apps/realestate/tests/test_c7_acceptance.py` (dossier field set now includes `drive_minutes`; existing value checks are unchanged)
- `docs/specs/daily-use-apps.md` and the two app READMEs

## Forbidden
- Cross-app imports, live API calls in tests, dropping columns, a meals schema change (C8 owns migration 0031).

## Acceptance criteria (testable)
1. Given a task CSV with title, area, project, due_date, priority, status, when a member imports it, then projects are created in that area and a second import updates the same title.
2. Given open tasks, when the home page is opened with focus=overdue, due_soon, or stale, then only that bucket is listed. Due soon is 7 days. Stale is 14 days untouched and not in the other two buckets.
3. Given listings, when the acreage-hunt query is applied, then only rows with 5 to 20 acres, $200k to $350k, and drive time at most 240 minutes remain, cheapest first.
4. Given a listings CSV, when a member imports it, then price, acres, drive time, notes, and status are stored, and the same name updates in place.
5. The meals home page still shows the week grid and the shopping list generated from it.

## Test plan
- Unit: `test_inbox.py`, `test_task_import.py`, `test_listings_daily.py`
- Page: quick add, both imports, filter query, meals home
- `make check` on the branch

## Rollout
- Feature flag: none (the pages are the apps themselves)
- Migration plan: 0032 adds nullable `pb_projects.area` and `pb_tasks.priority` default `normal`. 0033 adds nullable `re_properties.drive_minutes`. The files are numbered after C8's 0031. Origin main `b215dd5` (box `1aab932`) still ends at `0030_re_watch_changes`, so 0032 revises 0030 until 0031 is in the tree.

## Open questions
None. Area is free text with the five suggested labels. Drive time is minutes from San Francisco. The hunt bounds are a labeled preset, not the default list.
