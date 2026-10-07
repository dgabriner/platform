# World Data (`worlddata`)

Thesis-first world data app. Organizes public series and news around theses. First slice:
oil and energy (support or weaken claims with linked series and news). Reuses core
connectors, series, observations, jobs, watchlists, alerts and inbox.

See `/workspace/platform-plan/WORLD_DATA_V1_DESIGN.md` for the full v1 plan.

## What is here

| Piece | Where |
|---|---|
| Home page | `/worlddata/` thesis list (filter status/domain); nav "World Data" (order 160) |
| Thesis detail | `/worlddata/theses/<id>`: summary, claims, falsifiers, linked series, evidence timeline |
| API | `/api/v1/theses`, `/detail`, `/api/v1/claims`, `/api/v1/series-links`, `/api/v1/evidence` |
| Scopes | `worlddata:read` / `worlddata:write` |
| Seed | oil scarcity thesis: 4 claims, 6 falsifiers, series links when present, 2 evidence notes |
| Tables (W1.2) | `wd_theses`, `wd_claims`, `wd_series_links`, `wd_evidence` (migration `0026_wd_worlddata`) |

Feeds and news tables are W1.5. No new migration in W1.3/W1.4.

## Models (W1.2)

Workspace-scoped rows. Child tables also carry `workspace_id` and FK to `wd_theses`.
`wd_series_links.series_id` points at core `series`. `wd_evidence.created_by` is an
optional FK to `users`.

## Thesis UI and seed (W1.3)

List and detail pages plus thesis/claim API. Seed inserts one active `oil_energy` thesis
with four claims and six falsifiers from the scarcity map.

## Series links and evidence (W1.4)

Thesis detail lists linked series (role support / weaken / context, optional claim) with
charts from core observations, plus an evidence timeline (manual notes tagged support /
weaken / neutral). Members can add or remove links and add or edit notes.

### Seeded series for the oil thesis

Linked when the Series row already exists (never invents live connector keys):

| Series | Role | Notes |
|---|---|---|
| `fake:FAKE-CRUDE-DEMO` | support | thesis-level and volatility claim |
| `fake:FAKE-ENERGY-DEMO` | context | thesis-level |
| `bls:CUUR0000SA0` | context | all-items CPI when BLS demo seed has run (often on a second `flask seed`) |

Not present in the offline demo seed (left out on purpose; add later if you ingest them):

- EIA diesel stocks / product supplied
- Brent or WTI via EIA or FRED (`DCOILBRENTEU`, `DCOILWTICO`, `PET.RWTC.D`)
- CPI energy subset (only all-items CPI is fixture-seeded)

## Next steps

1. W1.5: feeds and news models, RSS connector, fixtures.
2. Later: news inbox UI (see design doc).
