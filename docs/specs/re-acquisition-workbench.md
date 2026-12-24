# Spec: Real Estate acquisition workbench

- **Requested by:** Danny
- **Owner (builder):** cloud agent
- **App:** realestate
- **Risk tier:** T2 (additive migration)
- **Date:** 2026-12-23

## Outcome (one sentence, observable)

A signed-in member can run a daily acquisition workbench: pipeline stages separate from listing status, a dossier that turns missing facts into questions, a comparison table, and an underwriting calculator with a documented maximum-offer worksheet.

## Why now

Real Estate Watch already stores listings, watch areas and a simple deal calculator. The next useful step is a daily acquisition desk for California rural, agricultural and commercial properties within reach of San Francisco.

## Scope

- In: expanded acquisition stages (legacy `new`/`watching`/`visited`/`passed` stay valid); desk fields (favorite, tags, contacts, follow-up); dossier facts with fact kinds; saved searches; comparison sets and a compare table; underwriting scenarios; activity and deadline tracking; fast add from a listing URL or typed fields without fetching the URL; synthetic examples; research summary page.
- Out: live GIS loaders, listing-page fetch, outbound email or SMS, offer submission, Land snapshot writes, core contract changes, PostGIS layer rendering.

## Allowed paths

- `platform_app/apps/realestate/`
- `migrations/versions/0042_re_acquisition_workbench.py`
- `docs/specs/re-acquisition-workbench.md`, `docs/realestate-underwriting.md`, `docs/realestate-gis-sources.md`
- `docs/migrations-reserved.md`, Real Estate README
- tests that pin the Alembic head

## Forbidden

- Cross-app imports, live API calls in tests, fetching listing URLs, sending communications, submitting offers, dropping columns.

## Acceptance criteria (testable)

1. Given a property, when a member sets stage `due_diligence` and listing status `active`, then both values are stored separately.
2. Given a listing URL `https://example.com/lot`, when a member uses fast add, then a property is created and the URL is stored, never fetched.
3. Given a property with no zoning fact, when the dossier is opened, then zoning is unknown and a due diligence question is shown. No zoning conclusion is invented.
4. Given two or more properties, when compare is opened with their ids, then a side-by-side table shows price, acreage, stage and straight-line miles.
5. Given a conventional scenario at `$200,000`, 20 percent down, 6.5 percent, 30 years, when underwriting runs, then the monthly payment matches the documented amortization and cash-on-cash, DSCR and max offer are shown.
6. Legacy statuses `new`, `watching`, `visited` and `passed` still work on the existing forms, API and imports.

## Later slices

- Map and list synchronization, saved polygon boundaries, public GIS layers
- Reusable closing checklists and document references
- Change-event highlights for newly matched properties
- Shared core contract if Land snapshot keys need to join Real Estate rows

## Rollout

- Migration `0042_re_acquisition_workbench` revises `0041_pf_research_terminal`. Additive tables only.
- Rollback: downgrade 0042. Existing properties and brokerage tables stay.

## Open questions

None for this slice. GIS adapters wait for authorized access and a later spec.
