# Spec: Real data from free sources

- **Requested by:** Danny   **Owner (builder):** cloud agent
- **App:** core (this lane). World Data and Portfolio pages are other lanes.
- **Risk tier:** T2   **Date:** 2026-10-09, core slice 2026-10-24

Parent audit for the parked PR 11 branch. The core slice that landed on current main is [real-data-core.md](real-data-core.md). This file keeps the source list. It does not turn network on, and it does not add thesis news or a broker CSV importer.

## Outcome (one sentence, observable)

With `CONNECTOR_ALLOW_NETWORK=true`, `flask data refresh-sources` stores keyless BLS and Pink Sheet data through the core connector client. Example rows stay on `data_badge`. Keyed sources run only when their key is set.

## Why now

Demo fixtures are labeled example so they are not mistaken for a book of record. Danny needs a local pull of free sources without turning the default network flag on.

## Scope
- In: source audit, provenance on `data_badge`, `flask data refresh-sources`, clearing `meta.example` after a successful fetch.
- Out (non-goals): World Data thesis news, Portfolio broker CSV, staging or Render network on, live browser-page fetch, new paid connectors, secrets in git.

## Allowed paths
See [real-data-core.md](real-data-core.md).

## Forbidden
- Cross-app imports, live API calls in tests, hard-coded personal preferences, secrets

## Data and sources (if any)
See `docs/data-sources.md`.

## Acceptance criteria (testable)
1. Given no API keys, when the catalog is planned, then BLS and Pink Sheet are refresh and FRED, EIA, USDA, and Tiingo are skip.
2. Given a recorded BLS response, when refresh runs twice, then the second upserts nothing and a prior `meta.example` flag is gone.
3. Thesis news, stance badges, and broker CSV headers are out of this lane.

## Test plan
- Unit: provenance, catalog plan, recorded BLS refresh. No live network.

## Rollout
- Feature flag: none. Network stays off when `CONNECTOR_ALLOW_NETWORK` is false (the default, including tests).
- Migration plan: none.

## Open questions (must be empty or answered before build)

None. App pages that showed live versus example in PR 11 now use core `data_badge` and are left for their own lanes.

## Permission boundary
The assistant may:
- [x] Read repository files
- [x] Edit named files
- [x] Run local checks
- [ ] Install dependencies beyond the existing requirements file
- [ ] Touch secrets, production data, deploy, or external sends

## Verification evidence
- Filled in the review post after `make check`.
