# Spec: Playwright smoke across apps

- **Requested by:** Danny (lane 2)   **Owner (builder):** Cloud agent
- **App:** tests (demo, worlddata, commodities, portfolio, realestate, projects)
- **Risk tier:** T0   **Date:** 2026-10-08

## Outcome (one sentence, observable)

`make smoke` (and `pytest -m e2e`) logs in as a seeded owner and opens each feature app home plus one key flow, or skips cleanly when no headless browser is available.

## Why now

The only browser test drove the demo app. The other apps had no click-through check for a 200, a heading, server log errors, or browser console errors.

## Scope
- In: shared `live_server` / `page` fixtures, app smoke test, `make smoke`, screenshots under `artifacts/smoke/`, a one-line meals hook.
- Out (non-goals): meals tests (parallel branch), new migrations, live network, deploys.

## Acceptance criteria (testable)
1. Given a machine with Playwright and Chrome (or bundled Chromium), when `make smoke` runs, then it uses a temp SQLite file, seeds fixture data, logs in as owner, and for worlddata, commodities, portfolio, realestate, and projects opens the home page and one key flow.
2. Each of those pages returns 200, shows a visible heading, writes no server ERROR line, and raises no browser console error. A screenshot is saved per page.
3. Key flows: commodities list and one commodity detail; portfolio holdings and the returns section; real estate watch areas and one property; a World Data thesis page with a linked macro series; a project with tasks.
4. Given no Playwright or no browser, when `pytest` or `make check` runs, then those tests skip and the run stays green.
5. Meals is not visited. Adding it later is one tuple in `SMOKE_HOMES` (documented in `tests/test_apps_smoke_e2e.py`).
6. The browser aborts any request that is not to the local server. `WORLDDATA_BROWSER_LIVE_FETCH` is off.

## Test plan
- E2E: `make smoke` or `pytest -m e2e`
- Gate: `make check` (e2e skips only when the browser cannot launch)
