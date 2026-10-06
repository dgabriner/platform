# World Data (`worlddata`)

Thesis-first world data app. Organizes public series and news around theses. First slice:
oil and energy (support or weaken claims with linked series and news). Reuses core
connectors, series, observations, jobs, watchlists, alerts and inbox.

See `/workspace/platform-plan/WORLD_DATA_V1_DESIGN.md` for the full v1 plan.

## What is here

| Piece | Where |
|---|---|
| Home page | `/worlddata/` (viewer and up), nav entry "World Data" (order 160) |
| Tables (W1.2) | `wd_theses`, `wd_claims`, `wd_series_links`, `wd_evidence` (migration `0026_wd_worlddata`) |
| Token scopes | `worlddata:read`, `worlddata:write` (declared; API resources in later tasks) |
| Seed | stub `seed()` (oil thesis seed comes with W1.3) |

Feeds and news tables are W1.5. No thesis UI or RSS in this branch.

## Models (W1.2)

Workspace-scoped rows. Child tables also carry `workspace_id` and FK to `wd_theses`
(claims, series links, evidence). `wd_series_links.series_id` points at core `series`.
`wd_evidence.created_by` is an optional FK to `users`.

## Next steps

1. W1.3: thesis list and detail UI, API, seed oil thesis.
2. Later: series link UI, evidence notes, feeds, news inbox (see design doc).
