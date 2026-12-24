# Spec: Real data for the brokerage Explore tiles (ab1-showcase-real-data)

- **Requested by:** Danny   **Owner (builder):** Claude Code
- **Apps:** core (`flask starter-data`), commodities, worlddata
- **Risk tier:** T2 (core command option, two app hooks change signature; no migration, no network)   **Date:** 2026-12-23

## Outcome

Brokerage members who open Commodities and World Data from the Explore tiles see real content, not empty pages: the starter commodity watchlist (real names, real public series ids) and the four World Data research theses. Nothing made up.

## Decision (Danny, 2026-12-23)

"Let's find real actual data. Nothing made up." So the dev `flask seed` rows (fake holdings, listings, recipes, `example: true`) are not used here, and no fake price series are added. Real price history comes only from the live public pull Danny already runs by hand (`docs/deploy-dreamhost.md`, Turning on keyless live data). Commodities and World Data go first because they already have production-safe real content (`docs/specs/p0-starter-data.md`). The other five apps need a real source each and come in later specs.

## How it works

- `flask starter-data --workspace SLUG` loads into the named workspace. Without the option nothing changes (default workspace, the same calls as before).
- The slug must name an existing workspace. An unknown slug is refused before any write, and no workspace is created.
- Each app's `starter_data(workspace=None)` hook passes the workspace on to its `load()`. Rows (commodities, theses, claims, related edges, series links) go into that workspace; series rows are shared and never copied, so one live pull fills charts in every workspace.
- Same guarantees as the default run: no observations, no evidence, feeds or news, no fake series, every row labeled `starter: research note Oct 2026`, and a second run adds nothing.

## Acceptance criteria

1. `flask starter-data --workspace brokerage` adds the full watchlist and the four theses (with claims and the 8 related edges) to the brokerage workspace and nothing to the default workspace.
2. A second run adds nothing.
3. Running the default and the brokerage loads leaves one set of series, and each workspace has its own watchlist.
4. `--workspace brokerge` (a typo) exits non zero, writes nothing and creates no workspace.
5. A brokerage member signed in with phone and PIN sees the watchlist on `/commodities/` and the theses on `/worlddata/`.
6. Every existing `tests/test_starter_data.py` test passes unchanged.

## Rollout (Danny, on the server, after deploy)

```
cd ~/platform-base && ENV_FILE=~/platform-data/platform.env ~/venv-platform/bin/flask --app wsgi starter-data --workspace brokerage
```

Charts fill after the keyless live pull (World Bank Pink Sheet, no key). FRED and EIA series need their keys in `platform.env`. Rollback: the rows carry the starter label; delete them from the brokerage workspace in admin, or revert the merge (no migration).

## Next (separate specs)

Projects (the platform's own real build plan), Opportunities (real public programs, each checked against its official page), Meals (public domain recipes with FoodData Central nutrition), Portfolio and Real Estate (need Danny's source decision).

## Verification evidence

- Windows dev machine, Python 3.14, SQLite only. `make check` and Postgres were not run here.
- `pytest tests/test_starter_data.py platform_app/apps/commodities platform_app/apps/worlddata`, `ruff check`.
