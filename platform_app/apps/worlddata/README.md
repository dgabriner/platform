# World Data (`worlddata`)

Thesis-first world data app. Organizes public series and news around theses. First slice:
oil and energy (support or weaken claims with linked series and news). Reuses core
connectors, series, observations, jobs, watchlists, alerts and inbox.

See `/workspace/platform-plan/WORLD_DATA_V1_DESIGN.md` for the full v1 plan.

## What is here

| Piece | Where |
|---|---|
| Home page | `/worlddata/` thesis list (filter status/domain); nav "World Data" (order 160) |
| Thesis detail (W1.3) | `/worlddata/theses/<id>`: summary, claims, falsifiers; create/edit for members |
| API | `/api/v1/theses`, `/api/v1/theses/<id>/detail`, `/api/v1/claims`; scopes `worlddata:read` / `worlddata:write` |
| Seed | one oil scarcity thesis with 4 claims and 6 falsifiers (idempotent on `flask seed` / `make demo`) |
| Tables (W1.2) | `wd_theses`, `wd_claims`, `wd_series_links`, `wd_evidence` (migration `0026_wd_worlddata`) |
| Token scopes | `worlddata:read`, `worlddata:write` |

Feeds and news tables are W1.5. Series link UI is W1.4.

## Models (W1.2)

Workspace-scoped rows. Child tables also carry `workspace_id` and FK to `wd_theses`
(claims, series links, evidence). `wd_series_links.series_id` points at core `series`.
`wd_evidence.created_by` is an optional FK to `users`.

## Thesis UI and seed (W1.3)

List and detail pages plus API. `flask seed` / `make demo` inserts one active `oil_energy`
thesis titled for the scarcity map, with four claims (volatility, cost, 2027+ edge, diesel)
and six falsifiers (Brent under $75, inventory rebuild, contango, diesel margins, EVs, upstream
capex). Series links wait for W1.4.

## Next steps

1. W1.4: series link UI and evidence notes.
2. Later: feeds and news inbox (see design doc).
