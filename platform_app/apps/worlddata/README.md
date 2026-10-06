# World Data (`worlddata`)

Thesis-first world data app. Organizes public series and news around theses. First slice:
oil and energy (support or weaken claims with linked series and news). Reuses core
connectors, series, observations, jobs, watchlists, alerts and inbox.

See `/workspace/platform-plan/WORLD_DATA_V1_DESIGN.md` for the full v1 plan.

## What is here (W1.1 shell)

| Piece | Where |
|---|---|
| Home page | `/worlddata/` (viewer and up), nav entry "World Data" (order 160) |
| Table prefix | `wd_` (models arrive in W1.2) |
| Token scopes | `worlddata:read`, `worlddata:write` (declared; API resources in later tasks) |
| Seed | stub `seed()` (oil thesis seed comes with W1.3) |

No models or migration in this branch (W1.2 is T2). No RSS, news inbox or thesis UI yet.

## Next steps

1. W1.2: models and migration (theses, claims, series_links, evidence).
2. W1.3: thesis list and detail UI, API, seed oil thesis.
3. Later: series links, evidence, feeds, news inbox (see design doc).
