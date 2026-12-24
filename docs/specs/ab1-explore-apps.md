# Spec: Explore the platform from the brokerage (ab1-explore-apps)

- **Requested by:** Danny   **Owner (builder):** Claude Code
- **App:** brokerage
- **Risk tier:** T1 (new links on the member home, no model, no migration, no new permission)   **Date:** 2026-12-23

## Outcome

Anonymous Brokerage stays the main base. A member who signs in with phone and PIN can open the other seven platform apps (Commodities, Portfolio, Real Estate, Opportunities, Meals, Projects, World Data) from the brokerage home, to see what else the platform offers.

## How it works

- The brokerage home ends with an "Explore the platform" section: one tile per enabled app that has a home page, in manifest order, built from the core registry (`registry.manifests(registry.enabled_names())`). The brokerage itself and `demo` (the developers' reference app) get no tile; `land` has no home page, so it gets none either.
- No access rule changes. The PIN session is already a normal core sign-in with a `viewer` membership in the `brokerage` workspace, so the other apps open read only, scoped to that workspace. Viewers cannot add, change or delete anything there, and cannot see the team page (which needs `member`), so the brokerage member list and phone numbers stay hidden.
- The core nav on every app page carries the Brokerage link (under Menu on a phone), which is the way back.

## Scope

- In: `views/home.py` (`platform_apps()`), the home template section, its CSS, tests, this spec.
- Out: data for the other apps inside the brokerage workspace (real data only, see `docs/specs/ab1-showcase-real-data.md`), changing member roles, any new sign-in path.

## Acceptance criteria

1. A member signed in with phone and PIN sees seven tiles on `/brokerage/`, in the order listed above, each linking to that app's home. Sellers, buyers and brokers all see them.
2. Each tile's page answers 200 for that member and shows the Brokerage nav link.
3. The member stays view only: a write in another app (for example creating a project) answers 403 and saves nothing.
4. Tiles follow `ENABLED_APPS`: with only `brokerage,meals,demo` enabled the home shows one tile (Meals); with only `brokerage` the section is not shown.
5. The brokerage app still imports only `platform_app.core.*`.

## Verification evidence

- Windows dev machine, Python 3.14, SQLite only. `make`, Postgres and gitleaks are not installed here, so `make check` was not run.
- `pytest platform_app/apps/brokerage`, `ruff check`.
