# Spec: Real data core refresh

- **Requested by:** Danny   **Owner (builder):** cloud agent
- **App:** core
- **Risk tier:** T2   **Date:** 2026-10-24

## Outcome (one sentence, observable)

`flask data refresh-sources` stores the free catalog through the core connector client, leaves live fetch off unless `CONNECTOR_ALLOW_NETWORK` is true, and badges example rows with core `data_badge`.

## Why now

PR 11 parked real-data work on an older main. This lane brings back only the core refresh, provenance, labels, and docs. Main already has network-off-default, `data_badge`, `parse_finite`, redaction, and Opportunity Watch. Reuse those. Do not copy the patch's own badge or network default.

## Scope
- In: catalog refresh, provenance helper and macro on top of `data_badge`, `flask data refresh-sources`, the seed relink hook call, `since_floor` plus clearing `meta.example` after a successful fetch, demo and fake example labels, source docs, recorded-fixture tests.
- Out (non-goals): World Data thesis news, Portfolio broker CSV and per-holding Tiingo create, Commodities page edits, new connectors, migrations, turning live fetch on.

## Allowed paths
- `platform_app/core/data/sources_refresh.py`, `platform_app/core/data/provenance.py`
- `platform_app/core/templates/macros/provenance.html`
- `platform_app/core/data/cli.py`, `platform_app/core/cli.py`, `platform_app/core/data/refresh.py`
- `platform_app/core/data/bls_demo_seed.py`, `platform_app/core/data/fake_seed.py`
- `platform_app/__init__.py` (register the provenance badge global)
- `Makefile`, `README.md`, `docs/data.md`, `docs/data-sources.md`
- `docs/specs/real-data-core.md`, `docs/specs/real-data-free-sources.md`
- `tests/test_live_sources.py`

## Forbidden
- Cross-app imports, live API calls in tests, secrets, dropping or renaming columns

## Data and sources (if any)
| Source | Endpoint or file | Limits and budget | License note |
|---|---|---|---|
| BLS v1 | recorded `tests/fixtures/bls/v1_CUUR0000SA0.json` | public tier 25/day, 10 years per query, client body cap | US government, cite BLS |
| Pink Sheet, FRED, EIA, USDA, Tiingo | existing connectors, no new HTTP in tests | connector `max_body_bytes`, daily budget, rate limit | see `docs/data-sources.md` |

## Acceptance criteria (testable)
1. Given no API keys, when the catalog is planned, then BLS and Pink Sheet are refresh and FRED, EIA, USDA, and Tiingo are skip.
2. Given a recorded BLS body, when refresh runs on a series with no observations, then one year window is requested (not a walk back to 1913), and a second run upserts nothing.
3. Given `meta.example` on a series whose title is already filled in, when that refresh succeeds and the source returned at least 1 row, then `example` is gone and `data_badge` is empty (live). An empty successful refresh, or a failed fetch, keeps `example`. The BLS demo seed still shows example data afterwards.
4. Given a recorded BLS body with nan, inf, or 1e400 plus a finite point, when refresh runs, then only the finite point is stored. `-1` is finite, so it is stored.
5. Given a recorded body over the connector byte cap, when refresh runs, then that series fails, stores no points, and the next series still runs.
6. Given `CONNECTOR_ALLOW_NETWORK` false and no fake transport, when refresh runs, then keyless series are reported as skipped (network off), no IngestRun is written for them, nothing is stored, and the command exits 0 when only skips happen.
7. Given one source or hook raising, when refresh runs, then the other sources and hooks still run.

## Test plan
- Unit: catalog plan, recorded BLS refresh, example clear, `BAD_NUMBERS` (nan, inf, 1e400, -1), body cap, network off, hook isolation, fake and BLS demo labels, provenance macro.
- No live network. No migration.

## Rollout
- Feature flag: none. Live fetch stays off until `CONNECTOR_ALLOW_NETWORK=true` (Danny only).
- Migration plan: none.

## Open questions (must be empty or answered before build)

None. RSS polling and thesis relink are app hooks this command calls when those modules exist. They are not implemented in this lane.

## Permission boundary
The assistant may:
- [x] Read repository files
- [x] Edit named files
- [x] Run local checks
- [ ] Install dependencies beyond the existing requirements file
- [ ] Touch secrets, production data, deploy, or external sends

## Verification evidence
- `VENV=.venv/bin make check` on 2026-10-24: passed. SKIPPED: test-pg (no `.env.postgres`), secrets (gitleaks not installed).
- Focused: `pytest tests/test_live_sources.py` 16 passed. Recorded BLS fixture only.
- No migration. `flask db check` on a fresh SQLite file passed inside `make check`.
