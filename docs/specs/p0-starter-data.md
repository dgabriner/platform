# Spec p0-starter-data: production safe starter data

- **Requested by:** Prime (PLAN_V1_TO_DEEP.md section 7, S3)   **Owner (builder):** Coder
- **App:** core (command), worlddata and commodities (`starter_data()` hooks)
- **Risk tier:** T2   **Date:** 2026-10-19

## Outcome (one sentence, observable)
On a fresh production database, `flask starter-data` loads the four World Data theses and a real commodity watchlist with no fake rows, no observations and no example data, and a second run over unchanged rows adds nothing (renamed or deleted starter rows are added again; see Scope).

## Why now
platform.sourflour.org is live and empty. `flask seed` is a dev command: it writes "(fake)" rows, fake series, fixture news and `meta.example` data, so it must never run there.

## Scope
- In:
  - Core command `flask starter-data [--apps worlddata,commodities]`. It calls `starter_data()` on each named app (default: every enabled app that defines one). An unknown, disabled or hook-less app named in `--apps` is refused before anything is written. One line per app with counts.
  - World Data `starter_data()`: the four theses already in `apps/worlddata/seed_data.py` (oil, rates, BTC, shipping) with their claims and falsifiers word for word, the related-thesis edges (`RELATED_EDGES`), the macro series definitions (`ensure_macro_series()`: FRED ids plus the derived 10y minus 2y spread, no observations), and series links only to those real series. Titles drop the " (fake seed)" suffix and summaries drop the "for demo use only" sentence; the rest of the text is unchanged. No evidence rows (the seed evidence is fake), no feeds, no news, no fake series links.
  - Commodities `starter_data()`: a watchlist whose every series id already appears in this repo's connectors or fixtures (see Data and sources). One `cmd_commodities` row per name, linked to a `series` row (definition only, `fetch_metadata=False`, no observations, no schedule). No alert thresholds.
  - Source label "starter: research note Oct 2026" on every row it writes: thesis summary, related edge note, commodity notes, and `meta.source_label` on each series it creates. Claims and series links have no free text field; they carry the label through their thesis (`thesis_id`). No migration.
  - Idempotent by thesis title (per workspace), by (from, to) for edges, by (thesis, series, role, claim) for links, by commodity name (per workspace), and by (source, external_id) for series.
  - What a rerun does (Reviewer Lows on 716934c, starter-data-lows): a second run over unchanged starter rows adds nothing. Matching is by those keys only, so a starter thesis or commodity that was renamed is not recognized and the original is added again next to it; a deleted starter row comes back; a thesis found by title is never edited, so its claims are not repaired or restored. Apps run in registry order (commodities, then worlddata). The app that fails may already have committed some rows: commodities commits each new series as `add_series()` adds it (which also commits the commodity rows before it), and World Data commits its series definitions before its theses. Run for real (starter-data-lows, `test_default_order_failure_part_way_keeps_committed_rows_and_a_rerun_finishes`): failing the 10th new series in the default order left 9 series and 8 commodities committed, and World Data had not started. A rerun of the same command finishes it with no duplicates, and a run after that adds nothing.
  - Docs line in `docs/deploy-dreamhost.md`: after the first deploy, run starter-data once.
- Out (non-goals): turning on schedules or live fetch, evidence, feeds, prices, thresholds, a `source_label` column (a later migration if Reviewer wants one on claims and links).

## Allowed paths
- `platform_app/core/cli.py`, `platform_app/core/starter.py`, `platform_app/apps/worlddata/__init__.py`, `platform_app/apps/worlddata/starter.py`, `platform_app/apps/commodities/__init__.py`, `platform_app/apps/commodities/starter.py`
- `tests/test_starter_data.py`, `docs/`, `CHANGELOG.md`

## Forbidden
- Cross-app imports (commodities never imports worlddata or the reverse), live API calls, inventing a series id, calling `ensure_fake_series`, `seed_demo`, `ensure_bls_cpi_demo` or any app `seed()`.

## Data and sources
| Source | Ids used | Where the id is in the repo |
|---|---|---|
| World Bank Pink Sheet | WHEAT_US_HRW, MAIZE, RICE_05, SOYBEANS, SOYBEAN_OIL, PALM_OIL, RAPESEED_OIL, SUGAR_WLD, COCOA, COFFEE_ARABICA, NGAS_US, CRUDE_BRENT, CRUDE_WTI, DAP, UREA_EE_BULK | `core/connectors/pinksheet.py` SERIES (DIESEL_US is excluded: fixture only) |
| FRED | DHHNGSP, DCOILWTICO, DCOILBRENTEU | `apps/worlddata/macro_series.py` MACRO_DEFINITIONS |
| EIA | PET.EMM_EPM0_PTE_NUS_DPG.W | `core/connectors/eia.py` docstring, `tests/fixtures/eia/seriesid_gas.json` |
| USDA NASS | commodity_desc=CORN&statisticcat_desc=PRICE RECEIVED&agg_level_desc=NATIONAL&freq_desc=MONTHLY | `core/connectors/usda.py` docstring, `tests/test_usda.py`, `tests/fixtures/usda/corn_prices.json` |
| BLS retail averages | APU0000701111, APU0000FS1101, APU0000709112, APU0000708111, APU0000715211, APU0000717311, APU000072610 | `tests/fixtures/bls/v1_<id>.json` (retail city averages, not bakery wholesale) |

## Acceptance criteria (testable)
1. Given an empty database, when `flask starter-data` runs, then four theses exist with the exact claim and falsifier texts from `seed_data.py`, the eight related edges exist, the macro series exist with zero observations, and no thesis title, summary, claim, edge note, commodity name or note contains "fake", "demo", "example" or "meta.example".
2. A second run creates nothing (same row counts in every table touched) and reports zero created.
3. With `ENV_NAME=production`, `ensure_fake_series`, `seed_demo`, `ensure_bls_cpi_demo`, every app `seed()`, the World Data evidence and feed helpers all raise if called, and the command still succeeds.
4. Every watchlist row links a series whose (source, external_id) appears in the table above, with no observations, no thresholds and the source label in its notes.
5. `--apps commodities` loads only commodities; `--apps nope` is refused with no rows written.
6. All of the above on SQLite, and on Postgres through `ENV_FILE=.env.postgres REQUIRE_DB_ENGINE=postgresql`.

## Test plan
- `tests/test_starter_data.py`, plus one mutant per guarantee logged in `hello-db-status/proof/p0-starter-data-mutants.log`.

## Rollout
- No flag, no migration. Danny runs it once after the first deploy.

## Open questions (must be empty or answered before build)
- None blocking. Decided: no `source_label` column; claims and links inherit the thesis label (raise in review if a column is wanted).
